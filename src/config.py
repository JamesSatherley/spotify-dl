# ---------------------------------------------------------------------------
# Timing
# ---------------------------------------------------------------------------

# Short pause between each download (seconds)
DELAY_MIN = 0.2
DELAY_MAX = 2.5

# Probability (0–1) of triggering a longer cooldown instead of a short pause
COOLDOWN_CHANCE = 0.025
COOLDOWN_MIN    = 5    # seconds
COOLDOWN_MAX    = 40   # seconds

# ---------------------------------------------------------------------------
# yt-dlp audio
# ---------------------------------------------------------------------------

AUDIO_FORMAT  = 'mp3'
AUDIO_QUALITY = '0'    # 0 = best VBR

# ---------------------------------------------------------------------------
# Display
# ---------------------------------------------------------------------------

BAR_WIDTH = 42         # character width of the progress bar

# ---------------------------------------------------------------------------
# Paths  (all relative to wherever you run download.py from)
# ---------------------------------------------------------------------------

OUTPUT_DIR    = 'downloads'     # parent folder for all downloaded playlists
TEMP_DIR      = 'temp'          # yt-dlp intermediate / partial files + run log
FAILURES_FILE = 'failures.csv'  # failed tracks, in playlist CSV format (re-runnable)

# ---------------------------------------------------------------------------
# Behaviour
# ---------------------------------------------------------------------------

REMOVE_TEMP_ON_COMPLETION     = True   # delete the temp/ folder (inc. logs) when the run finishes
REMOVE_PLAYLIST_CSV_ON_COMPLETION = True  # delete the <playlist>.csv after downloading

# Print the first 3 rows of the fetched CSV after a Spotify export so you can
# verify the column values match what Exportify produces.
DEBUG = False

# ---------------------------------------------------------------------------
# CSV schema
# Matches the column order exported by Exportify / the Spotify CSV format.
# failures.csv uses this header so it can be fed straight back into download.py.
# ---------------------------------------------------------------------------

# ---------------------------------------------------------------------------
# Spotify API credentials
# Loaded from .env — copy .env.example to .env and fill in your values.
# Get credentials from https://developer.spotify.com/dashboard → Create App
# ---------------------------------------------------------------------------

import os
from dotenv import load_dotenv
load_dotenv()

# Spotify's November 2024 API restrictions mean that new apps cannot access
# the /artists, /albums, or /audio-features batch endpoints — they always
# return 403. Set True only if your app was created before that cutoff.
FETCH_SPOTIFY_ENRICHMENT = False

SPOTIFY_CLIENT_ID     = os.getenv('SPOTIFY_CLIENT_ID', '')
SPOTIFY_CLIENT_SECRET = os.getenv('SPOTIFY_CLIENT_SECRET', '')
SPOTIFY_REDIRECT_URI  = os.getenv('SPOTIFY_REDIRECT_URI', 'http://127.0.0.1:9900')

# ---------------------------------------------------------------------------
# CSV schema
# Matches the column order exported by Exportify / the Spotify CSV format.
# failures.csv uses this header so it can be fed straight back into download.py.
# ---------------------------------------------------------------------------

PLAYLIST_CSV_FIELDS = [
    'Track URI', 'Track Name', 'Album Name', 'Artist Name(s)',
    'Release Date', 'Duration (ms)', 'Popularity', 'Explicit',
    'Added By', 'Added At', 'Genres', 'Record Label',
    'Danceability', 'Energy', 'Key', 'Loudness', 'Mode',
    'Speechiness', 'Acousticness', 'Instrumentalness',
    'Liveness', 'Valence', 'Tempo', 'Time Signature',
]
