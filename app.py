"""
NHL Live Game Tracker
A desktop widget with Apple glass/vibrancy aesthetic.
"""

__version__ = "1.1.1"

import os
import sys

# Set library path for homebrew cairo on macOS (needed for SVG support)
if sys.platform == "darwin":
    homebrew_lib = "/opt/homebrew/lib"
    if os.path.exists(homebrew_lib):
        current_path = os.environ.get("DYLD_LIBRARY_PATH", "")
        if homebrew_lib not in current_path:
            os.environ["DYLD_LIBRARY_PATH"] = f"{homebrew_lib}:{current_path}" if current_path else homebrew_lib

import tkinter as tk
from tkinter import ttk
from datetime import datetime, timezone, timedelta
from typing import Dict, List, Optional
import threading
import time
import json
import urllib.request
import sys
from io import BytesIO
import math

# Try to import PIL for logo support
try:
    from PIL import Image, ImageTk
    PIL_AVAILABLE = True
except ImportError as e:
    PIL_AVAILABLE = False
    print(f"Note: Pillow not available: {e}")

# Try to import cairosvg for SVG support
SVG_AVAILABLE = False
cairosvg = None
try:
    import cairosvg as _cairosvg
    # Test that it actually works
    _cairosvg.svg2png(bytestring=b'<svg xmlns="http://www.w3.org/2000/svg" width="1" height="1"></svg>')
    cairosvg = _cairosvg
    SVG_AVAILABLE = True
except Exception:
    # Cairo not available or not working - logos will not load
    pass

print(f"PIL_AVAILABLE={PIL_AVAILABLE}, SVG_AVAILABLE={SVG_AVAILABLE}")

from nhl_api import NHLApi, parse_game_info, get_team_record_from_standings, calculate_powerplay_status, parse_shootout_from_landing

# For flash timing
import time as time_module
import subprocess

# Paths - handle both normal execution and PyInstaller frozen bundles
if getattr(sys, 'frozen', False):
    # PyInstaller bundle: data files in temp _MEIPASS, settings next to executable
    BUNDLE_DIR = sys._MEIPASS
    APP_DIR = os.path.dirname(sys.executable)
else:
    BUNDLE_DIR = os.path.dirname(os.path.abspath(__file__))
    APP_DIR = BUNDLE_DIR

SCRIPT_DIR = BUNDLE_DIR  # backward compat for any remaining references
GOAL_HORN_PATH = os.path.join(BUNDLE_DIR, "goal_horn.wav")


def _user_config_dir() -> str:
    """Per-user, writable configuration directory for this app."""
    if sys.platform == "darwin":
        base = os.path.expanduser("~/Library/Application Support")
    elif sys.platform == "win32":
        base = os.environ.get("APPDATA") or os.path.expanduser("~")
    else:
        base = os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config")
    return os.path.join(base, "NHL Tracker")


# Settings live outside the app bundle. Writing inside it breaks the code
# signature, and silently fails when the app is installed somewhere the user
# cannot write, such as /Applications.
SETTINGS_DIR = _user_config_dir()
SETTINGS_PATH = os.path.join(SETTINGS_DIR, "settings.json")
LEGACY_SETTINGS_PATH = os.path.join(APP_DIR, "settings.json")
DEFAULT_SETTINGS = {"goal_horn": True, "goal_flash": True, "powerplay_flash": True}


def load_settings() -> dict:
    """Load settings, migrating from the old in-bundle location when present."""
    for path in (SETTINGS_PATH, LEGACY_SETTINGS_PATH):
        try:
            with open(path, "r") as f:
                saved = json.load(f)
        except (FileNotFoundError, json.JSONDecodeError, OSError):
            continue
        # Merge with defaults so new keys are always present
        return {**DEFAULT_SETTINGS, **saved}
    return dict(DEFAULT_SETTINGS)


def save_settings(settings: dict):
    """Save settings dict to JSON file in the per-user config directory."""
    try:
        os.makedirs(SETTINGS_DIR, exist_ok=True)
        with open(SETTINGS_PATH, "w") as f:
            json.dump(settings, f, indent=2)
    except Exception as e:
        print(f"Failed to save settings: {e}")


def format_final_status(game_data: dict) -> str:
    """Final label for a finished game, noting an overtime or shootout ending.

    In the regular season overtime is period 4 and a shootout is period 5.
    Playoff games have no shootout and keep adding periods, so period 5 there
    is the second overtime, period 6 the third, and so on.
    """
    ending = (game_data.get("last_period_type") or game_data.get("period_type") or "").upper()
    if ending == "SO":
        return "Final/SO"
    if ending == "OT":
        try:
            overtimes = int(game_data.get("period") or 4) - 3
        except (TypeError, ValueError):
            overtimes = 1
        return "Final/OT" if overtimes <= 1 else f"Final/{overtimes}OT"
    return "Final"


def play_goal_horn(loops=3):
    """Play the goal horn sound effect in a background thread."""
    def _play():
        try:
            if os.path.exists(GOAL_HORN_PATH):
                for _ in range(loops):
                    # Use afplay on macOS (built-in, no dependencies)
                    if sys.platform == "darwin":
                        subprocess.run(["afplay", GOAL_HORN_PATH],
                                       stdout=subprocess.DEVNULL,
                                       stderr=subprocess.DEVNULL)
                    # Use aplay on Linux
                    elif sys.platform.startswith("linux"):
                        subprocess.run(["aplay", GOAL_HORN_PATH],
                                       stdout=subprocess.DEVNULL,
                                       stderr=subprocess.DEVNULL)
                    # Use built-in winsound on Windows
                    elif sys.platform == "win32":
                        import winsound
                        winsound.PlaySound(GOAL_HORN_PATH, winsound.SND_FILENAME)
        except Exception:
            pass  # Silently fail if sound can't play

    threading.Thread(target=_play, daemon=True).start()

# Glass theme colors
GLASS = {
    "bg": "#1c1c1e",              # Dark background
    "card": "#2c2c2e",            # Card background
    "card_hover": "#3a3a3c",      # Card hover
    "text": "#ffffff",            # Primary text
    "text_secondary": "#98989d",  # Secondary text
    "text_tertiary": "#636366",   # Tertiary text
    "accent": "#0a84ff",          # Blue accent
    "red": "#ff453a",             # Red (goals/live)
    "yellow": "#ffd60a",          # Yellow (power play)
    "green": "#30d158",           # Green
    "separator": "#38383a",       # Separator lines
    "border": "#3a3a3c",          # Border color
}

# SF Pro inspired font (falls back to system fonts)
FONT_FAMILY = "SF Pro Display" if sys.platform == "darwin" else "Segoe UI"

# Font scale for the expanded game detail window (1.0 = original sizes).
# Bump this one number to resize every label in GameDetailPanel together.
DETAIL_FONT_SCALE = 1.25


def detail_font(size: int, weight: str = "normal"):
    """Build a scaled font tuple for the game detail panel."""
    scaled = max(1, round(size * DETAIL_FONT_SCALE))
    return (FONT_FAMILY, scaled) if weight == "normal" else (FONT_FAMILY, scaled, weight)


def detail_px(px: int) -> int:
    """Scale a pixel measurement (column widths, window size) alongside the fonts."""
    return max(1, round(px * DETAIL_FONT_SCALE))


# Team logo size in the expanded game detail window, as a base size at scale 1.0.
# Source PNGs are 64x64, so the rendered size (base * DETAIL_FONT_SCALE) is
# cleanest at or below 64.
DETAIL_LOGO_SIZE = 48


# Logo cache to avoid reloading
LOGO_CACHE: Dict[str, 'ImageTk.PhotoImage'] = {}
LOGO_SIZE = 20  # Logo size in pixels

# Width, in characters, of the status column on a game card. Wide enough for
# the longest label it holds, "Final/SO", so the team rows stay aligned.
STATUS_WIDTH = 8


LOGOS_DIR = os.path.join(SCRIPT_DIR, "logos")
print(f"LOGOS_DIR={LOGOS_DIR}, exists={os.path.exists(LOGOS_DIR)}")
if os.path.exists(LOGOS_DIR):
    print(f"Logo files: {os.listdir(LOGOS_DIR)[:5]}...")

def load_team_logo(logo_id: str, size: int = LOGO_SIZE) -> Optional['ImageTk.PhotoImage']:
    """Load and cache a team logo. Checks bundled PNGs first, then downloads SVG."""
    if not PIL_AVAILABLE or not logo_id:
        return None

    # Check cache first
    cache_key = f"{logo_id}_{size}"
    if cache_key in LOGO_CACHE:
        return LOGO_CACHE[cache_key]

    try:
        image = None

        # Try bundled PNG first
        local_path = os.path.join(LOGOS_DIR, f"{logo_id}.png")
        if os.path.exists(local_path):
            image = Image.open(local_path)
        else:
            # Fall back to downloading SVG from NHL CDN
            url = f"https://assets.nhle.com/logos/nhl/svg/{logo_id}_dark.svg"
            request = urllib.request.Request(url, headers={"User-Agent": "NHL-Tracker/1.0"})
            with urllib.request.urlopen(request, timeout=5) as response:
                image_data = response.read()

            if b'<svg' in image_data[:200]:
                if SVG_AVAILABLE:
                    png_data = cairosvg.svg2png(bytestring=image_data, output_width=size, output_height=size)
                    image = Image.open(BytesIO(png_data))
                else:
                    return None
            else:
                image = Image.open(BytesIO(image_data))

        if image is None:
            return None

        image = image.convert("RGBA")
        image = image.resize((size, size), Image.Resampling.LANCZOS)

        photo = ImageTk.PhotoImage(image)
        LOGO_CACHE[cache_key] = photo
        return photo
    except Exception as e:
        print(f"Logo load error for {logo_id}: {e}")
        return None


class RoundedFrame(tk.Canvas):
    """A frame with rounded corners using Canvas with smooth_rounded_rectangle."""

    def __init__(self, parent, bg_color, corner_radius=12, **kwargs):
        super().__init__(parent, highlightthickness=0, **kwargs)
        self.bg_color = bg_color
        self.corner_radius = corner_radius
        self.parent_bg = parent.cget('bg')
        self.configure(bg=self.parent_bg)

        # Create inner frame to hold content - positioned inside the rounded area
        self.inner = tk.Frame(self, bg=bg_color)
        self.inner_window = self.create_window(0, 0, window=self.inner, anchor=tk.NW)

        self.bind("<Configure>", self._on_configure)
        # Draw after a brief delay to ensure dimensions are set
        self.after(10, self._draw_rounded_rect)

    def _on_configure(self, event):
        self._draw_rounded_rect()

    def _draw_rounded_rect(self):
        self.delete("rounded_bg")
        w = self.winfo_width()
        h = self.winfo_height()
        if w <= 1 or h <= 1:
            return

        r = min(self.corner_radius, w//2, h//2)

        # Create rounded rectangle path using create_polygon with many points for smooth curves
        points = []
        steps = 15  # More steps = smoother curves

        # Top-left corner
        for i in range(steps + 1):
            angle = math.pi + (math.pi / 2) * (i / steps)
            points.extend([r + r * math.cos(angle), r + r * math.sin(angle)])

        # Top-right corner
        for i in range(steps + 1):
            angle = -math.pi / 2 + (math.pi / 2) * (i / steps)
            points.extend([w - r + r * math.cos(angle), r + r * math.sin(angle)])

        # Bottom-right corner
        for i in range(steps + 1):
            angle = 0 + (math.pi / 2) * (i / steps)
            points.extend([w - r + r * math.cos(angle), h - r + r * math.sin(angle)])

        # Bottom-left corner
        for i in range(steps + 1):
            angle = math.pi / 2 + (math.pi / 2) * (i / steps)
            points.extend([r + r * math.cos(angle), h - r + r * math.sin(angle)])

        if len(points) >= 6:
            self.create_polygon(points, fill=self.bg_color, outline=self.bg_color,
                              smooth=True, tags="rounded_bg")

        self.tag_lower("rounded_bg")

        # Position inner frame - minimal left padding to avoid clipping status
        pad_x = 2
        pad_y = 4
        self.coords(self.inner_window, pad_x, pad_y)
        self.itemconfig(self.inner_window, width=max(1, w - pad_x * 2), height=max(1, h - pad_y * 2))

    def set_bg(self, color):
        self.bg_color = color
        self.inner.configure(bg=color)
        self._draw_rounded_rect()


class GameCard(tk.Frame):
    """A card widget displaying a single game's information."""

    TEAM_COLORS = {
        "ANA": "#F47A38", "ARI": "#8C2633", "BOS": "#FFB81C", "BUF": "#002654",
        "CGY": "#D2001C", "CAR": "#CC0000", "CHI": "#CF0A2C", "COL": "#6F263D",
        "CBJ": "#002654", "DAL": "#006847", "DET": "#CE1126", "EDM": "#041E42",
        "FLA": "#041E42", "LAK": "#111111", "MIN": "#154734", "MTL": "#AF1E2D",
        "NSH": "#FFB81C", "NJD": "#CE1126", "NYI": "#00539B", "NYR": "#0038A8",
        "OTT": "#C52032", "PHI": "#F74902", "PIT": "#FCB514", "SJS": "#006D75",
        "SEA": "#99D9D9", "STL": "#002F87", "TBL": "#002868", "TOR": "#00205B",
        "UTA": "#6CACE4", "VAN": "#00205B", "VGK": "#B4975A", "WSH": "#041E42",
        "WPG": "#041E42",
    }

    def __init__(self, parent, game_data: dict, on_click=None, settings: dict = None, **kwargs):
        super().__init__(parent, **kwargs)
        self.game_data = game_data
        self.on_click = on_click
        self.settings = settings or {}
        self.default_bg = GLASS["card"]
        self.configure(bg=GLASS["bg"])

        # Create rounded container
        self.rounded_container = RoundedFrame(self, self.default_bg, corner_radius=14, height=72)
        self.rounded_container.pack(fill=tk.X, expand=True, padx=2, pady=2)
        self.rounded_container.inner.configure(padx=10, pady=10)

        # Track active flash animations
        self.away_flash_id = None
        self.home_flash_id = None
        self.away_flash_end_time = 0
        self.home_flash_end_time = 0

        self._create_widgets()

        # Bind click and hover events
        self.bind("<Button-1>", self._handle_click)
        self.rounded_container.bind("<Button-1>", self._handle_click)
        self.rounded_container.bind("<Enter>", self._on_enter)
        self.rounded_container.bind("<Leave>", self._on_leave)
        for child in self.rounded_container.inner.winfo_children():
            self._bind_events_recursive(child)

    def _bind_events_recursive(self, widget):
        """Recursively bind events to all child widgets."""
        widget.bind("<Button-1>", self._handle_click)
        widget.bind("<Enter>", self._on_enter)
        widget.bind("<Leave>", self._on_leave)
        for child in widget.winfo_children():
            self._bind_events_recursive(child)

    def _on_enter(self, event):
        """Hover effect."""
        if not self.away_flash_id and not self.home_flash_id:
            self._set_all_bg(GLASS["card_hover"])

    def _on_leave(self, event):
        """Remove hover effect."""
        if not self.away_flash_id and not self.home_flash_id:
            self._set_all_bg(self.default_bg)

    def _set_all_bg(self, color):
        """Set background color for card and children."""
        self.rounded_container.set_bg(color)
        for widget in [self.main_frame, self.status_frame, self.teams_frame,
                       self.away_frame, self.home_frame, self.event_frame]:
            widget.configure(bg=color)
        for label in [self.status_label, self.away_name_label, self.away_score_label,
                      self.home_name_label, self.home_score_label, self.event_indicator,
                      self.away_logo_label, self.home_logo_label]:
            label.configure(bg=color)
        if hasattr(self, 'period_label'):
            self.period_label.configure(bg=color)
        # Only update shootout labels if they exist and are mapped
        if hasattr(self, 'away_shootout_label') and self.away_shootout_label.winfo_ismapped():
            self.away_shootout_label.configure(bg=color)
        if hasattr(self, 'home_shootout_label') and self.home_shootout_label.winfo_ismapped():
            self.home_shootout_label.configure(bg=color)

    def _handle_click(self, event):
        """Handle click on this card."""
        if self.on_click:
            self.on_click(self.game_data)

    def _get_team_color(self, abbrev: str) -> str:
        return self.TEAM_COLORS.get(abbrev, "#666666")

    def _load_logo_async(self, logo_url: str, label: tk.Label, team: str):
        """Load team logo asynchronously to avoid blocking UI."""
        if not PIL_AVAILABLE or not logo_url:
            return

        def load():
            photo = load_team_logo(logo_url)
            if photo and self.winfo_exists():
                # Store reference to prevent garbage collection
                if team == "away":
                    self._away_logo_photo = photo
                else:
                    self._home_logo_photo = photo
                self.after(0, lambda: self._set_logo(label, photo))

        threading.Thread(target=load, daemon=True).start()

    def _set_logo(self, label: tk.Label, photo):
        """Set logo image on label (must be called from main thread)."""
        try:
            if label.winfo_exists():
                label.configure(image=photo)
        except tk.TclError:
            pass  # Widget was destroyed

    def _create_widgets(self):
        away = self.game_data["away_team"]
        home = self.game_data["home_team"]
        state = self.game_data["game_state"]

        # Main container inside rounded frame
        self.main_frame = tk.Frame(self.rounded_container.inner, bg=self.default_bg)
        self.main_frame.pack(fill=tk.X, expand=True)

        # Status indicator (left side) - natural sizing with min width via label width
        self.status_frame = tk.Frame(self.main_frame, bg=self.default_bg)
        self.status_frame.pack(side=tk.LEFT, padx=(0, 8))

        if state in ("LIVE", "CRIT"):
            self.status_label = tk.Label(
                self.status_frame, text="LIVE", fg=GLASS["red"], bg=self.default_bg,
                font=(FONT_FAMILY, 10, "bold"), width=STATUS_WIDTH, anchor=tk.W
            )
            self.status_label.pack(anchor=tk.W)
            # Period/Time info for live games
            period = self.game_data.get("period", "")
            clock = self.game_data.get("clock", "")
            in_intermission = self.game_data.get("in_intermission", False)
            period_text = self._format_period_display(period, clock, in_intermission)
            self.period_label = tk.Label(
                self.status_frame, text=period_text, fg=GLASS["text"], bg=self.default_bg,
                font=(FONT_FAMILY, 8), anchor=tk.W
            )
            self.period_label.pack(anchor=tk.W)
        elif state in ("FINAL", "OFF"):
            self.status_label = tk.Label(
                self.status_frame, text=format_final_status(self.game_data),
                fg=GLASS["text_secondary"], bg=self.default_bg,
                font=(FONT_FAMILY, 10), width=STATUS_WIDTH, anchor=tk.W
            )
            self.status_label.pack(anchor=tk.W)
        else:
            # Scheduled game - show start time on two lines
            start_time = self._format_start_time(self.game_data["start_time"])
            ampm = self._format_start_time_ampm(self.game_data["start_time"])
            self.status_label = tk.Label(
                self.status_frame, text=start_time, fg=GLASS["text"], bg=self.default_bg,
                font=(FONT_FAMILY, 10, "bold"), width=STATUS_WIDTH, anchor=tk.W
            )
            self.status_label.pack(anchor=tk.W)
            self.period_label = tk.Label(
                self.status_frame, text=ampm, fg=GLASS["text_secondary"], bg=self.default_bg,
                font=(FONT_FAMILY, 8), anchor=tk.W
            )
            self.period_label.pack(anchor=tk.W)

        # Teams and scores
        self.teams_frame = tk.Frame(self.main_frame, bg=self.default_bg)
        self.teams_frame.pack(side=tk.LEFT, fill=tk.X, expand=True)

        # Away team row (fixed height for consistency)
        self.away_frame = tk.Frame(self.teams_frame, bg=self.default_bg, height=22)
        self.away_frame.pack(fill=tk.X, pady=1)
        self.away_frame.pack_propagate(False)

        self.away_color_bar = tk.Frame(self.away_frame, bg=self._get_team_color(away["abbrev"]), width=3)
        self.away_color_bar.pack(side=tk.LEFT, fill=tk.Y, padx=(0, 6))

        # Away team logo
        self.away_logo_label = tk.Label(self.away_frame, bg=self.default_bg)
        self.away_logo_label.pack(side=tk.LEFT, padx=(0, 6))
        self._load_logo_async(away.get("logo"), self.away_logo_label, "away")

        self.away_name_label = tk.Label(
            self.away_frame, text=away['abbrev'], fg=GLASS["text"], bg=self.default_bg,
            font=(FONT_FAMILY, 13, "bold"), width=3, anchor=tk.W
        )
        self.away_name_label.pack(side=tk.LEFT)

        self.away_score_label = tk.Label(
            self.away_frame, text=str(away["score"]), fg=GLASS["text"], bg=self.default_bg,
            font=(FONT_FAMILY, 13), width=2, anchor=tk.W
        )
        self.away_score_label.pack(side=tk.RIGHT, padx=(6, 0))

        # Away shootout indicator (shows during shootout - only pack if has content)
        away_shootout_text = ""
        if self.game_data.get("period") == 5:
            shootout = self.game_data.get("shootout", {})
            away_shootout_text = self._format_shootout_dots(shootout.get("away_attempts", []))
        self.away_shootout_label = tk.Label(
            self.away_frame, text=away_shootout_text, fg=GLASS["text_secondary"], bg=self.default_bg,
            font=(FONT_FAMILY, 9), anchor=tk.E
        )
        if away_shootout_text:
            self.away_shootout_label.pack(side=tk.RIGHT, padx=(0, 2))

        # Home team row (fixed height for consistency)
        self.home_frame = tk.Frame(self.teams_frame, bg=self.default_bg, height=22)
        self.home_frame.pack(fill=tk.X, pady=1)
        self.home_frame.pack_propagate(False)

        self.home_color_bar = tk.Frame(self.home_frame, bg=self._get_team_color(home["abbrev"]), width=3)
        self.home_color_bar.pack(side=tk.LEFT, fill=tk.Y, padx=(0, 6))

        # Home team logo
        self.home_logo_label = tk.Label(self.home_frame, bg=self.default_bg)
        self.home_logo_label.pack(side=tk.LEFT, padx=(0, 6))
        self._load_logo_async(home.get("logo"), self.home_logo_label, "home")

        self.home_name_label = tk.Label(
            self.home_frame, text=home['abbrev'], fg=GLASS["text"], bg=self.default_bg,
            font=(FONT_FAMILY, 13, "bold"), width=3, anchor=tk.W
        )
        self.home_name_label.pack(side=tk.LEFT)

        self.home_score_label = tk.Label(
            self.home_frame, text=str(home["score"]), fg=GLASS["text"], bg=self.default_bg,
            font=(FONT_FAMILY, 13), width=2, anchor=tk.W
        )
        self.home_score_label.pack(side=tk.RIGHT, padx=(6, 0))

        # Home shootout indicator (shows during shootout - only pack if has content)
        home_shootout_text = ""
        if self.game_data.get("period") == 5:
            shootout = self.game_data.get("shootout", {})
            home_shootout_text = self._format_shootout_dots(shootout.get("home_attempts", []))
        self.home_shootout_label = tk.Label(
            self.home_frame, text=home_shootout_text, fg=GLASS["text_secondary"], bg=self.default_bg,
            font=(FONT_FAMILY, 9), anchor=tk.E
        )
        if home_shootout_text:
            self.home_shootout_label.pack(side=tk.RIGHT, padx=(0, 2))

        # Event indicator area (right side)
        self.event_frame = tk.Frame(self.main_frame, bg=self.default_bg, width=25)
        self.event_frame.pack(side=tk.RIGHT)
        self.event_frame.pack_propagate(False)

        self.event_indicator = tk.Label(
            self.event_frame, text="", bg=self.default_bg, font=(FONT_FAMILY, 14)
        )
        self.event_indicator.pack()

    def _format_period_display(self, period, clock, in_intermission) -> str:
        """Format period display with OT/SO support."""
        if not period:
            return ""

        # Convert period number to display text
        if period == 4:
            period_name = "OT"
        elif period == 5:
            period_name = "SO"
        elif period > 5:
            # Multiple OT periods in playoffs (2OT, 3OT, etc.)
            period_name = f"{period - 3}OT"
        else:
            period_name = f"P{period}"

        if in_intermission:
            return f"{period_name} INT"
        elif clock:
            return f"{period_name} {clock}"
        else:
            return period_name

    def _format_shootout_dots(self, attempts: list) -> str:
        """Format shootout attempts as dots: ● for goal, ○ for miss/save."""
        if not attempts:
            return ""
        dots = []
        for attempt in attempts:
            if attempt.get("result") == "goal":
                dots.append("●")  # Solid dot for goal
            else:
                dots.append("○")  # Empty dot for miss/save
        return "".join(dots)

    def _format_start_time(self, utc_time: str) -> str:
        """Convert UTC time string to local time (just the time)."""
        if not utc_time:
            return "TBD"
        try:
            dt = datetime.fromisoformat(utc_time.replace("Z", "+00:00"))
            local_dt = dt.astimezone()
            return local_dt.strftime("%-I:%M") if sys.platform != "win32" else local_dt.strftime("%I:%M").lstrip("0")
        except Exception:
            return "TBD"

    def _format_start_time_ampm(self, utc_time: str) -> str:
        """Get AM/PM for start time."""
        if not utc_time:
            return ""
        try:
            dt = datetime.fromisoformat(utc_time.replace("Z", "+00:00"))
            local_dt = dt.astimezone()
            return local_dt.strftime("%p")
        except Exception:
            return ""

    def update_game(self, game_data: dict):
        """Update the card with new game data."""
        old_away_score = self.game_data["away_team"]["score"]
        old_home_score = self.game_data["home_team"]["score"]
        old_away_pp = self.game_data["away_team"].get("on_powerplay", False)
        old_home_pp = self.game_data["home_team"].get("on_powerplay", False)

        self.game_data = game_data
        away = game_data["away_team"]
        home = game_data["home_team"]
        state = game_data.get("game_state", "")

        # Update scores
        self.away_score_label.config(text=str(away["score"]))
        self.home_score_label.config(text=str(home["score"]))

        # Update status and period/clock for live games
        if state in ("LIVE", "CRIT"):
            # Update status label to show LIVE
            self.status_label.config(text="LIVE", fg=GLASS["red"], font=(FONT_FAMILY, 10, "bold"))

            # Update period/clock
            period = game_data.get("period", "")
            clock = game_data.get("clock", "")
            in_intermission = game_data.get("in_intermission", False)
            period_text = self._format_period_display(period, clock, in_intermission)

            if hasattr(self, 'period_label'):
                self.period_label.config(text=period_text)

            # Update shootout indicators if in shootout (period 5)
            if period == 5:
                shootout = game_data.get("shootout", {})
                away_dots = self._format_shootout_dots(shootout.get("away_attempts", []))
                home_dots = self._format_shootout_dots(shootout.get("home_attempts", []))
                self.away_shootout_label.config(text=away_dots)
                self.home_shootout_label.config(text=home_dots)
                # Pack labels if they have content
                if away_dots and not self.away_shootout_label.winfo_ismapped():
                    self.away_shootout_label.pack(side=tk.RIGHT, padx=(0, 2))
                if home_dots and not self.home_shootout_label.winfo_ismapped():
                    self.home_shootout_label.pack(side=tk.RIGHT, padx=(0, 2))
            else:
                # Hide shootout labels when not in shootout
                self.away_shootout_label.pack_forget()
                self.home_shootout_label.pack_forget()
        elif state in ("FINAL", "OFF"):
            self.status_label.config(text=format_final_status(self.game_data),
                                     fg=GLASS["text_secondary"], font=(FONT_FAMILY, 10))
            if hasattr(self, 'period_label'):
                self.period_label.config(text="")
            # Hide shootout indicators for finished games
            self.away_shootout_label.pack_forget()
            self.home_shootout_label.pack_forget()

        # Check for goal events (red flash for 30 seconds + goal horn)
        if away["score"] > old_away_score:
            if self.settings.get("goal_flash", True):
                self._start_flash("away", GLASS["red"], 30000)
            if self.settings.get("goal_horn", True):
                play_goal_horn()
        if home["score"] > old_home_score:
            if self.settings.get("goal_flash", True):
                self._start_flash("home", GLASS["red"], 30000)
            if self.settings.get("goal_horn", True):
                play_goal_horn()

        # Check for power play changes
        away_on_pp = away.get("on_powerplay", False)
        home_on_pp = home.get("on_powerplay", False)

        if away_on_pp and not old_away_pp:
            if self.settings.get("powerplay_flash", True):
                self._start_powerplay_flash("away")
        elif not away_on_pp and old_away_pp:
            self._stop_flash("away")

        if home_on_pp and not old_home_pp:
            if self.settings.get("powerplay_flash", True):
                self._start_powerplay_flash("home")
        elif not home_on_pp and old_home_pp:
            self._stop_flash("home")

    def _start_flash(self, team: str, color: str, duration_ms: int):
        """Start flashing a team's row. Flashes 2x per second."""
        current_time = time_module.time() * 1000
        end_time = current_time + duration_ms

        if team == "away":
            if self.away_flash_id:
                self.after_cancel(self.away_flash_id)
            self.away_flash_end_time = end_time
            self._flash_row("away", color, True)
        else:
            if self.home_flash_id:
                self.after_cancel(self.home_flash_id)
            self.home_flash_end_time = end_time
            self._flash_row("home", color, True)

    def _start_powerplay_flash(self, team: str):
        """Start power play flash (continuous until PP ends)."""
        self._start_flash(team, GLASS["yellow"], 600000)

    def _flash_row(self, team: str, color: str, is_on: bool):
        """Flash a single team's row on/off."""
        current_time = time_module.time() * 1000
        end_time = self.away_flash_end_time if team == "away" else self.home_flash_end_time

        if current_time >= end_time:
            self._reset_row_color(team)
            return

        if team == "away":
            frame = self.away_frame
            name_label = self.away_name_label
            score_label = self.away_score_label
            logo_label = self.away_logo_label
        else:
            frame = self.home_frame
            name_label = self.home_name_label
            score_label = self.home_score_label
            logo_label = self.home_logo_label

        if is_on:
            bg_color = color
            fg_color = "#000000"
        else:
            bg_color = self.default_bg
            fg_color = GLASS["text"]

        frame.configure(bg=bg_color)
        name_label.configure(bg=bg_color, fg=fg_color)
        score_label.configure(bg=bg_color, fg=fg_color)
        logo_label.configure(bg=bg_color)

        flash_id = self.after(250, lambda: self._flash_row(team, color, not is_on))

        if team == "away":
            self.away_flash_id = flash_id
        else:
            self.home_flash_id = flash_id

    def _stop_flash(self, team: str):
        """Stop flashing and reset the row."""
        if team == "away":
            self.away_flash_end_time = 0
            if self.away_flash_id:
                self.after_cancel(self.away_flash_id)
                self.away_flash_id = None
        else:
            self.home_flash_end_time = 0
            if self.home_flash_id:
                self.after_cancel(self.home_flash_id)
                self.home_flash_id = None
        self._reset_row_color(team)

    def _reset_row_color(self, team: str):
        """Reset a team row to default colors."""
        if team == "away":
            self.away_frame.configure(bg=self.default_bg)
            self.away_name_label.configure(bg=self.default_bg, fg=GLASS["text"])
            self.away_score_label.configure(bg=self.default_bg, fg=GLASS["text"])
            self.away_logo_label.configure(bg=self.default_bg)
            self.away_flash_id = None
        else:
            self.home_frame.configure(bg=self.default_bg)
            self.home_name_label.configure(bg=self.default_bg, fg=GLASS["text"])
            self.home_score_label.configure(bg=self.default_bg, fg=GLASS["text"])
            self.home_logo_label.configure(bg=self.default_bg)
            self.home_flash_id = None


class GameDetailPanel(tk.Toplevel):
    """Popup window showing detailed game information with glass styling."""

    TEAM_COLORS = GameCard.TEAM_COLORS

    def __init__(self, parent, game_data: dict, api: NHLApi):
        super().__init__(parent)
        self.game_data = game_data
        self.api = api
        self.parent = parent
        self.refresh_job = None

        self.title(f"{game_data['away_team']['abbrev']} @ {game_data['home_team']['abbrev']}")
        self.configure(bg=GLASS["bg"])
        self.resizable(True, True)

        # Position to the left of the parent window, vertically aligned
        parent.update_idletasks()
        parent_x = parent.winfo_x()
        parent_y = parent.winfo_y()
        popup_width = detail_px(480)
        popup_height = 700
        # Place to the left of parent with a small gap
        x = parent_x - popup_width - 10
        # If it would go off screen, place to the right instead
        if x < 0:
            x = parent_x + parent.winfo_width() + 10
        y = parent_y
        self.geometry(f"{popup_width}x{popup_height}+{x}+{y}")

        # Make it float above
        self.transient(parent)
        self.attributes("-topmost", True)

        self._create_widgets()
        self._load_data()

        # Start auto-refresh for live games
        if game_data.get("game_state") in ("LIVE", "CRIT"):
            self._start_auto_refresh()

        # Clean up on close
        self.protocol("WM_DELETE_WINDOW", self._on_close)

    def _on_close(self):
        """Handle window close."""
        if self.refresh_job:
            self.after_cancel(self.refresh_job)
        self.destroy()

    def _start_auto_refresh(self):
        """Start auto-refresh loop for live games."""
        def refresh():
            if not self.winfo_exists():
                return
            self._refresh_live_data()
            self.refresh_job = self.after(15000, refresh)  # 15 seconds
        self.refresh_job = self.after(15000, refresh)

    def _refresh_live_data(self):
        """Refresh live game data."""
        def fetch():
            game_id = self.game_data["game_id"]
            boxscore = self.api.get_game_boxscore(game_id)
            if boxscore and self.winfo_exists():
                clock_data = boxscore.get("clock", {})
                period_data = boxscore.get("periodDescriptor", {})

                # Get scores from boxscore
                away_score = boxscore.get("awayTeam", {}).get("score", 0)
                home_score = boxscore.get("homeTeam", {}).get("score", 0)

                # Get SOG from boxscore
                away_sog = boxscore.get("awayTeam", {}).get("sog", 0)
                home_sog = boxscore.get("homeTeam", {}).get("sog", 0)

                clock = clock_data.get("timeRemaining", "")
                in_intermission = clock_data.get("inIntermission", False)
                period = period_data.get("number", "")
                period_type = period_data.get("periodType", "")
                game_state = boxscore.get("gameState", self.game_data.get("game_state"))

                self.after(0, lambda: self._update_live_display(
                    away_score, home_score, period, clock, in_intermission, game_state, away_sog, home_sog,
                    period_type
                ))

        threading.Thread(target=fetch, daemon=True).start()

    def _update_live_display(self, away_score, home_score, period, clock, in_intermission, game_state, away_sog=0, home_sog=0, period_type=""):
        """Update the display with fresh live data."""
        if not self.winfo_exists():
            return

        # Update score
        if hasattr(self, 'score_label'):
            self.score_label.config(text=f"{away_score} - {home_score}")

        # Update SOG
        if hasattr(self, 'away_sog_label'):
            self.away_sog_label.config(text=f"SOG: {away_sog}")
        if hasattr(self, 'home_sog_label'):
            self.home_sog_label.config(text=f"SOG: {home_sog}")

        # Update status
        if hasattr(self, 'status_label'):
            if game_state in ("FINAL", "OFF"):
                self.status_label.config(
                    text=format_final_status({"period_type": period_type, "period": period}),
                    fg=GLASS["text_tertiary"])
                # Stop refreshing for finished games
                if self.refresh_job:
                    self.after_cancel(self.refresh_job)
                    self.refresh_job = None
            else:
                status_text = self._format_period_display(period, clock, in_intermission)
                self.status_label.config(text=status_text, fg=GLASS["red"])

    def _get_team_color(self, abbrev: str) -> str:
        return self.TEAM_COLORS.get(abbrev, "#666666")

    def _format_period_display(self, period, clock, in_intermission) -> str:
        """Format period display with OT/SO support."""
        if not period:
            return "LIVE"

        # Convert period number to display text
        if period == 4:
            period_name = "OT"
        elif period == 5:
            period_name = "SO"
        elif period > 5:
            # Multiple OT periods in playoffs (2OT, 3OT, etc.)
            period_name = f"{period - 3}OT"
        else:
            period_name = f"P{period}"

        if in_intermission:
            return f"{period_name} INT"
        elif clock:
            return f"{period_name} {clock}"
        else:
            return period_name

    def _load_logo_async(self, logo_url: str, label: tk.Label, attr_name: str):
        """Load team logo asynchronously for detail panel."""
        if not PIL_AVAILABLE or not logo_url:
            return

        def load():
            photo = load_team_logo(logo_url, size=detail_px(DETAIL_LOGO_SIZE))
            if photo and self.winfo_exists():
                # Store reference to prevent garbage collection
                setattr(self, attr_name, photo)
                self.after(0, lambda: self._set_logo(label, photo))

        threading.Thread(target=load, daemon=True).start()

    def _set_logo(self, label: tk.Label, photo):
        """Set logo image on label."""
        try:
            if label.winfo_exists():
                label.configure(image=photo)
        except tk.TclError:
            pass

    def _create_widgets(self):
        away = self.game_data["away_team"]
        home = self.game_data["home_team"]
        state = self.game_data["game_state"]

        # Main container with padding
        main = tk.Frame(self, bg=GLASS["bg"], padx=20, pady=15)
        main.pack(fill=tk.BOTH, expand=True)

        # Header with matchup
        header = tk.Frame(main, bg=GLASS["bg"])
        header.pack(fill=tk.X, pady=(0, 15))

        # Away team
        away_frame = tk.Frame(header, bg=GLASS["bg"])
        away_frame.pack(side=tk.LEFT, expand=True)

        tk.Frame(away_frame, bg=self._get_team_color(away["abbrev"]), width=4, height=40).pack(side=tk.LEFT, padx=(0, 8))

        # Away team logo
        self.away_logo_label = tk.Label(away_frame, bg=GLASS["bg"])
        self.away_logo_label.pack(side=tk.LEFT, padx=(0, 8))
        self._load_logo_async(away.get("logo"), self.away_logo_label, "_away_logo_photo")

        away_info = tk.Frame(away_frame, bg=GLASS["bg"])
        away_info.pack(side=tk.LEFT)
        tk.Label(away_info, text=away["abbrev"], fg=GLASS["text"], bg=GLASS["bg"],
                 font=detail_font(20, "bold")).pack(anchor=tk.W)
        self.away_sog_label = tk.Label(away_info, text="", fg=GLASS["text_secondary"],
                                        bg=GLASS["bg"], font=detail_font(10))
        self.away_sog_label.pack(anchor=tk.W)
        self.away_record_label = tk.Label(away_info, text="--", fg=GLASS["text_secondary"],
                                           bg=GLASS["bg"], font=detail_font(11))
        self.away_record_label.pack(anchor=tk.W)

        # Score
        score_frame = tk.Frame(header, bg=GLASS["bg"])
        score_frame.pack(side=tk.LEFT, expand=True)

        if state in ("LIVE", "CRIT", "FINAL", "OFF"):
            score_text = f"{away['score']} - {home['score']}"
        else:
            score_text = "vs"

        self.score_label = tk.Label(score_frame, text=score_text, fg=GLASS["text"], bg=GLASS["bg"],
                 font=detail_font(28, "bold"))
        self.score_label.pack()

        if state in ("LIVE", "CRIT"):
            period = self.game_data.get("period", "")
            clock = self.game_data.get("clock", "")
            in_intermission = self.game_data.get("in_intermission", False)
            status_text = self._format_period_display(period, clock, in_intermission)
            self.status_label = tk.Label(score_frame, text=status_text, fg=GLASS["red"], bg=GLASS["bg"],
                     font=detail_font(12, "bold"))
            self.status_label.pack()
        elif state in ("FINAL", "OFF"):
            self.status_label = tk.Label(score_frame, text=format_final_status(self.game_data),
                     fg=GLASS["text_tertiary"], bg=GLASS["bg"],
                     font=detail_font(12))
            self.status_label.pack()
        else:
            start_time = self._format_start_time(self.game_data["start_time"])
            self.status_label = tk.Label(score_frame, text=start_time, fg=GLASS["text_secondary"], bg=GLASS["bg"],
                     font=detail_font(12))
            self.status_label.pack()

        # Home team
        home_frame = tk.Frame(header, bg=GLASS["bg"])
        home_frame.pack(side=tk.RIGHT, expand=True)

        home_info = tk.Frame(home_frame, bg=GLASS["bg"])
        home_info.pack(side=tk.RIGHT)
        tk.Label(home_info, text=home["abbrev"], fg=GLASS["text"], bg=GLASS["bg"],
                 font=detail_font(20, "bold")).pack(anchor=tk.E)
        self.home_sog_label = tk.Label(home_info, text="", fg=GLASS["text_secondary"],
                                        bg=GLASS["bg"], font=detail_font(10))
        self.home_sog_label.pack(anchor=tk.E)
        self.home_record_label = tk.Label(home_info, text="--", fg=GLASS["text_secondary"],
                                           bg=GLASS["bg"], font=detail_font(11))
        self.home_record_label.pack(anchor=tk.E)

        # Home team logo
        self.home_logo_label = tk.Label(home_frame, bg=GLASS["bg"])
        self.home_logo_label.pack(side=tk.RIGHT, padx=(8, 0))
        self._load_logo_async(home.get("logo"), self.home_logo_label, "_home_logo_photo")

        tk.Frame(home_frame, bg=self._get_team_color(home["abbrev"]), width=4, height=40).pack(side=tk.RIGHT, padx=(8, 0))

        # Separator
        tk.Frame(main, bg=GLASS["separator"], height=1).pack(fill=tk.X, pady=10)

        # Scrollable content area
        style = ttk.Style()
        style.configure("Detail.Vertical.TScrollbar",
                        background=GLASS["separator"],
                        troughcolor=GLASS["bg"],
                        bordercolor=GLASS["bg"],
                        lightcolor=GLASS["bg"],
                        darkcolor=GLASS["bg"],
                        arrowcolor=GLASS["bg"],
                        relief="flat",
                        borderwidth=0,
                        width=6)
        style.map("Detail.Vertical.TScrollbar",
                  background=[('active', GLASS["text_tertiary"]), ('!active', GLASS["separator"])],
                  bordercolor=[('active', GLASS["bg"]), ('!active', GLASS["bg"])],
                  lightcolor=[('active', GLASS["bg"]), ('!active', GLASS["bg"])],
                  darkcolor=[('active', GLASS["bg"]), ('!active', GLASS["bg"])])

        canvas = tk.Canvas(main, bg=GLASS["bg"], highlightthickness=0)
        scrollbar = ttk.Scrollbar(main, orient=tk.VERTICAL, command=canvas.yview,
                                   style="Detail.Vertical.TScrollbar")
        self.content_frame = tk.Frame(canvas, bg=GLASS["bg"])

        self.content_frame.bind("<Configure>", lambda e: canvas.configure(scrollregion=canvas.bbox("all")))
        self._canvas_window = canvas.create_window((0, 0), window=self.content_frame, anchor=tk.NW)
        canvas.bind("<Configure>", lambda e: canvas.itemconfig(self._canvas_window, width=e.width))
        canvas.configure(yscrollcommand=scrollbar.set)

        canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        scrollbar.pack(side=tk.RIGHT, fill=tk.Y)

        # Mouse wheel scrolling (macOS delta is larger than Windows)
        def _on_mousewheel(event):
            if sys.platform == "darwin":
                canvas.yview_scroll(int(-1 * event.delta), "units")
            else:
                canvas.yview_scroll(int(-1 * (event.delta / 120)), "units")
        self.bind("<MouseWheel>", _on_mousewheel)
        self.protocol("WM_DELETE_WINDOW", self._on_close)

        self.loading_label = tk.Label(self.content_frame, text="Loading...",
                                       fg=GLASS["text_tertiary"], bg=GLASS["bg"], font=detail_font(11))
        self.loading_label.pack(pady=20)

    def _format_start_time(self, utc_time: str) -> str:
        if not utc_time:
            return "TBD"
        try:
            dt = datetime.fromisoformat(utc_time.replace("Z", "+00:00"))
            local_dt = dt.astimezone()
            return local_dt.strftime("%-I:%M %p") if sys.platform != "win32" else local_dt.strftime("%I:%M %p").lstrip("0")
        except Exception:
            return "TBD"

    def _load_data(self):
        def fetch():
            away_abbrev = self.game_data["away_team"]["abbrev"]
            home_abbrev = self.game_data["home_team"]["abbrev"]
            game_id = self.game_data["game_id"]

            standings = self.api.get_standings()
            away_record = get_team_record_from_standings(standings, away_abbrev)
            home_record = get_team_record_from_standings(standings, home_abbrev)

            # Fetch boxscore for SOG and player stats
            away_sog = 0
            home_sog = 0
            boxscore = None
            state = self.game_data.get("game_state", "")
            if state in ("LIVE", "CRIT", "FINAL", "OFF"):
                boxscore = self.api.get_game_boxscore(game_id)
                if boxscore:
                    away_sog = boxscore.get("awayTeam", {}).get("sog", 0)
                    home_sog = boxscore.get("homeTeam", {}).get("sog", 0)

            self.after(0, lambda: self._update_details(away_record, home_record, away_sog, home_sog, boxscore))

        threading.Thread(target=fetch, daemon=True).start()

    def _update_details(self, away_record: dict, home_record: dict, away_sog: int = 0, home_sog: int = 0, boxscore: dict = None):
        away_rec = f"{away_record['wins']}-{away_record['losses']}-{away_record['ot_losses']}"
        home_rec = f"{home_record['wins']}-{home_record['losses']}-{home_record['ot_losses']}"

        if away_record.get("streak"):
            away_rec += f" ({away_record['streak']})"
        if home_record.get("streak"):
            home_rec += f" ({home_record['streak']})"

        # Update SOG labels (only show for live/finished games)
        state = self.game_data.get("game_state", "")
        if state in ("LIVE", "CRIT", "FINAL", "OFF"):
            self.away_sog_label.config(text=f"SOG: {away_sog}")
            self.home_sog_label.config(text=f"SOG: {home_sog}")

        self.away_record_label.config(text=away_rec)
        self.home_record_label.config(text=home_rec)

        self.loading_label.destroy()

        away = self.game_data["away_team"]
        home = self.game_data["home_team"]

        # Extract player stats from boxscore
        away_players = {}
        home_players = {}
        if boxscore:
            away_players = boxscore.get("playerByGameStats", {}).get("awayTeam", {})
            home_players = boxscore.get("playerByGameStats", {}).get("homeTeam", {})

        self._create_team_section(away["abbrev"], away_record, away_players)
        tk.Frame(self.content_frame, bg=GLASS["separator"], height=1).pack(fill=tk.X, pady=12)
        self._create_team_section(home["abbrev"], home_record, home_players)

    def _create_team_section(self, abbrev: str, record: dict, player_stats: dict = None):
        section = tk.Frame(self.content_frame, bg=GLASS["bg"])
        section.pack(fill=tk.X, pady=5)

        header = tk.Frame(section, bg=GLASS["bg"])
        header.pack(fill=tk.X)

        tk.Frame(header, bg=self._get_team_color(abbrev), width=3).pack(side=tk.LEFT, fill=tk.Y, padx=(0, 10))
        tk.Label(header, text=abbrev, fg=GLASS["text"], bg=GLASS["bg"],
                 font=detail_font(13, "bold")).pack(side=tk.LEFT)

        details = tk.Frame(section, bg=GLASS["bg"])
        details.pack(fill=tk.X, padx=15, pady=(5, 0))

        # Streak display (prominent)
        if record.get("streak"):
            streak = record["streak"]
            streak_color = GLASS["green"] if streak.startswith("W") else GLASS["red"] if streak.startswith("L") else GLASS["text_secondary"]
            tk.Label(details, text=f"Streak: {streak}", fg=streak_color, bg=GLASS["bg"],
                     font=detail_font(11, "bold")).pack(anchor=tk.W, pady=(0, 4))

        info_text = []
        if record.get("points"):
            info_text.append(f"{record['points']} pts")
        if record.get("last_10"):
            info_text.append(f"L10: {record['last_10']}")
        if record.get("division_rank"):
            info_text.append(f"Div: {record['division_rank']}")

        if info_text:
            tk.Label(details, text="  |  ".join(info_text), fg=GLASS["text_secondary"],
                     bg=GLASS["bg"], font=detail_font(10)).pack(anchor=tk.W)

        # Player stats from boxscore
        if player_stats:
            self._create_player_stats_table(details, player_stats)

    def _create_player_stats_table(self, parent: tk.Frame, player_stats: dict):
        """Create a compact player stats table showing skaters and goalies using grid layout."""
        container = tk.Frame(parent, bg=GLASS["bg"])
        container.pack(fill=tk.X, pady=(8, 0))

        # Combine forwards and defense into skaters
        skaters = player_stats.get("forwards", []) + player_stats.get("defense", [])
        goalies = player_stats.get("goalies", [])

        # --- Skaters table ---
        if skaters:
            skaters.sort(key=lambda p: (p.get("points", 0), p.get("goals", 0)), reverse=True)

            table = tk.Frame(container, bg=GLASS["bg"])
            table.pack(fill=tk.X, pady=(4, 0))

            # Column definitions: (header, min_width, weight, anchor)
            skater_cols = [
                ("Player", 0, 1, tk.W),
                ("G", 22, 0, tk.CENTER),
                ("A", 22, 0, tk.CENTER),
                ("P", 22, 0, tk.CENTER),
                ("+/-", 28, 0, tk.CENTER),
                ("SOG", 28, 0, tk.CENTER),
                ("TOI", 38, 0, tk.CENTER),
                ("HIT", 26, 0, tk.CENTER),
                ("PIM", 28, 0, tk.CENTER),
            ]

            # Configure columns
            for col_idx, (_, minw, weight, _) in enumerate(skater_cols):
                table.columnconfigure(col_idx, weight=weight, minsize=detail_px(minw))

            # Header row
            for col_idx, (text, _, _, anchor) in enumerate(skater_cols):
                tk.Label(table, text=text, fg=GLASS["text_tertiary"], bg=GLASS["bg"],
                         font=detail_font(8, "bold"), anchor=anchor).grid(
                    row=0, column=col_idx, sticky="ew", padx=(0, 2), pady=(0, 3))

            # Separator under header
            tk.Frame(table, bg=GLASS["separator"], height=1).grid(
                row=1, column=0, columnspan=len(skater_cols), sticky="ew", pady=(0, 2))

            # Player rows
            for row_idx, player in enumerate(skaters, start=2):
                name = player.get("name", {}).get("default", "?")
                sweater = player.get("sweaterNumber", "")
                goals = player.get("goals", 0)
                assists = player.get("assists", 0)
                points = player.get("points", 0)
                plus_minus = player.get("plusMinus", 0)
                pm_str = f"+{plus_minus}" if plus_minus > 0 else str(plus_minus)
                sog = player.get("sog", 0)
                toi = player.get("toi", "0:00")
                hits = player.get("hits", 0)
                pim = player.get("pim", 0)

                name_color = GLASS["text"] if points > 0 else GLASS["text_secondary"]
                name_weight = "bold" if points > 0 else "normal"

                cells = [
                    (f"#{sweater} {name}", tk.W, name_color, name_weight),
                    (str(goals), tk.CENTER, GLASS["green"] if goals > 0 else GLASS["text_tertiary"], "bold" if goals > 0 else "normal"),
                    (str(assists), tk.CENTER, GLASS["text"] if assists > 0 else GLASS["text_tertiary"], "normal"),
                    (str(points), tk.CENTER, GLASS["text"] if points > 0 else GLASS["text_tertiary"], "normal"),
                    (pm_str, tk.CENTER, GLASS["green"] if plus_minus > 0 else GLASS["red"] if plus_minus < 0 else GLASS["text_tertiary"], "normal"),
                    (str(sog), tk.CENTER, GLASS["text_tertiary"], "normal"),
                    (toi, tk.CENTER, GLASS["text_tertiary"], "normal"),
                    (str(hits), tk.CENTER, GLASS["text_tertiary"], "normal"),
                    (str(pim), tk.CENTER, GLASS["red"] if pim > 0 else GLASS["text_tertiary"], "normal"),
                ]

                for col_idx, (text, anchor, fg, weight) in enumerate(cells):
                    tk.Label(table, text=text, fg=fg, bg=GLASS["bg"],
                             font=detail_font(8, weight), anchor=anchor).grid(
                        row=row_idx, column=col_idx, sticky="ew", padx=(0, 2), pady=0)

        # --- Goalies table ---
        if goalies:
            tk.Frame(container, bg=GLASS["separator"], height=1).pack(fill=tk.X, pady=(6, 4))

            gtable = tk.Frame(container, bg=GLASS["bg"])
            gtable.pack(fill=tk.X)

            goalie_cols = [
                ("Goalie", 0, 1, tk.W),
                ("SV", 26, 0, tk.CENTER),
                ("SA", 26, 0, tk.CENTER),
                ("SV%", 36, 0, tk.CENTER),
                ("GA", 26, 0, tk.CENTER),
                ("TOI", 38, 0, tk.CENTER),
            ]

            for col_idx, (_, minw, weight, _) in enumerate(goalie_cols):
                gtable.columnconfigure(col_idx, weight=weight, minsize=detail_px(minw))

            # Header
            for col_idx, (text, _, _, anchor) in enumerate(goalie_cols):
                tk.Label(gtable, text=text, fg=GLASS["text_tertiary"], bg=GLASS["bg"],
                         font=detail_font(8, "bold"), anchor=anchor).grid(
                    row=0, column=col_idx, sticky="ew", padx=(0, 2), pady=(0, 3))

            tk.Frame(gtable, bg=GLASS["separator"], height=1).grid(
                row=1, column=0, columnspan=len(goalie_cols), sticky="ew", pady=(0, 2))

            for row_idx, goalie in enumerate(goalies, start=2):
                name = goalie.get("name", {}).get("default", "?")
                sweater = goalie.get("sweaterNumber", "")
                saves = goalie.get("saves", 0)
                shots_against = goalie.get("shotsAgainst", 0)
                sv_pct = goalie.get("savePctg", 0)
                sv_pct_str = f".{int(sv_pct * 1000)}" if sv_pct > 0 else "-"
                ga = goalie.get("goalsAgainst", 0)
                toi = goalie.get("toi", "0:00")
                decision = goalie.get("decision", "")
                dec_str = f" ({decision})" if decision else ""

                gcells = [
                    (f"#{sweater} {name}{dec_str}", tk.W, GLASS["text"], "bold"),
                    (str(saves), tk.CENTER, GLASS["text_secondary"], "normal"),
                    (str(shots_against), tk.CENTER, GLASS["text_secondary"], "normal"),
                    (sv_pct_str, tk.CENTER, GLASS["green"] if sv_pct >= 0.920 else GLASS["text_secondary"], "normal"),
                    (str(ga), tk.CENTER, GLASS["red"] if ga > 0 else GLASS["text_secondary"], "normal"),
                    (toi, tk.CENTER, GLASS["text_tertiary"], "normal"),
                ]

                for col_idx, (text, anchor, fg, weight) in enumerate(gcells):
                    tk.Label(gtable, text=text, fg=fg, bg=GLASS["bg"],
                             font=detail_font(8, weight), anchor=anchor).grid(
                        row=row_idx, column=col_idx, sticky="ew", padx=(0, 2), pady=0)


class StandingsPanel(tk.Toplevel):
    """Popup window showing current standings, split by conference."""

    CONFERENCES = ("Eastern", "Western")

    # (header, min_width, weight, anchor)
    COLUMNS = [
        ("#", 26, 0, tk.CENTER),
        ("Team", 0, 1, tk.W),
        ("GP", 30, 0, tk.CENTER),
        ("W", 26, 0, tk.CENTER),
        ("L", 26, 0, tk.CENTER),
        ("OT", 28, 0, tk.CENTER),
        ("PTS", 34, 0, tk.CENTER),
        ("P%", 40, 0, tk.CENTER),
        ("L10", 52, 0, tk.CENTER),
        ("STRK", 42, 0, tk.CENTER),
    ]

    def __init__(self, parent, api: NHLApi):
        super().__init__(parent)
        self.api = api
        self.parent = parent
        self.rows = []                 # raw team rows from the API
        self.conference = "Eastern"    # currently selected tab
        self._logo_photos = []         # keep PhotoImage refs alive
        self.tab_labels = {}

        self.title("NHL Standings")
        self.configure(bg=GLASS["bg"])
        self.resizable(True, True)

        # Position beside the sidebar, same convention as the game detail panel
        parent.update_idletasks()
        width, height = detail_px(520), 720
        x = parent.winfo_x() - width - 10
        if x < 0:
            x = parent.winfo_x() + parent.winfo_width() + 10
        self.geometry(f"{width}x{height}+{x}+{parent.winfo_y()}")

        self.transient(parent)
        self.attributes("-topmost", True)

        self._create_widgets()
        self._load_data()

        self.protocol("WM_DELETE_WINDOW", self.destroy)

    # ---------- layout ----------

    def _create_widgets(self):
        header = tk.Frame(self, bg=GLASS["bg"], pady=10)
        header.pack(fill=tk.X, padx=16)

        tk.Label(header, text="Standings", fg=GLASS["text"], bg=GLASS["bg"],
                 font=detail_font(20, "bold")).pack(side=tk.LEFT)

        self.refresh_btn = tk.Label(header, text="↻", fg=GLASS["text_tertiary"], bg=GLASS["bg"],
                                    font=detail_font(12))
        self.refresh_btn.pack(side=tk.RIGHT)
        self.refresh_btn.bind("<Button-1>", lambda e: self._load_data())
        self.refresh_btn.bind("<Enter>", lambda e: self.refresh_btn.config(fg=GLASS["accent"]))
        self.refresh_btn.bind("<Leave>", lambda e: self.refresh_btn.config(fg=GLASS["text_tertiary"]))

        # Conference toggle
        toggle = tk.Frame(self, bg=GLASS["bg"])
        toggle.pack(fill=tk.X, padx=16, pady=(0, 8))

        for conf in self.CONFERENCES:
            pill = tk.Label(toggle, text=conf, bg=GLASS["bg"], fg=GLASS["text_tertiary"],
                            font=detail_font(11, "bold"), padx=14, pady=5)
            pill.pack(side=tk.LEFT, padx=(0, 6))
            pill.bind("<Button-1>", lambda e, c=conf: self._select_conference(c))
            pill.bind("<Enter>", lambda e, c=conf: self._hover_tab(c, True))
            pill.bind("<Leave>", lambda e, c=conf: self._hover_tab(c, False))
            self.tab_labels[conf] = pill

        self._paint_tabs()

        tk.Frame(self, bg=GLASS["separator"], height=1).pack(fill=tk.X, padx=16)

        # Scrollable body
        body = tk.Frame(self, bg=GLASS["bg"])
        body.pack(fill=tk.BOTH, expand=True, padx=10, pady=8)

        self.canvas = tk.Canvas(body, bg=GLASS["bg"], highlightthickness=0, bd=0)
        scrollbar = ttk.Scrollbar(body, orient=tk.VERTICAL, command=self.canvas.yview,
                                  style="Subtle.Vertical.TScrollbar")
        self.canvas.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side=tk.RIGHT, fill=tk.Y, padx=(4, 0))
        self.canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

        self.table_frame = tk.Frame(self.canvas, bg=GLASS["bg"])
        self.table_window = self.canvas.create_window((0, 0), window=self.table_frame, anchor=tk.NW)
        self.table_frame.bind("<Configure>",
                              lambda e: self.canvas.configure(scrollregion=self.canvas.bbox("all")))
        self.canvas.bind("<Configure>",
                         lambda e: self.canvas.itemconfig(self.table_window, width=e.width))
        self.bind("<MouseWheel>", self._on_mousewheel)

        self.status_label = tk.Label(self.table_frame, text="Loading standings...",
                                     fg=GLASS["text_tertiary"], bg=GLASS["bg"],
                                     font=detail_font(11))
        self.status_label.pack(anchor=tk.W, padx=6, pady=10)

    def _on_mousewheel(self, event):
        if sys.platform == "darwin":
            self.canvas.yview_scroll(int(-1 * event.delta), "units")
        else:
            self.canvas.yview_scroll(int(-1 * (event.delta / 120)), "units")

    # ---------- conference toggle ----------

    def _paint_tabs(self):
        for conf, pill in self.tab_labels.items():
            selected = conf == self.conference
            pill.config(bg=GLASS["card"] if selected else GLASS["bg"],
                        fg=GLASS["text"] if selected else GLASS["text_tertiary"])

    def _hover_tab(self, conf: str, entering: bool):
        if conf == self.conference:
            return
        pill = self.tab_labels[conf]
        pill.config(fg=GLASS["text"] if entering else GLASS["text_tertiary"])

    def _select_conference(self, conf: str):
        if conf == self.conference:
            return
        self.conference = conf
        self._paint_tabs()
        self._render()
        self.canvas.yview_moveto(0)

    # ---------- data ----------

    def _load_data(self):
        def fetch():
            standings = self.api.get_standings()
            if not self.winfo_exists():
                return
            rows = standings.get("standings", []) if standings else []
            self.after(0, lambda: self._on_data(rows))

        threading.Thread(target=fetch, daemon=True).start()

    def _on_data(self, rows: list):
        self.rows = rows
        self._render()

    # ---------- rendering ----------

    def _render(self):
        for child in self.table_frame.winfo_children():
            child.destroy()
        self._logo_photos = []

        if not self.rows:
            tk.Label(self.table_frame, text="Standings unavailable. Check your connection.",
                     fg=GLASS["text_tertiary"], bg=GLASS["bg"], font=detail_font(11)).pack(
                anchor=tk.W, padx=6, pady=10)
            return

        teams = [t for t in self.rows if t.get("conferenceName") == self.conference]

        # Group the conference into its divisions, each ranked on its own
        divisions: Dict[str, List[dict]] = {}
        for team in teams:
            divisions.setdefault(team.get("divisionName", "Other"), []).append(team)

        for index, division in enumerate(sorted(divisions)):
            members = sorted(divisions[division], key=lambda t: t.get("divisionSequence", 99))
            self._render_division(division, members, first=(index == 0))

    def _render_division(self, division: str, teams: List[dict], first: bool):
        """Render one division: a heading followed by its ranked teams."""
        heading = tk.Frame(self.table_frame, bg=GLASS["bg"])
        heading.pack(fill=tk.X, pady=(0 if first else 18, 6))

        tk.Frame(heading, bg=GLASS["accent"], width=3).pack(side=tk.LEFT, fill=tk.Y, padx=(0, 8))
        tk.Label(heading, text=division, fg=GLASS["text"], bg=GLASS["bg"],
                 font=detail_font(13, "bold")).pack(side=tk.LEFT)

        table = tk.Frame(self.table_frame, bg=GLASS["bg"])
        table.pack(fill=tk.X)

        for col_idx, (_, minw, weight, _) in enumerate(self.COLUMNS):
            table.columnconfigure(col_idx, weight=weight, minsize=detail_px(minw))

        for col_idx, (text, _, _, anchor) in enumerate(self.COLUMNS):
            tk.Label(table, text=text, fg=GLASS["text_tertiary"], bg=GLASS["bg"],
                     font=detail_font(9, "bold"), anchor=anchor).grid(
                row=0, column=col_idx, sticky="ew", padx=(0, 3), pady=(0, 4))

        tk.Frame(table, bg=GLASS["separator"], height=1).grid(
            row=1, column=0, columnspan=len(self.COLUMNS), sticky="ew", pady=(0, 3))

        for row_idx, team in enumerate(teams, start=2):
            self._render_team_row(table, row_idx, team)

    def _render_team_row(self, table: tk.Frame, row_idx: int, team: dict):
        abbrev = team.get("teamAbbrev", {}).get("default", "")
        rank = team.get("divisionSequence", 0)
        points = team.get("points", 0)
        streak_code = team.get("streakCode", "")
        streak = f"{streak_code}{team.get('streakCount', '')}" if streak_code else "-"
        streak_color = {"W": GLASS["green"], "L": GLASS["red"]}.get(streak_code, GLASS["text_secondary"])
        pct = team.get("pointPctg")
        pct_text = f"{pct:.3f}".lstrip("0") if isinstance(pct, (int, float)) else "-"
        l10 = f"{team.get('l10Wins', 0)}-{team.get('l10Losses', 0)}-{team.get('l10OtLosses', 0)}"

        # Rank
        tk.Label(table, text=str(rank), fg=GLASS["text_tertiary"], bg=GLASS["bg"],
                 font=detail_font(9), anchor=tk.CENTER).grid(
            row=row_idx, column=0, sticky="ew", padx=(0, 3), pady=1)

        # Team: logo + abbreviation
        team_cell = tk.Frame(table, bg=GLASS["bg"])
        team_cell.grid(row=row_idx, column=1, sticky="ew", padx=(0, 3), pady=1)

        photo = load_team_logo(abbrev, size=detail_px(18))
        if photo is not None:
            self._logo_photos.append(photo)
            tk.Label(team_cell, image=photo, bg=GLASS["bg"]).pack(side=tk.LEFT, padx=(0, 6))

        tk.Label(team_cell, text=abbrev, fg=GLASS["text"], bg=GLASS["bg"],
                 font=detail_font(11, "bold"), anchor=tk.W).pack(side=tk.LEFT)

        cells = [
            (str(team.get("gamesPlayed", 0)), GLASS["text_tertiary"], "normal"),
            (str(team.get("wins", 0)), GLASS["text_secondary"], "normal"),
            (str(team.get("losses", 0)), GLASS["text_secondary"], "normal"),
            (str(team.get("otLosses", 0)), GLASS["text_secondary"], "normal"),
            (str(points), GLASS["text"], "bold"),
            (pct_text, GLASS["text_tertiary"], "normal"),
            (l10, GLASS["text_tertiary"], "normal"),
            (streak, streak_color, "normal"),
        ]
        for offset, (text, fg, weight) in enumerate(cells, start=2):
            tk.Label(table, text=text, fg=fg, bg=GLASS["bg"],
                     font=detail_font(9, weight), anchor=tk.CENTER).grid(
                row=row_idx, column=offset, sticky="ew", padx=(0, 3), pady=1)


class SettingsPanel(tk.Toplevel):
    """Settings popup with notification toggles."""

    def __init__(self, parent, settings: dict):
        super().__init__(parent)
        self.settings = settings
        self.title("Settings")
        self.configure(bg=GLASS["bg"])
        self.resizable(False, False)

        # Position near bottom-left of parent
        parent.update_idletasks()
        px = parent.winfo_x()
        py = parent.winfo_y() + parent.winfo_height() - 260
        self.geometry(f"260x220+{px}+{py}")

        self.transient(parent)
        self.attributes("-topmost", True)

        main = tk.Frame(self, bg=GLASS["bg"], padx=16, pady=12)
        main.pack(fill=tk.BOTH, expand=True)

        tk.Label(main, text="Notifications", fg=GLASS["text"], bg=GLASS["bg"],
                 font=(FONT_FAMILY, 14, "bold")).pack(anchor=tk.W, pady=(0, 12))

        self.toggles = {}
        toggle_defs = [
            ("goal_horn", "Goal Horn", "Play sound on goals"),
            ("goal_flash", "Goal Flash", "Flash card red on goals"),
            ("powerplay_flash", "Power Play Flash", "Flash card yellow on PP"),
        ]

        for key, label, desc in toggle_defs:
            row = tk.Frame(main, bg=GLASS["bg"])
            row.pack(fill=tk.X, pady=4)

            text_frame = tk.Frame(row, bg=GLASS["bg"])
            text_frame.pack(side=tk.LEFT, fill=tk.X, expand=True)
            tk.Label(text_frame, text=label, fg=GLASS["text"], bg=GLASS["bg"],
                     font=(FONT_FAMILY, 11)).pack(anchor=tk.W)
            tk.Label(text_frame, text=desc, fg=GLASS["text_tertiary"], bg=GLASS["bg"],
                     font=(FONT_FAMILY, 9)).pack(anchor=tk.W)

            is_on = self.settings.get(key, True)
            # Canvas-drawn toggle switch
            tw, th = 40, 22  # toggle width, height
            toggle = tk.Canvas(row, width=tw, height=th, bg=GLASS["bg"],
                               highlightthickness=0, bd=0)
            toggle.pack(side=tk.RIGHT, padx=(8, 0))
            self._draw_toggle(toggle, tw, th, is_on)
            toggle.bind("<Button-1>", lambda e, k=key, c=toggle, w=tw, h=th: self._toggle(k, c, w, h))
            self.toggles[key] = toggle

        self.protocol("WM_DELETE_WINDOW", self._on_close)

    def _draw_toggle(self, canvas: tk.Canvas, w: int, h: int, is_on: bool):
        """Draw a pill-shaped toggle switch on the canvas."""
        canvas.delete("all")
        r = h // 2  # radius for rounded ends
        track_color = GLASS["green"] if is_on else GLASS["text_tertiary"]
        # Draw pill-shaped track (rounded rectangle)
        canvas.create_oval(0, 0, h, h, fill=track_color, outline="")
        canvas.create_oval(w - h, 0, w, h, fill=track_color, outline="")
        canvas.create_rectangle(r, 0, w - r, h, fill=track_color, outline="")
        # Draw circular knob
        knob_pad = 2
        knob_d = h - knob_pad * 2
        if is_on:
            kx = w - h + knob_pad
        else:
            kx = knob_pad
        canvas.create_oval(kx, knob_pad, kx + knob_d, knob_pad + knob_d,
                           fill="#ffffff", outline="")

    def _toggle(self, key: str, canvas: tk.Canvas, w: int, h: int):
        current = self.settings.get(key, True)
        new_val = not current
        self.settings[key] = new_val
        self._draw_toggle(canvas, w, h, new_val)
        save_settings(self.settings)

    def _on_close(self):
        save_settings(self.settings)
        self.destroy()


class NHLTrackerApp:
    """Main application class with glass widget styling."""

    def __init__(self):
        self.root = tk.Tk()
        self.root.title("NHL")
        self.root.configure(bg=GLASS["bg"])
        self.root.resizable(True, True)

        # Position window at top-right of screen, full height, flush with right edge
        window_width = 250
        screen_width = self.root.winfo_screenwidth()
        screen_height = self.root.winfo_screenheight()
        x_position = screen_width - window_width  # Flush with right edge
        y_position = 25  # Below menu bar
        window_height = screen_height - y_position  # Full height minus menu bar
        self.root.geometry(f"{window_width}x{window_height}+{x_position}+{y_position}")

        # macOS specific: make window more widget-like
        if sys.platform == "darwin":
            try:
                self.root.attributes("-alpha", 0.97)
            except:
                pass

        self.api = NHLApi()
        self.settings = load_settings()
        self.game_cards: Dict[int, GameCard] = {}
        self.previous_games: Dict[int, dict] = {}
        self.running = True
        self.detail_panel = None
        self.settings_panel = None
        self.standings_panel = None
        self.selected_date = datetime.now().date()
        self.last_updated = None

        self._create_ui()
        self._start_update_thread()

    def _show_game_details(self, game_data: dict):
        if self.detail_panel and self.detail_panel.winfo_exists():
            self.detail_panel.destroy()
        self.detail_panel = GameDetailPanel(self.root, game_data, self.api)

    def _load_nhl_logo(self):
        """Load the NHL logo for the header."""
        def load():
            photo = load_team_logo("NHL", size=50)
            if photo and self.root.winfo_exists():
                self._nhl_logo_photo = photo
                self.root.after(0, lambda: self._set_nhl_logo(photo))

        threading.Thread(target=load, daemon=True).start()

    def _set_nhl_logo(self, photo):
        """Set the NHL logo in header."""
        try:
            if hasattr(self, 'title_label') and self.title_label.winfo_exists():
                self.title_label.configure(image=photo, text="")
        except tk.TclError:
            pass

    def _create_ui(self):
        # Header with title and last updated
        header_frame = tk.Frame(self.root, bg=GLASS["bg"], pady=10)
        header_frame.pack(fill=tk.X, padx=15)

        # Left column: NHL logo/title with the Standings link beneath it
        left_frame = tk.Frame(header_frame, bg=GLASS["bg"])
        left_frame.pack(side=tk.LEFT)

        # NHL logo/title (starts as text, replaced with logo when loaded)
        self.title_label = tk.Label(
            left_frame, text="NHL", fg=GLASS["text"], bg=GLASS["bg"],
            font=(FONT_FAMILY, 22, "bold")
        )
        self.title_label.pack(anchor=tk.W)

        self.standings_btn = tk.Label(
            left_frame, text="Standings", fg=GLASS["text_secondary"], bg=GLASS["bg"],
            font=(FONT_FAMILY, 11)
        )
        self.standings_btn.pack(anchor=tk.W, pady=(4, 0))
        self.standings_btn.bind("<Button-1>", lambda e: self._show_standings())
        self.standings_btn.bind("<Enter>", lambda e: self.standings_btn.config(fg=GLASS["accent"]))
        self.standings_btn.bind("<Leave>", lambda e: self.standings_btn.config(fg=GLASS["text_secondary"]))

        # Load NHL logo asynchronously
        self._load_nhl_logo()

        # Right side: game count and last updated
        right_frame = tk.Frame(header_frame, bg=GLASS["bg"])
        right_frame.pack(side=tk.RIGHT)

        self.status_label = tk.Label(
            right_frame, text="", fg=GLASS["text_tertiary"], bg=GLASS["bg"],
            font=(FONT_FAMILY, 10)
        )
        self.status_label.pack(anchor=tk.E)

        # Updated label with refresh button
        updated_row = tk.Frame(right_frame, bg=GLASS["bg"])
        updated_row.pack(anchor=tk.E)

        self.updated_label = tk.Label(
            updated_row, text="", fg=GLASS["text_tertiary"], bg=GLASS["bg"],
            font=(FONT_FAMILY, 9)
        )
        self.updated_label.pack(side=tk.LEFT)

        self.refresh_btn = tk.Label(
            updated_row, text=" ↻", fg=GLASS["text_tertiary"], bg=GLASS["bg"],
            font=(FONT_FAMILY, 10)
        )
        self.refresh_btn.pack(side=tk.LEFT)
        self.refresh_btn.bind("<Button-1>", lambda e: self._manual_refresh())
        self.refresh_btn.bind("<Enter>", lambda e: self.refresh_btn.config(fg=GLASS["accent"]))
        self.refresh_btn.bind("<Leave>", lambda e: self.refresh_btn.config(fg=GLASS["text_tertiary"]))

        # Date navigation bar
        date_frame = tk.Frame(self.root, bg=GLASS["bg"], pady=8)
        date_frame.pack(fill=tk.X, padx=15)

        # Previous day button
        self.prev_btn = tk.Label(
            date_frame, text="<", fg=GLASS["text_secondary"], bg=GLASS["bg"],
            font=(FONT_FAMILY, 16), padx=8
        )
        self.prev_btn.pack(side=tk.LEFT)
        self.prev_btn.bind("<Button-1>", lambda e: self._change_date(-1))
        self.prev_btn.bind("<Enter>", lambda e: self.prev_btn.config(fg=GLASS["text"]))
        self.prev_btn.bind("<Leave>", lambda e: self.prev_btn.config(fg=GLASS["text_secondary"]))

        # Date label (clickable to return to today)
        self.date_label = tk.Label(
            date_frame, text=self._format_date_label(self.selected_date),
            fg=GLASS["text"], bg=GLASS["bg"],
            font=(FONT_FAMILY, 13)
        )
        self.date_label.pack(side=tk.LEFT, expand=True)
        self.date_label.bind("<Button-1>", lambda e: self._go_to_today())

        # Next day button
        self.next_btn = tk.Label(
            date_frame, text=">", fg=GLASS["text_secondary"], bg=GLASS["bg"],
            font=(FONT_FAMILY, 16), padx=8
        )
        self.next_btn.pack(side=tk.RIGHT)
        self.next_btn.bind("<Button-1>", lambda e: self._change_date(1))
        self.next_btn.bind("<Enter>", lambda e: self.next_btn.config(fg=GLASS["text"]))
        self.next_btn.bind("<Leave>", lambda e: self.next_btn.config(fg=GLASS["text_secondary"]))

        # Separator
        tk.Frame(self.root, bg=GLASS["separator"], height=1).pack(fill=tk.X, padx=15)

        # Scrollable game list with subtle scrollbar
        container = tk.Frame(self.root, bg=GLASS["bg"])
        container.pack(fill=tk.BOTH, expand=True, padx=8, pady=8)

        # Create custom styled scrollbar - no borders, minimal appearance
        style = ttk.Style()
        style.theme_use('clam')
        style.configure("Subtle.Vertical.TScrollbar",
                        background=GLASS["separator"],
                        troughcolor=GLASS["bg"],
                        bordercolor=GLASS["bg"],
                        lightcolor=GLASS["bg"],
                        darkcolor=GLASS["bg"],
                        arrowcolor=GLASS["bg"],
                        relief="flat",
                        borderwidth=0,
                        width=6)
        style.map("Subtle.Vertical.TScrollbar",
                  background=[('active', GLASS["text_tertiary"]), ('!active', GLASS["separator"])],
                  bordercolor=[('active', GLASS["bg"]), ('!active', GLASS["bg"])],
                  lightcolor=[('active', GLASS["bg"]), ('!active', GLASS["bg"])],
                  darkcolor=[('active', GLASS["bg"]), ('!active', GLASS["bg"])])

        self.canvas = tk.Canvas(container, bg=GLASS["bg"], highlightthickness=0, bd=0)
        self.scrollbar = ttk.Scrollbar(container, orient=tk.VERTICAL, command=self.canvas.yview,
                                        style="Subtle.Vertical.TScrollbar")
        self.canvas.configure(yscrollcommand=self.scrollbar.set)

        self.games_frame = tk.Frame(self.canvas, bg=GLASS["bg"])

        self.scrollbar.pack(side=tk.RIGHT, fill=tk.Y, padx=(4, 0))
        self.canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        self.canvas_window = self.canvas.create_window((0, 0), window=self.games_frame, anchor=tk.NW)

        self.games_frame.bind("<Configure>", self._on_frame_configure)
        self.canvas.bind("<Configure>", self._on_canvas_configure)
        # Bind on the toplevel, not bind_all: a toplevel binding still catches
        # wheel events from every child widget, but popups keep their own.
        self.root.bind("<MouseWheel>", self._on_mousewheel)

        # Settings footer
        tk.Frame(self.root, bg=GLASS["separator"], height=1).pack(fill=tk.X, padx=15)
        footer = tk.Frame(self.root, bg=GLASS["bg"], pady=6)
        footer.pack(fill=tk.X, padx=15)
        self.gear_btn = tk.Label(
            footer, text="\u2699", fg=GLASS["text_tertiary"], bg=GLASS["bg"],
            font=(FONT_FAMILY, 24)
        )
        self.gear_btn.pack(side=tk.LEFT)
        self.gear_btn.bind("<Button-1>", lambda e: self._show_settings())
        self.gear_btn.bind("<Enter>", lambda e: self.gear_btn.config(fg=GLASS["text"]))
        self.gear_btn.bind("<Leave>", lambda e: self.gear_btn.config(fg=GLASS["text_tertiary"]))

    def _show_standings(self):
        if self.standings_panel and self.standings_panel.winfo_exists():
            self.standings_panel.lift()
            return
        self.standings_panel = StandingsPanel(self.root, self.api)

    def _show_settings(self):
        if self.settings_panel and self.settings_panel.winfo_exists():
            self.settings_panel.lift()
            return
        self.settings_panel = SettingsPanel(self.root, self.settings)

    def _on_frame_configure(self, event):
        self.canvas.configure(scrollregion=self.canvas.bbox("all"))

    def _on_canvas_configure(self, event):
        self.canvas.itemconfig(self.canvas_window, width=event.width)

    def _on_mousewheel(self, event):
        # macOS uses different delta values than Windows
        if sys.platform == "darwin":
            self.canvas.yview_scroll(int(-1 * event.delta), "units")
        else:
            self.canvas.yview_scroll(int(-1 * (event.delta / 120)), "units")

    def _format_date_label(self, date) -> str:
        """Format date for display in the date picker."""
        today = datetime.now().date()
        yesterday = today - timedelta(days=1)
        tomorrow = today + timedelta(days=1)

        if date == today:
            return "Today"
        elif date == yesterday:
            return "Yesterday"
        elif date == tomorrow:
            return "Tomorrow"
        else:
            return date.strftime("%a, %b %-d") if sys.platform != "win32" else date.strftime("%a, %b %d").replace(" 0", " ")

    def _change_date(self, delta: int):
        """Change selected date by delta days."""
        self.selected_date = self.selected_date + timedelta(days=delta)
        self.date_label.config(text=self._format_date_label(self.selected_date))

        self._clear_game_cards()
        self._request_refresh()

    def _go_to_today(self):
        """Jump back to today's date."""
        today = datetime.now().date()
        if self.selected_date != today:
            self.selected_date = today
            self.date_label.config(text=self._format_date_label(self.selected_date))
            self._clear_game_cards()
            self._request_refresh()

    def _request_refresh(self):
        """Fetch on a worker thread so clicks never block on network I/O."""
        self.status_label.config(text="Loading...", fg=GLASS["text_tertiary"])
        threading.Thread(target=self._fetch_and_update, daemon=True).start()

    def _manual_refresh(self):
        """Force an immediate refresh of game data."""
        # Visual feedback - briefly change refresh icon color
        self.refresh_btn.config(fg=GLASS["accent"])
        self.updated_label.config(text="Refreshing...")
        # Run fetch in background thread to avoid blocking UI
        def refresh():
            self._fetch_and_update()
            self.root.after(100, lambda: self.refresh_btn.config(fg=GLASS["text_tertiary"]))
        threading.Thread(target=refresh, daemon=True).start()

    def _clear_game_cards(self):
        """Clear all game cards from the UI."""
        for card in self.game_cards.values():
            card.destroy()
        self.game_cards.clear()

    def _start_update_thread(self):
        def update_loop():
            while self.running:
                self._fetch_and_update()
                for _ in range(15):
                    if not self.running:
                        break
                    time.sleep(1)
        threading.Thread(target=update_loop, daemon=True).start()

    def _fetch_and_update(self):
        date_str = self.selected_date.strftime("%Y-%m-%d")
        schedule = self.api.get_schedule_by_date(date_str)
        if not schedule:
            self.root.after(0, lambda: self.status_label.config(text="Offline"))
            return

        # Find games for the selected date in the gameWeek array
        games = []
        for day in schedule.get("gameWeek", []):
            if day.get("date") == date_str:
                games = day.get("games", [])
                break

        game_list = [parse_game_info(g) for g in games]

        # For live games, fetch boxscore and play-by-play for detailed info
        # Game states: LIVE, CRIT (critical/close game), PRE (pre-game)
        live_states = ("LIVE", "CRIT")
        for game in game_list:
            if game["game_state"] in live_states:
                boxscore = self.api.get_game_boxscore(game["game_id"])
                if boxscore:
                    clock_data = boxscore.get("clock", {})
                    game["clock"] = clock_data.get("timeRemaining", "")
                    game["in_intermission"] = clock_data.get("inIntermission", False)
                    period_data = boxscore.get("periodDescriptor", {})
                    game["period"] = period_data.get("number", game.get("period"))

                    # If in shootout (period 5), fetch landing data for shootout attempts
                    if game.get("period") == 5:
                        landing = self.api.get_game_landing(game["game_id"])
                        if landing:
                            shootout = parse_shootout_from_landing(landing)
                            game["shootout"] = shootout

                # Fetch play-by-play to calculate power play status (not needed for shootout)
                if game.get("period", 0) < 5:
                    try:
                        pbp = self.api.get_game_play_by_play(game["game_id"])
                        if pbp:
                            pp_status = calculate_powerplay_status(pbp)
                            game["away_team"]["on_powerplay"] = pp_status["away_on_pp"]
                            game["home_team"]["on_powerplay"] = pp_status["home_on_pp"]
                    except Exception as e:
                        print(f"PP calculation error for game {game.get('game_id')}: {e}")

        # Sort by start time only on first load, then preserve order
        if not self.game_cards:
            game_list.sort(key=lambda g: g.get("start_time", ""))

        # Update last updated time
        self.last_updated = datetime.now()

        self.root.after(0, lambda: self._update_ui(game_list, date_str))

    def _update_ui(self, games: List[dict], date_str: Optional[str] = None):
        # A slower request for a date the user has already navigated away from
        # must not overwrite the list they are looking at now.
        if date_str is not None and date_str != self.selected_date.strftime("%Y-%m-%d"):
            return

        live_count = sum(1 for g in games if g["game_state"] in ("LIVE", "CRIT"))

        if live_count > 0:
            self.status_label.config(text=f"{live_count} live", fg=GLASS["red"])
        else:
            self.status_label.config(text=f"{len(games)} games", fg=GLASS["text_tertiary"])

        # Update last updated label
        if self.last_updated:
            time_str = self.last_updated.strftime("%-I:%M %p") if sys.platform != "win32" else self.last_updated.strftime("%I:%M %p").lstrip("0")
            self.updated_label.config(text=f"Updated {time_str}")

        # Get current order of game IDs
        new_order = [g["game_id"] for g in games]
        current_order = [gid for gid in self.game_cards.keys() if gid in set(new_order)]

        # Check if order changed
        order_changed = new_order != current_order

        current_ids = set()

        for game in games:
            game_id = game["game_id"]
            current_ids.add(game_id)

            if game_id in self.game_cards:
                # Check if game state changed - if so, recreate the card
                old_state = self.game_cards[game_id].game_data.get("game_state", "")
                new_state = game.get("game_state", "")
                # Normalize states for comparison (LIVE and CRIT are equivalent display-wise)
                old_is_live = old_state in ("LIVE", "CRIT")
                new_is_live = new_state in ("LIVE", "CRIT")
                old_is_final = old_state in ("FINAL", "OFF")
                new_is_final = new_state in ("FINAL", "OFF")

                state_category_changed = (old_is_live != new_is_live) or (old_is_final != new_is_final)

                if state_category_changed:
                    # State changed significantly, recreate the card
                    self.game_cards[game_id].destroy()
                    card = GameCard(self.games_frame, game, on_click=self._show_game_details, settings=self.settings)
                    card.pack(fill=tk.X, pady=2)
                    self.game_cards[game_id] = card
                else:
                    # Just update the existing card
                    self.game_cards[game_id].update_game(game)
            else:
                card = GameCard(self.games_frame, game, on_click=self._show_game_details, settings=self.settings)
                card.pack(fill=tk.X, pady=2)
                self.game_cards[game_id] = card

        # Remove cards for games that no longer exist
        for game_id in list(self.game_cards.keys()):
            if game_id not in current_ids:
                self.game_cards[game_id].destroy()
                del self.game_cards[game_id]

        # Only repack if order changed
        if order_changed:
            for game_id in new_order:
                if game_id in self.game_cards:
                    self.game_cards[game_id].pack_forget()
                    self.game_cards[game_id].pack(fill=tk.X, pady=2)

    def run(self):
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        self.root.mainloop()

    def _on_close(self):
        self.running = False
        self.root.destroy()


if __name__ == "__main__":
    app = NHLTrackerApp()
    app.run()
