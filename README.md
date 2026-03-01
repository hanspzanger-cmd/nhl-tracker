# NHL Tracker

A lightweight desktop widget that displays live NHL scores, stats, and notifications. Built with Python and tkinter.

![macOS](https://img.shields.io/badge/macOS-000000?logo=apple&logoColor=white)
![Windows](https://img.shields.io/badge/Windows-0078D6?logo=windows&logoColor=white)
![Python 3.10+](https://img.shields.io/badge/Python-3.10+-3776AB?logo=python&logoColor=white)

## Features

- **Live scoreboard** — Displays all games for the selected date with team logos, scores, period, and clock
- **Game detail panel** — Click any game card for an expanded view with team records, skater stats (G, A, P, +/-, SOG, TOI, HIT, PIM), and goalie stats (SV, SA, SV%, GA)
- **Goal horn** — Plays an audio alert when a goal is scored
- **Visual notifications** — Cards flash red on goals and yellow during power plays
- **Shootout tracking** — Displays shot-by-shot results during shootouts
- **Auto-refresh** — Updates every 15 seconds with a manual refresh option
- **Date navigation** — Browse past and upcoming games with arrow keys or on-screen buttons
- **Settings panel** — Toggle goal horn, goal flash, and power play flash independently; settings persist across sessions
- **Dark theme** — Apple-inspired glass/vibrancy aesthetic

## Screenshots

*The app runs as a slim sidebar anchored to the right edge of your screen.*

## Quick Start

### Run from source

```bash
git clone https://github.com/hanspzanger-cmd/nhl-tracker.git
cd nhl-tracker
pip install Pillow
python app.py
```

### Build a standalone app

```bash
pip install -r requirements.txt
python build.py
```

This produces:
- **macOS** — `dist/NHL Tracker.app` (drag to Applications or double-click)
- **Windows** — `dist/NHL Tracker/NHL Tracker.exe`

Pass `--clean` to remove previous build artifacts before building:

```bash
python build.py --clean
```

## Project Structure

```
nhl-tracker/
├── app.py             # Main GUI application (tkinter)
├── nhl_api.py         # NHL API client and data parsing
├── build.py           # Cross-platform PyInstaller build script
├── requirements.txt   # Python dependencies
├── goal_horn.wav      # Goal horn audio
├── logos/             # Team logo PNGs (34 teams)
└── .gitignore
```

## Technical Details

### Architecture

| Component | Description |
|-----------|-------------|
| `app.py` | GUI layer — `NHLTrackerApp` (main window), `GameCard` (score tiles), `GameDetailPanel` (expanded stats), `SettingsPanel` (notification toggles) |
| `nhl_api.py` | Stateless API client wrapping `api-web.nhle.com/v1` — fetches schedules, boxscores, play-by-play, and standings |
| `build.py` | PyInstaller wrapper that bundles logos, audio, and the API module into a standalone app for the current platform |

### Data Flow

1. A background thread polls the NHL schedule API every 15 seconds
2. For each live game, the app fetches boxscore (player stats, SOG), play-by-play (power play detection), and landing data (shootout events)
3. `GameCard.update_game()` diffs the new data against the previous state to trigger goal horns and flash animations
4. The detail panel, when open, runs its own 15-second refresh for standings and per-player boxscore stats

### API

All data comes from the public NHL API (`api-web.nhle.com/v1`). No API key required. Endpoints used:

- `schedule/{date}` — Daily game list
- `gamecenter/{id}/boxscore` — Player stats and shots on goal
- `gamecenter/{id}/play-by-play` — Penalty tracking for power play detection
- `gamecenter/{id}/landing` — Shootout events and game summary
- `standings/now` — Team records, streaks, and rankings

### Platform Notes

- **macOS** — Uses `afplay` for audio, SF Pro Display font, native mousewheel deltas
- **Windows** — Uses `winsound` for audio, Segoe UI font, scaled mousewheel deltas
- **Linux** — Uses `aplay` for audio; tkinter must be installed (`sudo apt install python3-tk`)

## Requirements

- Python 3.10+
- [Pillow](https://python-pillow.org/) — Image loading for team logos
- [PyInstaller](https://pyinstaller.org/) — Only needed for building standalone apps

## License

MIT
