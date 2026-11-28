# NHL Tracker

A small desktop widget that sits on the right edge of your screen and shows live NHL scores, stats, and standings. Built with Python and tkinter.

![macOS](https://img.shields.io/badge/macOS-000000?logo=apple&logoColor=white)
![Windows](https://img.shields.io/badge/Windows-0078D6?logo=windows&logoColor=white)
![Python 3.10+](https://img.shields.io/badge/Python-3.10+-3776AB?logo=python&logoColor=white)

## Features

The main window is a slim sidebar listing every game for the selected date, with team logos, scores, period, and clock. It refreshes every 15 seconds, and you can force a refresh from the arrow in the header.

Click any game card to open a detail panel with team records and full box score numbers: goals, assists, points, plus/minus, shots, time on ice, hits, and penalty minutes for skaters, plus saves, shots against, save percentage, and goals against for goalies. Live games keep the panel updated on their own 15 second timer.

The Standings link under the NHL logo opens a separate window split into Eastern and Western conferences, each broken out by division. Every team shows games played, record, points, point percentage, last ten, and current streak.

Other things it does:

- Plays a goal horn when a team scores
- Flashes cards red on goals and yellow during power plays
- Shows shot by shot results during a shootout
- Browses other dates with the arrow buttons, or click the date to jump back to today
- Remembers your notification preferences between sessions

Goal horn, goal flash, and power play flash can each be turned off independently from the gear icon at the bottom.

## Running it

From source:

```bash
git clone https://github.com/hanspzanger-cmd/nhl-tracker.git
cd nhl-tracker
pip install Pillow
python app.py
```

To build a standalone app:

```bash
pip install -r requirements.txt
python build.py
```

That produces `dist/NHL Tracker.app` on macOS and `dist/NHL Tracker/NHL Tracker.exe` on Windows. Add `--clean` to wipe previous build artifacts first.

Prebuilt macOS and Windows downloads are on the [releases page](https://github.com/hanspzanger-cmd/nhl-tracker/releases).

## How it works

`app.py` holds the whole GUI. `NHLTrackerApp` is the sidebar, `GameCard` is a score tile, `GameDetailPanel` is the expanded box score, `StandingsPanel` is the standings window, and `SettingsPanel` holds the toggles. `nhl_api.py` is a stateless client for the public NHL API plus the parsing helpers that turn its responses into something the UI can use. `build.py` wraps PyInstaller.

A background thread polls the schedule every 15 seconds. For each live game it also pulls the box score for player stats and shots, the play by play to work out power play situations, and the landing data during a shootout. Network calls all happen off the UI thread, so clicking around never blocks the window.

`GameCard.update_game()` compares incoming data against the previous state, which is what triggers goal horns and flash animations.

### Fonts and logos

Two constants near the top of `app.py` control the detail panel's size:

```python
DETAIL_FONT_SCALE = 1.25   # scales every label in the detail panel
DETAIL_LOGO_SIZE = 48      # base logo size, multiplied by the scale above
```

Change `DETAIL_FONT_SCALE` and the fonts, column widths, window width, and logos all move together. Team logos are 256x256 PNGs rendered from the league's vector files, so they stay sharp well past their current size.

### API

Everything comes from `api-web.nhle.com/v1`. No key required.

| Endpoint | Used for |
|----------|----------|
| `schedule/{date}` | Daily game list |
| `gamecenter/{id}/boxscore` | Player stats and shots on goal |
| `gamecenter/{id}/play-by-play` | Penalty tracking for power play detection |
| `gamecenter/{id}/landing` | Shootout events and game summary |
| `standings/now` | Records, streaks, and rankings |

### Settings file

Preferences are stored outside the application bundle, so the app never writes to its own install directory:

- macOS: `~/Library/Application Support/NHL Tracker/settings.json`
- Windows: `%APPDATA%\NHL Tracker\settings.json`
- Linux: `$XDG_CONFIG_HOME/NHL Tracker/settings.json`, falling back to `~/.config`

Older versions kept this file next to the executable. If one is there it gets read once and migrated.

### Platform notes

Audio uses `afplay` on macOS, `winsound` on Windows, and `aplay` on Linux. Fonts default to SF Pro Display on macOS and Segoe UI elsewhere. Mousewheel deltas are scaled per platform. On Linux you may need to install tkinter separately with `sudo apt install python3-tk`.

## Requirements

Python 3.10 or newer, and [Pillow](https://python-pillow.org/) for logo loading. [PyInstaller](https://pyinstaller.org/) is only needed if you are building a standalone app.

## License

MIT
