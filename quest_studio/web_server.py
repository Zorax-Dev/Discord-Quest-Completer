"""
FastAPI Backend for Quest Studio GUI (Tokenless Local Process & Discord IPC Mode).
"""

import json
import os
import re
import threading
from typing import Any, Dict, List, Optional

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from quest_studio.catalog import (
    ALL_GAMES,
    create_roblox_game_entry,
    format_app_date,
    get_latest_games,
    get_sync_state,
    is_discord_client_open,
    lookup_app_by_id,
    search_discord_live,
    search_games,
    start_background_sync,
    sync_detectable_games_from_discord,
)
from quest_studio.config import DATA_DIR, ROBLOX_APP_ID, WEB_UI_DIR
from quest_studio.process_manager import ContinuousGameManager

SETTINGS_PATH = os.path.join(DATA_DIR, "ui_settings.json")
DEFAULT_SETTINGS = {"theme": "stone-heart"}
VALID_THEMES = {"stone-heart", "harmonious", "ink"}

game_mgr = ContinuousGameManager()
app = FastAPI(title="Quest Studio", docs_url=None, redoc_url=None)


class _AppState:
    def __init__(self):
        self.lock = threading.Lock()
        self.settings: Dict[str, Any] = self._load_settings()
        self.startup_initialized = False

    def _load_settings(self) -> Dict[str, Any]:
        if os.path.exists(SETTINGS_PATH):
            try:
                with open(SETTINGS_PATH, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    if isinstance(data, dict) and data.get("theme") in VALID_THEMES:
                        return {"theme": data["theme"]}
            except Exception:
                pass
        return dict(DEFAULT_SETTINGS)

    def save_settings(self):
        try:
            os.makedirs(DATA_DIR, exist_ok=True)
            with open(SETTINGS_PATH, "w", encoding="utf-8") as f:
                json.dump(self.settings, f, indent=2)
        except Exception:
            pass


state = _AppState()


def initialize_backend():
    """Run startup catalog sync once in background."""
    with state.lock:
        if state.startup_initialized:
            return
        state.startup_initialized = True
    start_background_sync()


def _serialize_game(g: dict, running_map: Dict[str, dict]) -> dict:
    gid = str(g.get("id") or "")
    key = gid if gid else g.get("exe", "")
    run_info = running_map.get(key)
    return {
        "key": key,
        "id": gid,
        "parent_app_id": g.get("parent_app_id") or (ROBLOX_APP_ID if g.get("roblox") else None),
        "name": g.get("name", ""),
        "exe": g.get("exe", ""),
        "exe_path": g.get("exe_path") or g.get("exe", ""),
        "extra_exes": g.get("extra_exes") or [],
        "has_exe": bool(g.get("has_exe")),
        "args": g.get("args"),
        "non_game": bool(g.get("non_game")),
        "roblox": bool(g.get("roblox")),
        "is_quest": bool(g.get("is_quest")),
        "activity": bool(g.get("activity")),
        "activity_details": g.get("activity_details"),
        "added_date": format_app_date(gid),
        "running": run_info is not None,
        "uptime": run_info.get("uptime", "-") if run_info else "-",
        "elapsed_secs": run_info.get("elapsed_secs", 0) if run_info else 0,
        "ipc_connected": bool(run_info.get("ipc_connected")) if run_info else False,
    }


def _filter_pool(pool: List[dict], query: str, limit: int) -> List[dict]:
    if not query:
        return pool[:limit]
    ql = query.lower()
    return [
        g for g in pool
        if ql in g.get("name", "").lower()
        or ql in g.get("exe", "").lower()
        or ql == str(g.get("id", ""))
        or any(ql in a.lower() for a in g.get("aliases", []))
    ][:limit]


class SearchLiveReq(BaseModel):
    query: str


class AddAppReq(BaseModel):
    input: str


class StartGameReq(BaseModel):
    app_id: str = ""
    name: str
    exe: str
    exe_path: Optional[str] = None
    args: Optional[str] = None
    non_game: bool = False
    roblox: bool = False
    activity_details: Optional[str] = None
    extra_exes: Optional[List[str]] = None
    ipc_app_id: Optional[str] = None


class RobloxStartReq(BaseModel):
    name: str


class KeyReq(BaseModel):
    key: str


class SettingsReq(BaseModel):
    theme: Optional[str] = None


@app.get("/")
def serve_index():
    return FileResponse(os.path.join(WEB_UI_DIR, "index.html"))


@app.get("/api/state")
def get_state():
    running = game_mgr.get_running_games()
    with state.lock:
        settings = dict(state.settings)

    return {
        "sync_state": get_sync_state(),
        "discord_open": is_discord_client_open(),
        "running_games": running,
        "counts": {
            "total": len(ALL_GAMES),
            "quests": sum(1 for g in ALL_GAMES if g.get("is_quest")),
            "roblox": sum(1 for g in ALL_GAMES if g.get("roblox")),
            "apps": sum(1 for g in ALL_GAMES if g.get("non_game")),
            "activities": sum(1 for g in ALL_GAMES if g.get("activity")),
            "running": len(running),
        },
        "settings": settings,
    }


@app.get("/api/games")
def list_games(filter: str = "all", q: str = "", limit: int = 200):
    limit = max(1, min(limit, 500))
    running = game_mgr.get_running_games()
    running_map = {r["key"]: r for r in running}
    query = q.strip()

    if filter == "latest":
        items = _filter_pool(get_latest_games(limit=500), query, limit)
    elif filter == "roblox":
        items = _filter_pool([g for g in ALL_GAMES if g.get("roblox")], query, limit)
    elif filter == "apps":
        items = _filter_pool([g for g in ALL_GAMES if g.get("non_game")], query, limit)
    elif filter == "quests":
        items = _filter_pool([g for g in ALL_GAMES if g.get("is_quest")], query, limit)
    elif filter == "activities":
        items = _filter_pool([g for g in ALL_GAMES if g.get("activity")], query, limit)
    elif filter == "running":
        items = [
            g for g in ALL_GAMES
            if (str(g.get("id") or "") or g.get("exe", "")) in running_map
        ]
        known_keys = {str(g.get("id") or "") or g.get("exe", "") for g in items}
        for k, r in running_map.items():
            if k not in known_keys:
                items.append({
                    "id": r.get("app_id", ""),
                    "name": r["name"],
                    "exe": r["exe"],
                    "exe_path": r.get("exe_path", r["exe"]),
                    "has_exe": True,
                    "roblox": bool(r.get("roblox")),
                })
    else:
        items = search_games(query, limit=limit)

    return {"games": [_serialize_game(g, running_map) for g in items], "total": len(ALL_GAMES)}


@app.post("/api/sync")
def trigger_sync():
    ok, count, msg = sync_detectable_games_from_discord()
    return {"ok": ok, "count": count, "message": msg, "sync_state": get_sync_state()}


@app.post("/api/search-live")
def trigger_live_search(req: SearchLiveReq):
    found = search_discord_live(req.query, limit=30)
    running_map = {r["key"]: r for r in game_mgr.get_running_games()}
    return {"found": [_serialize_game(g, running_map) for g in found], "count": len(found)}


@app.post("/api/add-app")
def add_custom_app(req: AddAppReq):
    raw = req.input.strip()
    if not raw:
        raise HTTPException(status_code=400, detail="Enter a Discord App ID, URL, or executable name.")

    match = re.search(r"\b(\d{16,20})\b", raw)
    running_map = {r["key"]: r for r in game_mgr.get_running_games()}
    if match:
        entry = lookup_app_by_id(match.group(1), mark_quest=True)
        if not entry:
            raise HTTPException(status_code=404, detail=f"Discord App {match.group(1)} not found.")
        return {"ok": True, "game": _serialize_game(entry, running_map)}

    if raw.lower().startswith("roblox:"):
        exp_name = raw.split(":", 1)[1].strip() or "Untitled Boxing Game"
        entry = create_roblox_game_entry(exp_name)
        return {"ok": True, "game": _serialize_game(entry, running_map)}

    exe_clean = raw if raw.lower().endswith(".exe") else f"{raw}.exe"
    entry = {
        "id": "",
        "name": raw.replace(".exe", "").title(),
        "exe": os.path.basename(exe_clean),
        "exe_path": exe_clean,
        "has_exe": True,
        "non_game": True,
        "custom": True,
    }
    ALL_GAMES.insert(0, entry)
    return {"ok": True, "game": _serialize_game(entry, running_map)}


@app.post("/api/roblox/start")
def start_roblox_experience(req: RobloxStartReq):
    exp_name = req.name.strip()
    if not exp_name:
        raise HTTPException(status_code=400, detail="Enter a Roblox game name.")

    entry = create_roblox_game_entry(exp_name)
    ok, msg = game_mgr.start_game(
        app_id=entry["id"],
        name=entry["name"],
        exe_name=entry["exe"],
        exe_path=entry.get("exe_path"),
        spawn_linux_alias=True,
        extra_exes=entry.get("extra_exes"),
        roblox=True,
        activity_details=entry.get("activity_details"),
        ipc_app_id=entry.get("parent_app_id") or ROBLOX_APP_ID,
    )
    return {"ok": ok, "message": msg, "running_games": game_mgr.get_running_games()}


@app.post("/api/games/start")
def start_game_route(req: StartGameReq):
    args = req.args
    is_non_game = req.non_game
    is_roblox = req.roblox
    extra_exes = req.extra_exes
    activity_details = req.activity_details
    ipc_app_id = req.ipc_app_id

    for g in ALL_GAMES:
        if (req.app_id and str(g.get("id")) == str(req.app_id)) or (not req.app_id and g.get("exe") == req.exe):
            args = args or g.get("args")
            is_non_game = is_non_game or bool(g.get("non_game"))
            is_roblox = is_roblox or bool(g.get("roblox"))
            extra_exes = extra_exes or g.get("extra_exes")
            activity_details = activity_details or g.get("activity_details")
            ipc_app_id = ipc_app_id or g.get("parent_app_id")
            break

    ok, msg = game_mgr.start_game(
        app_id=req.app_id,
        name=req.name,
        exe_name=req.exe,
        exe_path=req.exe_path,
        args=args,
        spawn_linux_alias=bool(is_non_game or is_roblox),
        extra_exes=extra_exes,
        roblox=is_roblox,
        activity_details=activity_details,
        ipc_app_id=ipc_app_id,
    )
    return {"ok": ok, "message": msg, "running_games": game_mgr.get_running_games()}


@app.post("/api/games/stop")
def stop_game_route(req: KeyReq):
    ok, msg = game_mgr.stop_game(req.key)
    return {"ok": ok, "message": msg, "running_games": game_mgr.get_running_games()}


@app.post("/api/games/stop-all")
def stop_all_games_route():
    count = game_mgr.stop_all()
    return {"ok": True, "stopped": count, "running_games": []}


@app.get("/api/settings")
def get_settings():
    with state.lock:
        return dict(state.settings)


@app.post("/api/settings")
def update_settings(req: SettingsReq):
    with state.lock:
        if req.theme and req.theme in VALID_THEMES:
            state.settings["theme"] = req.theme
        state.save_settings()
        return dict(state.settings)


if os.path.isdir(WEB_UI_DIR):
    app.mount("/", StaticFiles(directory=WEB_UI_DIR, html=True), name="web_ui")

