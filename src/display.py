import os
import sys
import time

# Enable ANSI VT escape codes on Windows
os.system('')

# ---------------------------------------------------------------------------
# ANSI colours
# ---------------------------------------------------------------------------

GREEN   = '\033[92m'
CYAN    = '\033[96m'
YELLOW  = '\033[93m'
RED     = '\033[91m'
MAGENTA = '\033[95m'
DIM     = '\033[2m'
BOLD    = '\033[1m'
RESET   = '\033[0m'

# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

from .config import BAR_WIDTH


def _write(text: str) -> None:
    sys.stdout.write(text)
    sys.stdout.flush()


def _render_bar(current: int, total: int, paused: bool = False, secs: int = 0) -> str:
    """
    Render one line: coloured filled dashes, dim empty dashes, percentage, count.
    Goes red/magenta during cooldown and appends a live 'paused Xs' countdown.
    """
    filled = int(BAR_WIDTH * current / total) if total > 0 else 0
    empty  = BAR_WIDTH - filled
    color  = RED if paused else CYAN
    bar    = f"{color}{'━' * filled}{DIM}{'━' * empty}{RESET}"
    pct    = f"{BOLD}{int(100 * current / total):3d}%{RESET}"
    count  = f"{DIM}{current}/{total}{RESET}"
    suffix = f"    {MAGENTA}paused {secs}s{RESET}" if paused else ""
    return f"{bar} {pct}  {count}{suffix}"

# ---------------------------------------------------------------------------
# Sticky-bar UI
#
# Managed area is always three rows tall:
#   [track line]   — most recently started track (scrolls into history)
#   [blank]        — visual gap
#   [bar]          — progress bar, always redrawn in place
#
# The cursor sits one line below the bar. Cursor jump counts:
#   ↑2  →  blank line
#   ↑3  →  track line  (used by update_track_done)
#   ↑1  →  bar line    (used by countdown_pause)
# ---------------------------------------------------------------------------

def init_bar(total: int) -> None:
    """Print the initial blank + bar. Call once before the download loop."""
    _write(f"\n{_render_bar(0, total)}\n")


def print_track_start(i: int, total: int, artist: str, title: str) -> None:
    """
    Scroll the blank line upward by replacing it with the new track line,
    then reprint the blank gap and bar below.
    Shows '···' while the track is downloading.
    """
    track = f"{BOLD}[{i}/{total}]{RESET}  {artist} - {title}  {DIM}···{RESET}"
    bar   = _render_bar(i - 1, total)
    # ↑2 to blank → overwrite with track → blank → bar
    _write(f"\033[2A\033[2K{track}\n\033[2K\n\033[2K{bar}\n")


def update_track_done(i: int, total: int, artist: str, title: str, success: bool) -> None:
    """
    Replace '···' on the track line with ✓ or ✗ and advance the bar.
    """
    status = f"{GREEN}✓{RESET}" if success else f"{RED}✗{RESET}"
    track  = f"{BOLD}[{i}/{total}]{RESET}  {artist} - {title}  {status}"
    bar    = _render_bar(i, total)
    # ↑3 to track line → update → skip blank → update bar
    _write(f"\033[3A\033[2K{track}\n\n\033[2K{bar}\n")


def countdown_pause(i: int, total: int, secs: int) -> None:
    """
    Tick a cooldown countdown on the bar line in red/magenta,
    then restore the normal bar when finished.
    """
    for remaining in range(secs, 0, -1):
        _write(f"\033[1A\033[2K{_render_bar(i, total, paused=True, secs=remaining)}\n")
        time.sleep(1)
    # Restore normal bar colour
    _write(f"\033[1A\033[2K{_render_bar(i, total)}\n")

# ---------------------------------------------------------------------------
# Non-bar output
# ---------------------------------------------------------------------------

def print_header(name: str, total: int, out_dir: str) -> None:
    print(f"\n{BOLD}{CYAN}  {name}{RESET}  {DIM}{total} tracks  →  ./{out_dir}/{RESET}\n")


def print_summary(total: int, failed: int) -> None:
    """Erase the blank + bar and print the final summary."""
    _write("\033[2A\033[2K\n\033[2K")
    ok = total - failed
    if failed:
        print(
            f"{GREEN}{BOLD}{ok}/{total}{RESET} downloaded"
            f"  {DIM}·{RESET}  "
            f"{RED}{failed} failed — see failures.txt{RESET}\n"
        )
    else:
        print(f"{GREEN}{BOLD}All {total} tracks downloaded.{RESET}\n")
