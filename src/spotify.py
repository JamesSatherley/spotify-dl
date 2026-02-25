"""
src/spotify.py — Spotify playlist fetcher

Replicates the full Exportify data pipeline:
  1. GET /playlists/{id}/items          — track list (paginated)
  2. GET /artists?ids=...               — genres (batch, 50 at a time)
  3. GET /albums?ids=...                — record labels (batch, 20 at a time)
  4. GET /audio-features?ids=...        — audio features (batch, 100 at a time)
                                          silently skipped if restricted (new apps)

Requires:  pip install spotipy
Credentials: set SPOTIFY_CLIENT_ID / SPOTIFY_CLIENT_SECRET in src/config.py
"""

import contextlib
import csv
import itertools
import logging
import re
import sys
import threading
import time
from pathlib import Path

import spotipy
from spotipy.oauth2 import SpotifyOAuth

# Spotipy logs HTTP errors at WARNING level before raising exceptions.
# The enrichment endpoints (/artists, /albums, /audio-features) return 403 for
# apps created after Spotify's November 2024 API restrictions — this is expected
# and handled gracefully. Silence those specific log lines so they don't clutter
# the console.
@contextlib.contextmanager
def _quiet():
    logger = logging.getLogger('spotipy.client')
    prev   = logger.level
    logger.setLevel(logging.CRITICAL)
    try:
        yield
    finally:
        logger.setLevel(prev)

from .config import DEBUG, FETCH_SPOTIFY_ENRICHMENT, PLAYLIST_CSV_FIELDS, SPOTIFY_CLIENT_ID, SPOTIFY_CLIENT_SECRET, SPOTIFY_REDIRECT_URI
from .core import log_write
from .display import CYAN, GREEN, RESET


@contextlib.contextmanager
def _spinner(label: str, done_fn):
    """
    Animate 'label .' → '..' → '...' on one line while the block runs.
    On exit, overwrite with a green ✓ and the result from done_fn().
    """
    stop = threading.Event()

    def _run():
        for frame in itertools.cycle(['.', '..', '...', '....', '.....']):
            if stop.is_set():
                return
            sys.stdout.write(f"\r  {CYAN}{label}{RESET} {frame}   ")
            sys.stdout.flush()
            time.sleep(0.35)

    t = threading.Thread(target=_run, daemon=True)
    t.start()
    try:
        yield
    finally:
        stop.set()
        t.join()
        sys.stdout.write('\r\033[2K')  # clear the spinner line, leave cursor at col 0
        sys.stdout.flush()


# ---------------------------------------------------------------------------
# Auth
# ---------------------------------------------------------------------------

def _get_client() -> spotipy.Spotify:
    if not SPOTIFY_CLIENT_ID or not SPOTIFY_CLIENT_SECRET:
        raise RuntimeError(
            "Spotify credentials are not set.\n"
            "Add SPOTIFY_CLIENT_ID and SPOTIFY_CLIENT_SECRET to src/config.py.\n"
            "Get them from https://developer.spotify.com/dashboard"
        )
    return spotipy.Spotify(
        auth_manager=SpotifyOAuth(
            client_id=SPOTIFY_CLIENT_ID,
            client_secret=SPOTIFY_CLIENT_SECRET,
            redirect_uri=SPOTIFY_REDIRECT_URI,
            scope='playlist-read-private playlist-read-collaborative',
            cache_path='.spotify_token_cache',
            open_browser=True,
        ),
        retries=0,  # raise immediately on rate-limit instead of sleeping for retry_after seconds
    )


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _extract_id(url_or_id: str, kind: str = 'playlist') -> str:
    """Pull the ID from a Spotify URL, URI, or raw ID."""
    m = re.search(rf'{kind}[/:]([A-Za-z0-9]+)', url_or_id)
    if m:
        return m.group(1)
    if re.match(r'^[A-Za-z0-9]{22}$', url_or_id):
        return url_or_id
    raise ValueError(f"Cannot parse a Spotify {kind} ID from: {url_or_id!r}")


def _safe_name(text: str) -> str:
    """Strip characters that are invalid in filesystem names."""
    return re.sub(r'[<>:"/\\|?*\x00-\x1f]', '', text).strip()


def _batch_get(sp: spotipy.Spotify, endpoint: str, ids: list[str], batch_size: int) -> dict:
    """
    Fetch items from a Spotify endpoint that accepts ?ids=...
    Returns a dict keyed by item ID. Silently stops on error (e.g. 403 on
    audio-features for new apps).
    """
    result      = {}
    # Spotify response key uses underscores: audio-features → audio_features
    response_key = endpoint.replace('-', '_')

    for i in range(0, len(ids), batch_size):
        batch = ids[i:i + batch_size]
        try:
            with _quiet():
                data = sp._get(endpoint, ids=','.join(batch))
            for item in (data.get(response_key) or []):
                if item and 'id' in item:
                    result[item['id']] = item
        except Exception:
            break   # If one batch errors (e.g. 403), all subsequent will too — stop early

    return result


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def is_spotify_input(arg: str) -> bool:
    """Return True if the argument looks like a Spotify URL, URI, or ID."""
    return (
        'spotify.com' in arg
        or arg.startswith('spotify:')
        or bool(re.match(r'^[A-Za-z0-9]{22}$', arg))
    )


def is_album_input(arg: str) -> bool:
    """Return True if the argument is specifically a Spotify album URL or URI."""
    return '/album/' in arg or arg.startswith('spotify:album:')


def fetch_playlist(url_or_id: str, log_file=None) -> tuple[str, list[dict]]:
    """
    Fetch a full Spotify playlist with enriched metadata, matching the
    column set produced by Exportify. Saves a <playlist_name>.csv locally.

    Returns (playlist_name, tracks) where tracks is ready for the download pipeline.
    """
    def _log(msg: str) -> None:
        if log_file:
            log_write(log_file, f"Spotify  {msg}")

    try:
        sp = _get_client()
    except BaseException as e:
        _log(f"ERROR getting Spotify client: {e}")
        raise

    try:
        playlist_id = _extract_id(url_or_id)
    except BaseException as e:
        _log(f"ERROR parsing playlist ID from {url_or_id!r}: {e}")
        raise
    _log(f"playlist ID: {playlist_id}")

    try:
        meta          = sp.playlist(playlist_id, fields='name')
        playlist_name = _safe_name(meta['name'])
    except BaseException as e:
        _log(f"ERROR fetching playlist metadata: {e}")
        raise
    _log(f"playlist name: {playlist_name}")

    # ------------------------------------------------------------------
    # Step 1 — Fetch all tracks via the current /items endpoint (max 50/page)
    # ------------------------------------------------------------------
    _log("fetching track list...")
    try:
        with _spinner("Fetching track list", lambda: f"track list — {len(raw_items)} tracks"):
            raw_items = []
            offset    = 0
            while True:
                page = sp._get(f"playlists/{playlist_id}/items", limit=50, offset=offset)
                for item in page['items']:
                    t = item.get('item')
                    if not t or item.get('is_local') or t.get('type') != 'track':
                        continue   # skip local files, episodes, nulls
                    raw_items.append(item)
                if not page['next']:
                    break
                offset += 50
    except BaseException as e:
        _log(f"ERROR fetching track list: {e}")
        raise
    _log(f"track list: {len(raw_items)} tracks")

    if not raw_items:
        return playlist_name, []

    # ------------------------------------------------------------------
    # Step 2 — Collect unique IDs for bulk enrichment calls
    # ------------------------------------------------------------------
    artist_ids = list({a['id'] for item in raw_items for a in item['item']['artists']})
    album_ids  = list({item['item']['album']['id'] for item in raw_items})
    track_ids  = [item['item']['id'] for item in raw_items]

    # ------------------------------------------------------------------
    # Step 3 — Batch-fetch enrichment data (mirrors the exportify calls)
    # ------------------------------------------------------------------
    if FETCH_SPOTIFY_ENRICHMENT:
        _log(f"fetching artist data ({len(artist_ids)} artists)...")
        with _spinner(f"Fetching artist data  ({len(artist_ids)})", lambda: f"artist data — {len(artists_data)} fetched"):
            artists_data  = _batch_get(sp, 'artists', artist_ids, batch_size=50)
        _log(f"artist data: {len(artists_data)} fetched")

        _log(f"fetching album data ({len(album_ids)} albums)...")
        with _spinner(f"Fetching album data   ({len(album_ids)})", lambda: f"album data — {len(albums_data)} fetched"):
            albums_data   = _batch_get(sp, 'albums', album_ids, batch_size=20)
        _log(f"album data: {len(albums_data)} fetched")

        _log(f"fetching audio features ({len(track_ids)} tracks)...")
        with _spinner(f"Fetching audio features ({len(track_ids)})",
                      lambda: f"audio features — {len(features_data)} fetched" if features_data
                              else "audio features — skipped (restricted API)"):
            features_data = _batch_get(sp, 'audio-features', track_ids, batch_size=100)
        if features_data:
            _log(f"audio features: {len(features_data)} fetched")
        else:
            _log("audio features: 403 — restricted for new Spotify apps, skipped")
    else:
        artists_data  = {}
        albums_data   = {}
        features_data = {}
        _log("enrichment skipped (FETCH_SPOTIFY_ENRICHMENT = False)")

    # ------------------------------------------------------------------
    # Step 4 — Build enriched rows
    # ------------------------------------------------------------------
    rows = []
    for item in raw_items:
        t           = item['item']
        main_artist = artists_data.get(t['artists'][0]['id'], {})
        album       = albums_data.get(t['album']['id'], {})
        feat        = features_data.get(t['id'], {})
        artists     = ';'.join(a['name'] for a in t['artists'])
        genres      = ','.join(main_artist.get('genres') or [])
        label       = album.get('label', '')

        rows.append({
            'Track URI':          t.get('uri', ''),
            'Track Name':         t.get('name', ''),
            'Album Name':         t['album']['name'],
            'Artist Name(s)':     artists,
            'Release Date':       t['album'].get('release_date', ''),
            'Duration (ms)':      t.get('duration_ms', ''),
            'Popularity':         t.get('popularity', ''),
            'Explicit':           str(t.get('explicit', '')).lower(),
            'Added By':           item.get('added_by', {}).get('id', ''),
            'Added At':           item.get('added_at', ''),
            'Genres':             genres,
            'Record Label':       label,
            'Danceability':       feat.get('danceability', ''),
            'Energy':             feat.get('energy', ''),
            'Key':                feat.get('key', ''),
            'Loudness':           feat.get('loudness', ''),
            'Mode':               feat.get('mode', ''),
            'Speechiness':        feat.get('speechiness', ''),
            'Acousticness':       feat.get('acousticness', ''),
            'Instrumentalness':   feat.get('instrumentalness', ''),
            'Liveness':           feat.get('liveness', ''),
            'Valence':            feat.get('valence', ''),
            'Tempo':              feat.get('tempo', ''),
            'Time Signature':     feat.get('time_signature', ''),
        })

    # ------------------------------------------------------------------
    # Step 5 — Save CSV (same format as Exportify, reusable by download.py)
    # ------------------------------------------------------------------
    csv_path = Path(f"{playlist_name}.csv")
    with open(csv_path, 'w', newline='', encoding='utf-8') as f:
        writer = csv.DictWriter(f, fieldnames=PLAYLIST_CSV_FIELDS)
        writer.writeheader()
        writer.writerows(rows)
    _log(f"saved {csv_path} ({len(rows)} rows)")

    if DEBUG:
        _debug_csv(csv_path, rows=3)

    tracks = [
        {
            'name':        r['Track Name'],
            'artist':      r['Artist Name(s)'].replace(';', ', '),
            'duration_ms': int(r.get('Duration (ms)') or 0),
        }
        for r in rows
    ]
    return playlist_name, tracks


def fetch_album(url_or_id: str, log_file=None) -> tuple[str, list[dict]]:
    """
    Fetch all tracks from a Spotify album.
    Returns (folder_name, tracks) where folder_name is 'Artist - Album'
    and tracks is ready for the download pipeline.
    """
    def _log(msg: str) -> None:
        if log_file:
            log_write(log_file, f"Spotify  {msg}")

    try:
        sp = _get_client()
    except BaseException as e:
        _log(f"ERROR getting Spotify client: {e}")
        raise

    try:
        album_id = _extract_id(url_or_id, kind='album')
    except BaseException as e:
        _log(f"ERROR parsing album ID from {url_or_id!r}: {e}")
        raise
    _log(f"album ID: {album_id}")

    try:
        meta        = sp.album(album_id)
        album_name  = _safe_name(meta['name'])
        album_artist = _safe_name(meta['artists'][0]['name']) if meta['artists'] else 'Unknown'
    except BaseException as e:
        _log(f"ERROR fetching album metadata: {e}")
        raise
    _log(f"album: {album_artist} — {album_name}")

    _log("fetching track list...")
    try:
        with _spinner("Fetching track list", lambda: f"track list — {len(raw_items)} tracks"):
            raw_items = []
            offset    = 0
            while True:
                page = sp._get(f"albums/{album_id}/tracks", limit=50, offset=offset)
                for item in (page.get('items') or []):
                    if item:
                        raw_items.append(item)
                if not page.get('next'):
                    break
                offset += 50
    except BaseException as e:
        _log(f"ERROR fetching track list: {e}")
        raise
    _log(f"track list: {len(raw_items)} tracks")

    tracks = [
        {
            'name':        t['name'],
            'artist':      ', '.join(a['name'] for a in t['artists']),
            'duration_ms': t.get('duration_ms', 0),
        }
        for t in raw_items
    ]

    folder_name = f"{album_artist} - {album_name}"
    return folder_name, tracks


def _debug_csv(csv_path: Path, rows: int = 3) -> None:
    """Print the first N rows of the saved CSV, one field per line, for inspection."""
    import csv as _csv
    print(f"\n── DEBUG: {csv_path} (first {rows} rows) " + "─" * 30)
    with open(csv_path, newline='', encoding='utf-8') as f:
        reader = _csv.DictReader(f)
        for i, row in enumerate(reader):
            if i >= rows:
                break
            print(f"\n  Row {i + 1}:")
            for field, value in row.items():
                # Only print fields that have a value to keep it readable
                if value:
                    print(f"    {field:<22} {value}")
    print("\n" + "─" * 56 + "\n")
