#!/usr/bin/env python3
"""
Build NHL Tracker into a standalone app for macOS or Windows.

Usage:
    python build.py          # Build for the current platform
    python build.py --clean  # Remove previous build artifacts first

Requires: pip install pyinstaller pillow
"""

import subprocess
import sys
import os
import shutil
import platform

ROOT = os.path.dirname(os.path.abspath(__file__))
APP_NAME = "NHL Tracker"


def clean():
    """Remove previous build artifacts."""
    for d in ("build", "dist"):
        path = os.path.join(ROOT, d)
        if os.path.exists(path):
            print(f"Removing {d}/...")
            shutil.rmtree(path)
    spec = os.path.join(ROOT, f"{APP_NAME}.spec")
    if os.path.exists(spec):
        os.remove(spec)


def build():
    is_mac = sys.platform == "darwin"
    is_win = sys.platform == "win32"

    # Separator for --add-data differs by platform
    sep = ":" if not is_win else ";"

    cmd = [
        sys.executable, "-m", "PyInstaller",
        "--name", APP_NAME,
        "--windowed",           # No console window
        "--onedir",             # Directory bundle (faster startup than --onefile)
        "--noconfirm",          # Overwrite without asking
        f"--add-data=logos{sep}logos",
        f"--add-data=goal_horn.wav{sep}.",
        f"--add-data=nhl_api.py{sep}.",
    ]

    # macOS: set the app icon if we have one
    icon_path = os.path.join(ROOT, "logos", "NHL.png")
    if is_mac and os.path.exists(icon_path):
        # PyInstaller can use .icns on macOS; .png works too
        cmd += ["--icon", icon_path]
    elif is_win and os.path.exists(os.path.join(ROOT, "icon.ico")):
        cmd += ["--icon", os.path.join(ROOT, "icon.ico")]

    # Hidden imports that PyInstaller might miss
    cmd += [
        "--hidden-import", "PIL",
        "--hidden-import", "PIL.Image",
        "--hidden-import", "PIL.ImageTk",
    ]

    # Entry point
    cmd.append("app.py")

    print(f"Building {APP_NAME} for {platform.system()}...")
    print(f"Command: {' '.join(cmd)}\n")

    result = subprocess.run(cmd, cwd=ROOT)
    if result.returncode != 0:
        print(f"\nBuild failed with exit code {result.returncode}")
        sys.exit(1)

    # Print result
    if is_mac:
        app_path = os.path.join(ROOT, "dist", f"{APP_NAME}.app")
        if os.path.exists(app_path):
            print(f"\nBuild complete: {app_path}")
            print("You can drag this .app to /Applications or double-click to run.")
        else:
            dist_dir = os.path.join(ROOT, "dist", APP_NAME)
            print(f"\nBuild complete: {dist_dir}/")
    elif is_win:
        exe_path = os.path.join(ROOT, "dist", APP_NAME, f"{APP_NAME}.exe")
        print(f"\nBuild complete: {exe_path}")
        print("You can run the .exe directly or zip the folder for distribution.")
    else:
        print(f"\nBuild complete: dist/{APP_NAME}/")


if __name__ == "__main__":
    if "--clean" in sys.argv:
        clean()
    build()
