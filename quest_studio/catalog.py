"""
Discord-Detectable Games, Apps, Activities, and Roblox Presets Catalog.
Fetches live entries from Discord endpoints, sorts newest-first, and supports
instant multi-token search and live directory lookup.
"""

import ctypes
import json
import logging
import os
import re
import socket
import threading
import time
from datetime import datetime, timezone
from typing import Dict, List, Optional, Tuple

import requests

from quest_studio.config import BUNDLED_DATA_DIR, DATA_DIR, ENDPOINTS, ROBLOX_APP_ID

logger = logging.getLogger("quest_studio")
_SYNC_LOCK = threading.Lock()
_SYNC_STATE: Dict[str, any] = {
    "status": "idle",
    "last_sync_ts": 0.0,
    "count": 0,
    "new_count": 0,
    "message": "Not synced yet",
}


def _data_path(filename: str) -> str:
    """Resolve JSON catalog path inside DATA_DIR."""
    os.makedirs(DATA_DIR, exist_ok=True)
    return os.path.join(DATA_DIR, filename)


def _snowflake_ts(app_id: str) -> int:
    """Extract millisecond timestamp from a Discord Snowflake ID."""
    try:
        sid = int(str(app_id).strip())
        if sid > 4194304:
            return (sid >> 22) + 1420070400000
    except Exception:
        pass
    return 0


def format_app_date(app_id: str) -> str:
    """Return human-readable YYYY-MM-DD date derived from Discord Snowflake ID."""
    ts_ms = _snowflake_ts(app_id)
    if ts_ms <= 1420070400000:
        return "-"
    try:
        dt = datetime.fromtimestamp(ts_ms / 1000.0, tz=timezone.utc)
        return dt.strftime("%Y-%m-%d")
    except Exception:
        return "-"


def _extract_exe_info(app_obj: dict, app_name: str, gid: str) -> Tuple[str, str, bool]:
    """Extract primary executable filename, relative path, and official exe flag."""
    exes = app_obj.get("executables") or []
    win_non_launcher = [
        e.get("name") for e in exes
        if isinstance(e, dict) and e.get("os") == "win32" and not e.get("is_launcher") and e.get("name")
    ]
    win_any = [
        e.get("name") for e in exes
        if isinstance(e, dict) and e.get("os") == "win32" and e.get("name")
    ]
    any_os = [
        e.get("name") for e in exes
        if isinstance(e, dict) and e.get("name")
    ]

    chosen_raw = ""
    if win_non_launcher:
        chosen_raw = str(win_non_launcher[0])
    elif win_any:
        chosen_raw = str(win_any[0])
    elif any_os:
        chosen_raw = str(any_os[0])

    if chosen_raw:
        norm_path = chosen_raw.replace("\\", "/").lstrip("/")
        base_name = norm_path.split("/")[-1]
        if base_name:
            return base_name, norm_path, True

    clean = "".join(c for c in app_name if c.isalnum() or c in ("-", "_")).lower()
    fallback_exe = f"{clean}.exe" if clean else f"game_{gid}.exe"
    return fallback_exe, fallback_exe, False


def _extract_exe_args(app_obj: dict) -> Optional[str]:
    """Extract optional launch arguments registered on Discord executables."""
    for e in (app_obj.get("executables") or []):
        if isinstance(e, dict) and e.get("os") == "win32" and e.get("arguments"):
            return str(e["arguments"]).strip()
    return None


def _is_discord_process_running_win32() -> bool:
    """Fast zero-console Windows check for running Discord Desktop processes or IPC pipe."""
    k32 = getattr(ctypes, "windll", None) and ctypes.windll.kernel32
    if not k32:
        return False

    for idx in range(3):
        try:
            if k32.WaitNamedPipeW(rf"\\.\pipe\discord-ipc-{idx}", 1):
                return True
        except Exception:
            pass

    class _PROCESSENTRY32W(ctypes.Structure):
        _fields_ = [
            ("dwSize", ctypes.c_uint32),
            ("cntUsage", ctypes.c_uint32),
            ("th32ProcessID", ctypes.c_uint32),
            ("th32DefaultHeapID", ctypes.c_size_t),
            ("th32ModuleID", ctypes.c_uint32),
            ("cntThreads", ctypes.c_uint32),
            ("th32ParentProcessID", ctypes.c_uint32),
            ("pcPriClassBase", ctypes.c_long),
            ("dwFlags", ctypes.c_uint32),
            ("szExeFile", ctypes.c_wchar * 260),
        ]

    snap = k32.CreateToolhelp32Snapshot(0x00000002, 0)
    if snap == ctypes.c_void_p(-1).value:
        return False
    try:
        pe = _PROCESSENTRY32W()
        pe.dwSize = ctypes.sizeof(_PROCESSENTRY32W)
        if k32.Process32FirstW(snap, ctypes.byref(pe)):
            while True:
                exe = pe.szExeFile.lower()
                if "discord" in exe or "vesktop" in exe:
                    return True
                if not k32.Process32NextW(snap, ctypes.byref(pe)):
                    break
    finally:
        k32.CloseHandle(snap)
    return False


def is_discord_client_open() -> bool:
    """Detect whether a local Discord Desktop client is running on Linux or Windows."""
    for port in (6463, 6464, 6465):
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.10):
                return True
        except Exception:
            pass
    if os.name == "nt":
        try:
            return _is_discord_process_running_win32()
        except Exception:
            return False
    if os.path.isdir("/proc"):
        try:
            for pid in os.listdir("/proc"):
                if not pid.isdigit():
                    continue
                try:
                    with open(f"/proc/{pid}/comm", "r", encoding="utf-8", errors="ignore") as f:
                        if "discord" in f.read().strip().lower():
                            return True
                except Exception:
                    continue
        except Exception:
            pass
    return False


def _sort_games_catalog(games_list: List[Dict[str, any]]) -> List[Dict[str, any]]:
    """Sort catalog so quest/newest entries with real executables appear first."""
    def sort_key(g: Dict[str, any]):
        is_quest = 1 if g.get("is_quest") else 0
        has_exe = 1 if g.get("has_exe") else 0
        is_act = 1 if g.get("activity") else 0
        ts = _snowflake_ts(str(g.get("id", "")))
        if is_quest:
            tier = 0
        elif has_exe:
            tier = 1
        elif is_act:
            tier = 2
        else:
            tier = 3
        return (tier, -ts, str(g.get("name", "")).lower())

    return sorted(games_list, key=sort_key)


KNOWN_SPECIAL_QUEST_GAMES: List[Dict[str, any]] = [
    {
        "name": "EXOPLANET",
        "id": "1557799582732124221",
        "exe": "exoplanet.exe",
        "aliases": ["Audible: Exoplanet", "Audibles Exoplanet", "Audible", "Andy Weir Exoplanet", "Exoplanet Quest", "Exoplanet Activity"],
        "is_quest": True,
        "activity": True,
    },
    {
        "name": "Call of Duty: Modern Warfare 4",
        "id": "1539812812854132867",
        "exe": "cod.exe",
        "aliases": ["COD MW4", "Modern Warfare 4", "Call of Duty"],
        "is_quest": True,
        "activity": False,
    },
    {
        "name": "Where Winds Meet",
        "id": "1437509662303059998",
        "exe": "wwm.exe",
        "aliases": ["WWM", "Where Winds Meet Quest"],
        "is_quest": True,
        "activity": False,
    },
    {
        "name": "Marvel Tokon: Fighting Souls",
        "id": "1428207854153633852",
        "exe": "marveltokon:fightingsouls.exe",
        "aliases": ["Marvel Tokon", "Fighting Souls"],
        "is_quest": True,
        "activity": False,
    },
    {
        "name": "Battlefield 6",
        "id": "1425690433018925056",
        "exe": "bf6event.exe",
        "aliases": ["BF6", "Battlefield 6 Event"],
        "is_quest": True,
        "activity": False,
    },
    {
        "name": "ARKNIGHTS: ENDFIELD",
        "id": "1461154307171811401",
        "exe": "endfield.exe",
        "aliases": ["Endfield", "Arknights Endfield", "Yinglung Pass"],
        "is_quest": True,
        "activity": False,
    },
    {
        "name": "Marvel Rivals",
        "id": "1222472719279587428",
        "exe": "marvelrivals.exe",
        "aliases": ["Marvel Rivals", "Rivals"],
        "is_quest": True,
        "activity": False,
    },
    {
        "name": "Path of Exile 2",
        "id": "1314644081691234324",
        "exe": "pathofexile2.exe",
        "aliases": ["PoE 2", "Path of Exile 2"],
        "is_quest": True,
        "activity": False,
    },
    {
        "name": "Monster Hunter Wilds",
        "id": "1306357637893587015",
        "exe": "monsterhunterwilds.exe",
        "aliases": ["MHWs", "Monster Hunter Wilds", "Wilds"],
        "is_quest": True,
        "activity": False,
    },
]

EMBEDDED_DETECTABLE_GAMES: List[Dict[str, any]] = [
    {
        "name": "EXOPLANET",
        "id": "1557799582732124221",
        "exe": "exoplanet.exe",
        "aliases": ["Audible: Exoplanet", "Audibles Exoplanet", "Audible", "Andy Weir Exoplanet", "Exoplanet Quest"],
        "is_quest": True,
        "activity": True,
    },
    {"name": "Call of Duty: Modern Warfare 4", "id": "1539812812854132867", "exe": "cod.exe"},
    {"name": "Where Winds Meet", "id": "1437509662303059998", "exe": "wwm.exe"},
    {"name": "Fortnite", "id": "1402418703554842694", "exe": "fortniteclient-win64-shipping.exe"},
    {"name": "HELLDIVERS 2", "id": "1205090671527071784", "exe": "helldivers2.exe"},
    {"name": "Albion Online", "id": "496526645671231488", "exe": "albion-online.exe"},
    {"name": "Genshin Impact", "id": "762434991303950386", "exe": "genshinimpact.exe"},
    {"name": "ARKNIGHTS: ENDFIELD", "id": "1461154307171811401", "exe": "endfield.exe"},
    {"name": "Marvel Tokon: Fighting Souls", "id": "1428207854153633852", "exe": "marveltokon:fightingsouls.exe"},
    {"name": "Battlefield 6", "id": "1425690433018925056", "exe": "bf6event.exe"},
    {"name": "Zenless Zone Zero", "id": "1257819671114289184", "exe": "zenlesszonezero.exe"},
    {"name": "League of Legends", "id": "1402418696126992445", "exe": "league of legends.exe"},
    {"name": "Counter-Strike 2", "id": "1157924041793736724", "exe": "cs2.exe"},
    {"name": "Minecraft", "id": "432980957394370572", "exe": "javaw.exe"},
    {"name": "VALORANT", "id": "700136079562375258", "exe": "valorant-win64-shipping.exe"},
    {"name": "Marvel Rivals", "id": "1222472719279587428", "exe": "marvelrivals.exe"},
    {"name": "Path of Exile 2", "id": "1314644081691234324", "exe": "pathofexile2.exe"},
    {"name": "Monster Hunter Wilds", "id": "1306357637893587015", "exe": "monsterhunterwilds.exe"},
]

KNOWN_NON_GAME_APPS: Dict[str, Dict[str, any]] = {
    "1491208267928703226": {"name": "Firefox", "exe": "firefox.exe", "exe_path": "firefox.exe"},
    "1461096171568107647": {"name": "Chrome", "exe": "chrome.exe", "exe_path": "chrome.exe"},
    "1461077510887309650": {"name": "Opera GX", "exe": "opera.exe", "exe_path": "operagx/opera.exe", "args": "--with-feature:gx-post-mortem=on"},
    "1415399944587706441": {"name": "Comet", "exe": "comet.exe", "exe_path": "comet/application/comet.exe"},
    "1512256241806606387": {"name": "GearUP", "exe": "gearup_booster.exe", "exe_path": "gearup_booster.exe"},
    "1461868820766654587": {"name": "Discord Quest Helper", "exe": "discord quest helper.exe", "exe_path": "discord quest helper.exe"},
}

KNOWN_ROBLOX_GAMES: List[Dict[str, any]] = [
    {
        "id": "roblox:untitled_boxing_game",
        "parent_app_id": ROBLOX_APP_ID,
        "name": "Untitled Boxing Game",
        "exe": "robloxplayerbeta.exe",
        "exe_path": "robloxplayerbeta.exe",
        "extra_exes": ["roblox.exe"],
        "has_exe": True,
        "roblox": True,
        "is_quest": True,
        "activity": False,
        "activity_details": "Playing Untitled Boxing Game",
        "aliases": ["Roblox", "Untitled Boxing Game", "UBG", "Roblox Boxing"],
    },
    {
        "id": ROBLOX_APP_ID,
        "parent_app_id": ROBLOX_APP_ID,
        "name": "ROBLOX",
        "exe": "robloxplayerbeta.exe",
        "exe_path": "robloxplayerbeta.exe",
        "extra_exes": ["roblox.exe"],
        "has_exe": True,
        "roblox": True,
        "is_quest": True,
        "activity": False,
        "activity_details": "Playing Roblox",
        "aliases": ["Roblox", "Roblox Player"],
    },
    {
        "id": "roblox:fisch",
        "parent_app_id": ROBLOX_APP_ID,
        "name": "Fisch (Roblox)",
        "exe": "robloxplayerbeta.exe",
        "exe_path": "robloxplayerbeta.exe",
        "extra_exes": ["roblox.exe"],
        "has_exe": True,
        "roblox": True,
        "is_quest": False,
        "activity": False,
        "activity_details": "Playing Fisch",
        "aliases": ["Roblox", "Fisch"],
    },
    {
        "id": "roblox:dress_to_impress",
        "parent_app_id": ROBLOX_APP_ID,
        "name": "Dress To Impress (Roblox)",
        "exe": "robloxplayerbeta.exe",
        "exe_path": "robloxplayerbeta.exe",
        "extra_exes": ["roblox.exe"],
        "has_exe": True,
        "roblox": True,
        "is_quest": False,
        "activity": False,
        "activity_details": "Playing Dress To Impress",
        "aliases": ["Roblox", "Dress To Impress", "DTI"],
    },
    {
        "id": "roblox:blox_fruits",
        "parent_app_id": ROBLOX_APP_ID,
        "name": "Blox Fruits (Roblox)",
        "exe": "robloxplayerbeta.exe",
        "exe_path": "robloxplayerbeta.exe",
        "extra_exes": ["roblox.exe"],
        "has_exe": True,
        "roblox": True,
        "is_quest": False,
        "activity": False,
        "activity_details": "Playing Blox Fruits",
        "aliases": ["Roblox", "Blox Fruits"],
    },
    {
        "id": "roblox:doors",
        "parent_app_id": ROBLOX_APP_ID,
        "name": "DOORS (Roblox)",
        "exe": "robloxplayerbeta.exe",
        "exe_path": "robloxplayerbeta.exe",
        "extra_exes": ["roblox.exe"],
        "has_exe": True,
        "roblox": True,
        "is_quest": False,
        "activity": False,
        "activity_details": "Playing DOORS",
        "aliases": ["Roblox", "DOORS"],
    },
    {
        "id": "roblox:anime_vanguards",
        "parent_app_id": ROBLOX_APP_ID,
        "name": "Anime Vanguards (Roblox)",
        "exe": "robloxplayerbeta.exe",
        "exe_path": "robloxplayerbeta.exe",
        "extra_exes": ["roblox.exe"],
        "has_exe": True,
        "roblox": True,
        "is_quest": False,
        "activity": False,
        "activity_details": "Playing Anime Vanguards",
        "aliases": ["Roblox", "Anime Vanguards"],
    },
    {
        "id": "roblox:rivals",
        "parent_app_id": ROBLOX_APP_ID,
        "name": "RIVALS (Roblox)",
        "exe": "robloxplayerbeta.exe",
        "exe_path": "robloxplayerbeta.exe",
        "extra_exes": ["roblox.exe"],
        "has_exe": True,
        "roblox": True,
        "is_quest": False,
        "activity": False,
        "activity_details": "Playing RIVALS",
        "aliases": ["Roblox", "RIVALS"],
    },
]


def _atomic_write_json(path: str, payload: any):
    """Write JSON atomically so concurrent readers never observe partial files."""
    tmp_path = f"{path}.tmp"
    with open(tmp_path, "w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2)
    os.replace(tmp_path, path)


def _persist_catalog(games_list: List[Dict[str, any]]):
    """Persist full and top-500 catalogs inside DATA_DIR."""
    try:
        _atomic_write_json(_data_path("games_db.json"), games_list)
        _atomic_write_json(_data_path("detectable_500.json"), games_list[:500])
    except Exception as e:
        logger.warning(f"Could not persist games JSON catalogs: {e}")


def create_roblox_game_entry(experience_name: str) -> Dict[str, any]:
    """Build or reuse a Roblox experience entry mapped to Discord's official Roblox App ID."""
    clean_name = " ".join(experience_name.strip().split())
    slug = re.sub(r"[^a-z0-9]+", "_", clean_name.lower()).strip("_") or "custom"
    gid = f"roblox:{slug}"

    for existing in ALL_GAMES:
        if str(existing.get("id")) == gid or (
            existing.get("roblox") and existing.get("name", "").lower() == clean_name.lower()
        ):
            return existing

    entry = {
        "id": gid,
        "parent_app_id": ROBLOX_APP_ID,
        "name": clean_name,
        "exe": "robloxplayerbeta.exe",
        "exe_path": "robloxplayerbeta.exe",
        "extra_exes": ["roblox.exe"],
        "has_exe": True,
        "roblox": True,
        "is_quest": True,
        "activity": False,
        "activity_details": f"Playing {clean_name}",
        "aliases": ["Roblox", clean_name],
        "custom": True,
    }
    ALL_GAMES.insert(0, entry)
    return entry


def load_all_detectable_games() -> List[Dict[str, any]]:
    """Load verified officially detectable Discord games list."""
    loaded_games: List[Dict[str, any]] = []
    search_paths = []
    for filename in ("games_db.json", "detectable_500.json"):
        search_paths.append(_data_path(filename))
        bundled_fp = os.path.join(BUNDLED_DATA_DIR, filename)
        if bundled_fp not in search_paths:
            search_paths.append(bundled_fp)

    for filepath in search_paths:
        if os.path.exists(filepath):
            try:
                with open(filepath, "r", encoding="utf-8") as f:
                    games = json.load(f)
                    if isinstance(games, list) and len(games) >= 50:
                        loaded_games = games
                        break
            except Exception:
                pass

    if not loaded_games:
        loaded_games = [dict(g) for g in EMBEDDED_DETECTABLE_GAMES]

    for g in loaded_games:
        gid = str(g.get("id", ""))
        if "has_exe" not in g:
            g["has_exe"] = bool(g.get("exe_path") and "/" in str(g.get("exe_path")))
        if "exe_path" not in g:
            g["exe_path"] = g.get("exe", "")
        if gid in KNOWN_NON_GAME_APPS:
            g["non_game"] = True
            g["has_exe"] = True
            if not g.get("args") and KNOWN_NON_GAME_APPS[gid].get("args"):
                g["args"] = KNOWN_NON_GAME_APPS[gid]["args"]
        if gid == ROBLOX_APP_ID or gid.startswith("roblox:") or g.get("roblox"):
            g["roblox"] = True
            g["has_exe"] = True
            g.setdefault("parent_app_id", ROBLOX_APP_ID)
            g.setdefault("extra_exes", ["roblox.exe"])

    existing_ids = {str(g.get("id")) for g in loaded_games}
    by_existing_id = {str(g.get("id")): g for g in loaded_games}

    for sg in KNOWN_SPECIAL_QUEST_GAMES:
        if str(sg["id"]) not in existing_ids:
            entry = dict(sg)
            entry.setdefault("has_exe", True)
            entry.setdefault("exe_path", entry.get("exe", ""))
            loaded_games.insert(0, entry)
            existing_ids.add(str(sg["id"]))
            by_existing_id[str(sg["id"])] = entry

    for rg in KNOWN_ROBLOX_GAMES:
        rg_id = str(rg["id"])
        if rg_id in by_existing_id:
            tgt = by_existing_id[rg_id]
            tgt["roblox"] = True
            tgt["has_exe"] = True
            tgt.setdefault("parent_app_id", ROBLOX_APP_ID)
            tgt.setdefault("extra_exes", ["roblox.exe"])
            if not tgt.get("activity_details") and rg.get("activity_details"):
                tgt["activity_details"] = rg["activity_details"]
        else:
            entry = dict(rg)
            loaded_games.insert(0, entry)
            existing_ids.add(rg_id)
            by_existing_id[rg_id] = entry

    for gid, meta in KNOWN_NON_GAME_APPS.items():
        if gid not in existing_ids:
            loaded_games.insert(0, {
                "name": meta["name"],
                "id": gid,
                "exe": meta["exe"],
                "exe_path": meta["exe_path"],
                "has_exe": True,
                "non_game": True,
                "args": meta.get("args"),
                "aliases": ["Browser", "App Quest", meta["name"]],
                "is_quest": False,
                "activity": False,
            })
            existing_ids.add(gid)

    return _sort_games_catalog(loaded_games)


ALL_GAMES = load_all_detectable_games()


def get_sync_state() -> Dict[str, any]:
    """Return copy of current background sync status."""
    return dict(_SYNC_STATE)


def _public_headers() -> Dict[str, str]:
    return {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/128.0.0.0 Safari/537.36",
        "Accept": "application/json",
    }


def sync_detectable_games_from_discord() -> Tuple[bool, int, str]:
    """Fetch latest live games, non-game apps, and embedded activities from Discord."""
    global ALL_GAMES
    with _SYNC_LOCK:
        _SYNC_STATE["status"] = "syncing"
        _SYNC_STATE["message"] = "Fetching latest games from Discord..."
        try:
            headers = _public_headers()
            old_ids = {str(g.get("id")) for g in ALL_GAMES}

            resp = requests.get(ENDPOINTS["detectable_games"], headers=headers, timeout=25)
            if resp.status_code != 200:
                msg = f"Discord API returned HTTP {resp.status_code}"
                _SYNC_STATE.update({"status": "error", "message": msg})
                return False, len(ALL_GAMES), msg

            data = resp.json()
            if not isinstance(data, list) or len(data) == 0:
                msg = "Received empty games list from Discord"
                _SYNC_STATE.update({"status": "error", "message": msg})
                return False, len(ALL_GAMES), msg

            non_games_data = []
            try:
                ng_resp = requests.get(ENDPOINTS["non_game_detectable"], headers=headers, timeout=10)
                if ng_resp.status_code == 200 and isinstance(ng_resp.json(), list):
                    non_games_data = ng_resp.json()
            except Exception:
                pass

            directory_apps = []
            try:
                for page in range(1, 4):
                    ad_resp = requests.get(
                        ENDPOINTS["app_directory_search"],
                        params={"category_id": 6, "page": page},
                        headers=headers,
                        timeout=10,
                    )
                    if ad_resp.status_code == 200:
                        for item in ad_resp.json().get("results", []):
                            app_d = item.get("data")
                            if isinstance(app_d, dict) and app_d.get("id"):
                                directory_apps.append(app_d)
            except Exception:
                pass

            by_id: Dict[str, Dict[str, any]] = {}

            for existing in ALL_GAMES:
                gid = str(existing.get("id", ""))
                if gid and (
                    existing.get("is_quest")
                    or existing.get("custom")
                    or existing.get("activity")
                    or existing.get("roblox")
                ):
                    by_id[gid] = dict(existing)

            for sg in KNOWN_SPECIAL_QUEST_GAMES:
                gid = str(sg["id"])
                entry = dict(sg)
                entry.setdefault("has_exe", True)
                entry.setdefault("exe_path", entry.get("exe", ""))
                by_id[gid] = entry

            for rg in KNOWN_ROBLOX_GAMES:
                rg_id = str(rg["id"])
                if rg_id in by_id:
                    by_id[rg_id]["roblox"] = True
                    by_id[rg_id].setdefault("parent_app_id", ROBLOX_APP_ID)
                    by_id[rg_id].setdefault("extra_exes", ["roblox.exe"])
                else:
                    by_id[rg_id] = dict(rg)

            non_game_ids = {str(ng.get("id", "")) for ng in non_games_data if ng.get("id")}
            for g in (data + non_games_data):
                gid = str(g.get("id", ""))
                name = (g.get("name") or "").strip()
                if not gid or not name:
                    continue

                exe_name, exe_path, has_exe = _extract_exe_info(g, name, gid)
                exe_args = _extract_exe_args(g)
                is_non_game = gid in non_game_ids
                aliases = list(g.get("aliases") or [])
                if is_non_game:
                    for tag_alias in ("App Quest", "Browser", name):
                        if tag_alias not in aliases:
                            aliases.append(tag_alias)

                if gid in by_id:
                    existing = by_id[gid]
                    if has_exe:
                        existing["exe"] = exe_name
                        existing["exe_path"] = exe_path
                        existing["has_exe"] = True
                    if exe_args:
                        existing["args"] = exe_args
                    if is_non_game:
                        existing["non_game"] = True
                    existing_aliases = set(existing.get("aliases", []))
                    for a in aliases:
                        if a and a not in existing_aliases:
                            existing.setdefault("aliases", []).append(a)
                else:
                    by_id[gid] = {
                        "name": name,
                        "id": gid,
                        "exe": exe_name,
                        "exe_path": exe_path,
                        "has_exe": has_exe,
                        "args": exe_args,
                        "non_game": is_non_game,
                        "aliases": aliases,
                        "is_quest": False,
                        "activity": False,
                    }

            for app_d in directory_apps:
                gid = str(app_d.get("id", ""))
                name = (app_d.get("name") or "").strip()
                if not gid or not name or not app_d.get("embedded_surfaces"):
                    continue

                tags = [str(t) for t in (app_d.get("tags") or []) if t]
                if gid in by_id:
                    by_id[gid]["activity"] = True
                    existing_aliases = set(by_id[gid].get("aliases", []))
                    for t in tags:
                        if t not in existing_aliases:
                            by_id[gid].setdefault("aliases", []).append(t)
                else:
                    exe_name, exe_path, has_exe = _extract_exe_info(app_d, name, gid)
                    by_id[gid] = {
                        "name": name,
                        "id": gid,
                        "exe": exe_name,
                        "exe_path": exe_path,
                        "has_exe": has_exe,
                        "aliases": tags,
                        "is_quest": False,
                        "activity": True,
                    }

            parsed = _sort_games_catalog(list(by_id.values()))
            new_count = sum(1 for g in parsed if str(g.get("id")) not in old_ids)

            _persist_catalog(parsed)
            ALL_GAMES.clear()
            ALL_GAMES.extend(parsed)

            extra = f" (+{new_count} new)" if new_count > 0 else " (up to date)"
            msg = f"Synced {len(parsed):,} latest games & activities{extra}."
            _SYNC_STATE.update({
                "status": "done",
                "last_sync_ts": time.time(),
                "count": len(parsed),
                "new_count": new_count,
                "message": msg,
            })
            logger.info(msg)
            return True, len(parsed), msg

        except Exception as e:
            err = f"Failed to sync detectable games: {str(e)}"
            _SYNC_STATE.update({"status": "error", "message": err})
            logger.error(err)
            return False, len(ALL_GAMES), err


def start_background_sync() -> threading.Thread:
    """Trigger non-blocking live game catalog sync on startup or demand."""
    t = threading.Thread(target=sync_detectable_games_from_discord, daemon=True)
    t.start()
    return t


def get_latest_games(limit: int = 300) -> List[Dict[str, any]]:
    """Return newest games & activities chronologically by Discord Snowflake ID descending."""
    ordered = sorted(
        ALL_GAMES,
        key=lambda g: (_snowflake_ts(str(g.get("id", ""))), 1 if g.get("has_exe") else 0),
        reverse=True,
    )
    return ordered[:limit]


def lookup_app_by_id(app_id: str, mark_quest: bool = False) -> Optional[Dict[str, any]]:
    """Fetch live metadata and executable info for any Discord Application ID."""
    gid = str(app_id).strip()
    if not gid.isdigit():
        return None

    app_data = None
    try:
        r_rpc = requests.get(ENDPOINTS["app_rpc"](gid), headers=_public_headers(), timeout=10)
        if r_rpc.status_code == 200 and isinstance(r_rpc.json(), dict):
            app_data = r_rpc.json()
    except Exception:
        pass

    if not app_data or not app_data.get("name"):
        return None

    app_name = app_data["name"].strip()
    exe_name, exe_path, has_exe = _extract_exe_info(app_data, app_name, gid)
    is_activity = bool(app_data.get("embedded_surfaces"))
    tags = [str(t) for t in (app_data.get("tags") or []) if t]

    for g in ALL_GAMES:
        if str(g.get("id")) == gid:
            g["name"] = app_name
            if has_exe or not g.get("has_exe"):
                g["exe"] = exe_name
                g["exe_path"] = exe_path
                g["has_exe"] = has_exe
            if is_activity:
                g["activity"] = True
            if mark_quest:
                g["is_quest"] = True
            existing_aliases = set(g.get("aliases", []))
            for t in tags:
                if t not in existing_aliases:
                    g.setdefault("aliases", []).append(t)
            return g

    new_game = {
        "name": app_name,
        "id": gid,
        "exe": exe_name,
        "exe_path": exe_path,
        "has_exe": has_exe,
        "aliases": tags or [app_name],
        "is_quest": mark_quest,
        "activity": is_activity,
        "custom": True,
    }
    ALL_GAMES.insert(0, new_game)
    _persist_catalog(ALL_GAMES)
    return new_game


def search_discord_live(query: str, limit: int = 25) -> List[Dict[str, any]]:
    """Search Discord's live Application Directory / RPC API for new games or App IDs."""
    q = query.strip()
    if not q:
        return []

    found: List[Dict[str, any]] = []
    seen_ids = set()

    id_match = re.search(r"\b(\d{16,20})\b", q)
    if id_match:
        app_entry = lookup_app_by_id(id_match.group(1), mark_quest=True)
        if app_entry:
            found.append(app_entry)
            seen_ids.add(str(app_entry["id"]))

    try:
        r = requests.get(
            ENDPOINTS["app_directory_search"],
            params={"query": q},
            headers=_public_headers(),
            timeout=10,
        )
        if r.status_code == 200:
            for item in r.json().get("results", []):
                app_d = item.get("data") or {}
                gid = str(app_d.get("id", ""))
                name = (app_d.get("name") or "").strip()
                if not gid or not name or gid in seen_ids:
                    continue

                exe_name, exe_path, has_exe = _extract_exe_info(app_d, name, gid)
                tags = [str(t) for t in (app_d.get("tags") or []) if t]
                is_activity = bool(app_d.get("embedded_surfaces"))

                existing = next((g for g in ALL_GAMES if str(g.get("id")) == gid), None)
                if existing:
                    if is_activity:
                        existing["activity"] = True
                    entry = existing
                else:
                    entry = {
                        "name": name,
                        "id": gid,
                        "exe": exe_name,
                        "exe_path": exe_path,
                        "has_exe": has_exe,
                        "aliases": tags,
                        "is_quest": False,
                        "activity": is_activity,
                        "custom": True,
                    }
                    ALL_GAMES.insert(0, entry)

                seen_ids.add(gid)
                found.append(entry)
                if len(found) >= limit:
                    break
    except Exception as e:
        logger.debug(f"Live Discord directory search failed: {e}")

    if found:
        _persist_catalog(ALL_GAMES)
    return found


def search_games(query: str, limit: int = 150) -> List[Dict[str, any]]:
    """Search within Discord-detectable games database with alias, ID, and multi-token support."""
    query = query.strip().lower()
    if not query:
        return ALL_GAMES[:limit]

    tokens = query.split()
    exact_matches = []
    prefix_matches = []
    substring_matches = []
    token_matches = []
    seen = set()

    for g in ALL_GAMES:
        g_name = g["name"].lower()
        g_exe = g["exe"].lower()
        g_id = str(g["id"])
        aliases = [a.lower() for a in g.get("aliases", [])]
        all_text = " ".join([g_name, g_exe, g_id] + aliases)

        key = (g_id, g_name)
        if key in seen:
            continue

        if query == g_name or query == g_id or query == g_exe or any(query == a for a in aliases):
            exact_matches.append(g)
            seen.add(key)
        elif g_name.startswith(query) or any(a.startswith(query) for a in aliases):
            prefix_matches.append(g)
            seen.add(key)
        elif query in all_text:
            substring_matches.append(g)
            seen.add(key)
        elif len(tokens) > 1 and all(t in all_text for t in tokens):
            token_matches.append(g)
            seen.add(key)

    return (exact_matches + prefix_matches + substring_matches + token_matches)[:limit]

