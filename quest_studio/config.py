"""
Core configuration, filesystem paths, and public Discord endpoints for Quest Studio.
Supports both source runs and PyInstaller frozen executables (sys._MEIPASS).
"""

import os
import sys

IS_FROZEN = getattr(sys, "frozen", False)
PROJECT_ROOT = (
    os.path.dirname(os.path.abspath(sys.executable))
    if IS_FROZEN
    else os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
)
BUNDLE_ROOT = getattr(sys, "_MEIPASS", PROJECT_ROOT)


def _resolve_data_dir() -> str:
    candidate = os.path.join(PROJECT_ROOT, "data")
    try:
        os.makedirs(candidate, exist_ok=True)
        probe = os.path.join(candidate, ".write_test")
        with open(probe, "w", encoding="utf-8") as f:
            f.write("ok")
        os.remove(probe)
        return candidate
    except Exception:
        fallback_base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
        fallback = os.path.join(fallback_base, "QuestStudio", "data")
        os.makedirs(fallback, exist_ok=True)
        return fallback


DATA_DIR = _resolve_data_dir()
BUNDLED_DATA_DIR = os.path.join(BUNDLE_ROOT, "data")
WEB_UI_DIR = os.path.join(BUNDLE_ROOT, "web_ui")
ASSETS_DIR = os.path.join(BUNDLE_ROOT, "quest_studio", "assets")

ROBLOX_APP_ID = "363445589247131668"

API_BASE = "https://discord.com/api/v9"
ENDPOINTS = {
    "detectable_games": f"{API_BASE}/applications/detectable",
    "non_game_detectable": f"{API_BASE}/applications/non-games/detectable",
    "app_rpc": lambda app_id: f"{API_BASE}/applications/{app_id}/rpc",
    "app_directory_search": f"{API_BASE}/application-directory/search",
}
