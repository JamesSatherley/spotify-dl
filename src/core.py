import csv
import random
import re
import shutil
import subprocess
import time
from datetime import datetime
from pathlib import Path

from .config import (
    AUDIO_FORMAT,
    AUDIO_QUALITY,
    COOLDOWN_CHANCE,
    COOLDOWN_MAX,
    COOLDOWN_MIN,
    DELAY_MAX,
    DELAY_MIN,
    FAILURES_FILE,
    PLAYLIST_CSV_FIELDS,
)
from .display import countdown_pause


def _safe_filename(text: str) -> str:
    """Strip characters that are invalid in Windows/Linux filenames."""
    return re.sub(r'[<>:"/\\|?*\x00-\x1f]', '_', text).strip()


def _clean_dir(directory: Path, skip_dirs: tuple = ()) -> None:
    """
    Recursively delete everything inside a directory, leaving the directory itself.
    yt-dlp creates a subdirectory inside temp/ matching the playlist name, so a
    top-level-only file delete would silently miss all partial downloads.
    skip_dirs: subdir names to leave untouched (e.g. the logs folder inside temp/).
    """
    for item in directory.iterdir():
        if item.is_dir() and item.name in skip_dirs:
            continue
        try:
            if item.is_file():
                item.unlink()
            elif item.is_dir():
                shutil.rmtree(item, ignore_errors=True)
        except OSError:
            pass


def log_write(log_file: Path, line: str) -> None:
    """Append a single timestamped line to the run log."""
    ts = datetime.now().strftime('%H:%M:%S')
    with open(log_file, 'a', encoding='utf-8') as f:
        f.write(f"[{ts}] {line}\n")


def load_playlist(name: str) -> list[dict]:
    """
    Parse a Spotify-format CSV (<name>.csv) and return a list of tracks.
    Works with both original Exportify exports and failures.csv re-runs.
    Each track is a dict with 'name' and 'artist' keys.
    Raises FileNotFoundError if the CSV doesn't exist.
    """
    path = Path(f"{name}.csv")
    if not path.exists():
        raise FileNotFoundError(f"Playlist file '{path}' not found.")

    tracks = []
    with open(path, newline='', encoding='utf-8') as f:
        for row in csv.DictReader(f):
            tracks.append({
                'name':        row['Track Name'],
                # Spotify separates multiple artists with ';' — normalise to ', '
                'artist':      row['Artist Name(s)'].replace(';', ', '),
                'duration_ms': int(row.get('Duration (ms)') or 0),
            })
    return tracks


def download_track(track: dict, output_dir: Path, temp_dir: Path, log_file: Path) -> bool:
    """
    Search YouTube for '<artist> - <name>' (top result) and download as MP3.

    Intermediate files go to temp_dir so partial downloads never land in
    output_dir. Every attempt (success or failure) is appended to log_file.
    Returns True on success.
    """
    artist, title = track['artist'], track['name']
    query    = f"{artist} - {title}"

    # Use YouTube Music search (ytmsearch) rather than regular YouTube — it surfaces
    # official/studio cuts first and has far fewer live recordings in results.
    #
    # Combine two filters to reject live versions:
    #   1. Duration cap — studio track + 30s headroom. Live versions are typically
    #      1.5–2× longer, so even "close" lives are caught here.
    #   2. Title keyword rejection — catches lives that happen to be the right length
    #      (e.g. a live single release, or a live album track).
    #
    # We search the top 5 results so --match-filter has candidates to fall back to.
    duration_s  = track.get('duration_ms', 0) // 1000
    # Regex passed directly to yt-dlp's filter parser — no shell quoting needed
    # since we use subprocess (list args, not shell=True).
    _title_re   = r'(?i)\b(live|concert|acoustic|karaoke|festival|tribute)\b'
    if duration_s:
        search_term     = f'ytsearch5:{query}'
        duration_filter = [
            '--match-filter',
            f'duration <= {duration_s + 30} & title !~= {_title_re}',
        ]
    else:
        search_term     = f'ytsearch1:{query}'
        duration_filter = []

    cmd = [
        'yt-dlp',
        search_term,
        '--extract-audio',
        '--audio-format',  AUDIO_FORMAT,
        '--audio-quality', AUDIO_QUALITY,
        '--output',        str(output_dir / '%(title)s.%(ext)s'),
        '-P',              f'temp:{temp_dir}',   # intermediate files stay here
        '--no-playlist',
        '--no-overwrites',   # skip tracks already downloaded
        '--embed-thumbnail',
        '--add-metadata',
        '--quiet',
        '--no-warnings',
        '--max-downloads', '1',
        *duration_filter,
    ]

    log_write(log_file, f"STARTED  {query}")
    log_write(log_file, f"         search: {search_term}")
    if duration_s:
        log_write(log_file, f"         filter: duration <= {duration_s + 30}s | no live/concert/acoustic/karaoke/festival/tribute")

    # On Windows, antivirus/Defender can briefly lock a freshly-written .temp.mp3
    # before yt-dlp renames it to .mp3, causing WinError 32/5. Retry with backoff.
    _WINLOCK = ('WinError 32', 'WinError 5', 'being used by another process', 'Access is denied')
    _RETRIES = 3

    result = None
    for attempt in range(_RETRIES):
        try:
            result = subprocess.run(cmd, stderr=subprocess.PIPE, text=True)
        except FileNotFoundError:
            log_write(log_file, f"FAILED   {query}")
            log_write(log_file, "         yt-dlp not found — is it installed and in your PATH?")
            log_write(log_file, "")
            return False

        if result.returncode in (0, 101):  # 101 = --max-downloads limit reached (success)
            _clean_dir(temp_dir, skip_dirs=('logs',))
            log_write(log_file, f"OK       {query}")
            return True

        is_winlock = any(e in result.stderr for e in _WINLOCK)
        if is_winlock and attempt < _RETRIES - 1:
            wait = 2 ** attempt
            log_write(log_file, f"WINLOCK  {query} — file locked by AV, retrying in {wait}s (attempt {attempt + 2}/{_RETRIES})")
            _clean_dir(temp_dir, skip_dirs=('logs',))
            time.sleep(wait)
            continue

        break   # non-recoverable error, stop retrying

    # All attempts failed — clean up and log with full stderr
    _clean_dir(temp_dir, skip_dirs=('logs',))
    log_write(log_file, f"FAILED   {query}")
    if result.stderr.strip():
        for line in result.stderr.strip().splitlines():
            log_write(log_file, f"         {line}")
    log_write(log_file, "")   # blank separator
    return False


def log_failure(playlist_name: str, track: dict) -> None:
    """
    Append a failed track to failures.csv in the same column format as the
    original Spotify export, so it can be fed straight back into download.py.
    Creates the file with a header row if it doesn't exist yet.
    """
    path       = Path(FAILURES_FILE)
    write_header = not path.exists() or path.stat().st_size == 0

    with open(path, 'a', newline='', encoding='utf-8') as f:
        writer = csv.DictWriter(f, fieldnames=PLAYLIST_CSV_FIELDS)
        if write_header:
            writer.writeheader()

        # Build a row with blanks for everything we don't have
        row = {field: '' for field in PLAYLIST_CSV_FIELDS}
        row['Track Name']    = track['name']
        row['Artist Name(s)'] = track['artist']
        writer.writerow(row)


def pause(i: int, total: int) -> None:
    """
    Sleep between downloads to reduce the chance of a rate-limit.
    With COOLDOWN_CHANCE probability, triggers a visible countdown on the bar.
    No pause after the final track.
    """
    if i >= total:
        return

    if random.random() < COOLDOWN_CHANCE:
        secs = int(random.uniform(COOLDOWN_MIN, COOLDOWN_MAX))
        countdown_pause(i, total, secs)
    else:
        time.sleep(random.uniform(DELAY_MIN, DELAY_MAX))
