# spotify-dl

Download your Spotify playlists and albums as MP3s. Point it at a playlist URL, an album URL, a playlist ID, or a local CSV export - it searches YouTube for each track, filters out live versions and covers, and saves everything neatly into a folder.

Failed tracks are automatically retried once. Anything that still doesn't make it gets written to `failures.csv` in a format you can feed straight back in.

---

## What you need

- Python 3.10+
- [yt-dlp](https://github.com/yt-dlp/yt-dlp) installed and accessible in your PATH
- A Spotify developer app (free, takes about 2 minutes - see below)

---

## Setup

### 1. Clone the repo and install dependencies

```bash
git clone https://github.com/yourusername/spotify-dl
cd spotify-dl
pip install -r requirements.txt
```

### 2. Create a Spotify app

1. Go to the [Spotify Developer Dashboard](https://developer.spotify.com/dashboard) and log in
2. Click **Create App**
3. Give it any name and description - it doesn't matter
4. Under **Redirect URIs**, add `http://127.0.0.1:9900` and save
5. Your **Client ID** and **Client Secret** are shown on the app's settings page

### 3. Add your credentials

Copy `.env.example` to `.env` and fill in your details:

```bash
cp .env.example .env
```

```env
SPOTIFY_CLIENT_ID=your_client_id_here
SPOTIFY_CLIENT_SECRET=your_client_secret_here
SPOTIFY_REDIRECT_URI=http://127.0.0.1:9900
```

The first time you run the app, a browser window will open asking you to authorise it with your Spotify account. After that, your token is cached in `.spotify_token_cache` and you won't need to do it again.

---

## Usage

```bash
# Download a playlist
python download.py https://open.spotify.com/playlist/37i9dQZEVXbMDoHDwVN2tF

# Download an album
python download.py https://open.spotify.com/album/4LH4d3cOWNNsVw41Gqt2kv

# Or just paste the playlist/album ID
python download.py 37i9dQZEVXbMDoHDwVN2tF

# Use a local CSV exported from Exportify (no Spotify credentials needed)
python download.py my_playlist        # reads my_playlist.csv

# Retry anything that failed last time
python download.py failures
```

You can also run it as a module if you prefer:

```bash
python -m src https://open.spotify.com/playlist/...
```

Playlists are saved into `downloads/<playlist name>/`. Albums are saved into `downloads/<Artist> - <Album>/`. A timestamped log of the full run is written to `temp/logs/` while it's running - it captures every download attempt, any errors, and the final result. The temp folder is cleaned up automatically when the run finishes.

---

## How live versions are filtered out

When Spotify provides a track duration, the downloader searches for the top 5 YouTube results instead of just the first one. It then filters out anything that's more than 30 seconds longer than the studio version, or has words like "live", "concert", "acoustic", "karaoke", "festival", or "tribute" in the title. The first result that passes both checks gets downloaded.

---

## Failures

Any track that fails both download attempts is written to `failures.csv`. The file uses the same column format as a Spotify CSV export, so you can retry it directly:

```bash
python download.py failures
```

---

## Configuration

Everything tuneable lives in `src/config.py`:

| Setting                             | Default        | Description                                                                                         |
| ----------------------------------- | -------------- | --------------------------------------------------------------------------------------------------- |
| `AUDIO_FORMAT`                      | `mp3`          | Output audio format                                                                                 |
| `AUDIO_QUALITY`                     | `0`            | VBR quality level - 0 is best                                                                       |
| `DELAY_MIN` / `DELAY_MAX`           | `0.2` / `2.5`s | Random pause between downloads                                                                      |
| `COOLDOWN_CHANCE`                   | `2.5%`         | Probability of a longer cooldown pause                                                              |
| `COOLDOWN_MIN` / `COOLDOWN_MAX`     | `5` / `40`s    | Duration range for cooldown pauses                                                                  |
| `REMOVE_TEMP_ON_COMPLETION`         | `True`         | Delete temp folder (and logs) when done                                                             |
| `REMOVE_PLAYLIST_CSV_ON_COMPLETION` | `True`         | Delete the intermediate CSV when done                                                               |
| `FETCH_SPOTIFY_ENRICHMENT`          | `False`        | Fetch genres, labels, and audio features - only works for Spotify apps created before November 2024 |
| `DEBUG`                             | `False`        | Print the first few rows of the fetched CSV for inspection                                          |

---

## Project structure

```
spotify-dl/
├── download.py       ← entry point
├── requirements.txt
├── .env              ← your credentials
├── .env.example      ← env template
└── src/
    ├── cli.py        ← main download logic
    ├── spotify.py    ← Spotify API integration
    ├── core.py       ← yt-dlp download logic and logging
    ├── display.py    ← terminal UI
    └── config.py     ← all settings
```
