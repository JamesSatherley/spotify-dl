import shutil
import sys
import time
import random
from datetime import datetime
from pathlib import Path

from .config import OUTPUT_DIR, REMOVE_PLAYLIST_CSV_ON_COMPLETION, REMOVE_TEMP_ON_COMPLETION, TEMP_DIR
from .core import download_track, load_playlist, log_failure, log_write, pause
from .display import (
    BOLD, RED, RESET, YELLOW, GREEN,
    init_bar, print_header, print_summary, print_track_start, update_track_done,
)
from .spotify import fetch_album, fetch_playlist, is_album_input, is_spotify_input


def _run_pass(
    tracks:     list[dict],
    output_dir: Path,
    temp_dir:   Path,
    log_file:   Path,
    label:      str,
) -> list[dict]:
    """
    Download one pass over a list of tracks. Returns the list of tracks that failed.
    Handles the sticky-bar display internally.
    """
    total  = len(tracks)
    failed = []

    print_header(label, total, output_dir.name)
    init_bar(total)

    for i, track in enumerate(tracks, 1):
        artist, title = track['artist'], track['name']
        print_track_start(i, total, artist, title)

        success = download_track(track, output_dir, temp_dir, log_file)

        if not success:
            failed.append(track)

        update_track_done(i, total, artist, title, success)
        pause(i, total)

    print_summary(total, len(failed))
    return failed


def main() -> None:
    if len(sys.argv) < 2:
        print(f"Usage:   {BOLD}python download.py <playlist_name_or_spotify_url_or_album_url>{RESET}")
        print(f"Example: python download.py playlist_1")
        print(f"Example: python download.py https://open.spotify.com/playlist/...")
        print(f"Example: python download.py https://open.spotify.com/album/...")
        print(f"Retry:   python download.py failures")
        sys.exit(1)

    arg = sys.argv[1]

    # Spin up temp/logs immediately so every phase (including Spotify fetch) can log
    dt_str   = datetime.now().strftime('%Y-%m-%d_%H-%M-%S')
    temp_dir = Path(TEMP_DIR)
    logs_dir = temp_dir / 'logs'
    logs_dir.mkdir(parents=True, exist_ok=True)

    # Resolve track list — Spotify API or local CSV
    if is_spotify_input(arg):
        tmp_log = logs_dir / f"run_{dt_str}.log"
        log_write(tmp_log, f"Source   Spotify: {arg}")
        try:
            if is_album_input(arg):
                name, tracks = fetch_album(arg, tmp_log)
                label = f"album"
            else:
                name, tracks = fetch_playlist(arg, tmp_log)
                label = f"playlist"
            log_file = logs_dir / f"{name}_{dt_str}.log"
            tmp_log.rename(log_file)
            print(f"{GREEN}{BOLD}Fetched:{RESET} {name}  ({len(tracks)} tracks)\n")
        except BaseException as e:
            log_write(tmp_log, f"ERROR    {e}")
            print(f"{RED}{e}{RESET}")
            sys.exit(1)
    else:
        name     = arg
        log_file = logs_dir / f"{name}_{dt_str}.log"
        log_write(log_file, f"Source   CSV: {name}.csv")
        try:
            tracks = load_playlist(name)
        except FileNotFoundError as e:
            log_write(log_file, f"ERROR    {e}")
            print(f"{RED}{e}{RESET}")
            sys.exit(1)
        log_write(log_file, f"         {len(tracks)} tracks loaded")

    output_dir = Path(OUTPUT_DIR) / name
    output_dir.mkdir(parents=True, exist_ok=True)

    log_write(log_file, f"Output   ./{output_dir}/")
    log_write(log_file, "─" * 56)

    # First pass
    log_write(log_file, f"Pass 1   {name} ({len(tracks)} tracks)")
    failed_tracks = _run_pass(tracks, output_dir, temp_dir, log_file, name)
    log_write(log_file, f"Pass 1   done — {len(tracks) - len(failed_tracks)}/{len(tracks)} OK")

    # Auto-retry failed tracks once before logging them
    if failed_tracks:
        retry_count = len(failed_tracks)
        print(f"{YELLOW}{BOLD}Auto-retrying {retry_count} failed track(s)...{RESET}\n")
        time.sleep(random.uniform(3, 6))

        log_write(log_file, "─" * 56)
        log_write(log_file, f"Pass 2   {name} retry ({retry_count} tracks)")
        still_failed = _run_pass(failed_tracks, output_dir, temp_dir, log_file, f"{name} (retry)")
        log_write(log_file, f"Pass 2   done — {retry_count - len(still_failed)}/{retry_count} OK")

        for track in still_failed:
            log_failure(name, track)

        if still_failed:
            log_write(log_file, f"Result   {len(still_failed)} track(s) failed — written to failures.csv")
            print(f"{RED}{len(still_failed)} track(s) still failed — logged to failures.csv{RESET}\n")
        else:
            log_write(log_file, "Result   all retries succeeded")
            print(f"{GREEN}{BOLD}All retries succeeded.{RESET}\n")
    else:
        log_write(log_file, "Result   all tracks downloaded OK")

    if REMOVE_TEMP_ON_COMPLETION:
        shutil.rmtree(temp_dir, ignore_errors=True)

    if REMOVE_PLAYLIST_CSV_ON_COMPLETION:
        csv = Path(f"{name}.csv")
        if csv.exists():
            csv.unlink()
