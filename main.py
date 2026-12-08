#!/usr/bin/env python3
"""
Quest Studio — Cross-Platform Desktop GUI Application (Linux & Windows).
Runs the local FastAPI backend in-process and opens Quest Studio in a fixed
1129x801 dark-themed desktop window via GTK3+WebKit2 (Linux), WebView2 via
pywebview (Windows), or Microsoft Edge / Chrome standalone --app window fallback.
"""

import ctypes
import multiprocessing
import os
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import webbrowser
from typing import Optional, Tuple

import uvicorn

from quest_studio.config import ASSETS_DIR, DATA_DIR
from quest_studio.web_server import app as fastapi_app, game_mgr, initialize_backend

APP_WIDTH = 1129
APP_HEIGHT = 801
APP_TITLE = "Quest Studio"


def _ensure_stdio():
    """Ensure stdout/stderr are non-None under console=False frozen Windows builds."""
    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w", encoding="utf-8")
    if sys.stderr is None:
        sys.stderr = open(os.devnull, "w", encoding="utf-8")


def _enable_windows_dpi_awareness():
    """Enable per-monitor DPI awareness on Windows so UI renders crisp 1:1."""
    if os.name != "nt":
        return
    try:
        shcore = getattr(ctypes, "windll", None) and ctypes.windll.shcore
        if shcore:
            shcore.SetProcessDpiAwareness(2)
            return
    except Exception:
        pass
    try:
        user32 = getattr(ctypes, "windll", None) and ctypes.windll.user32
        if user32:
            user32.SetProcessDPIAware()
    except Exception:
        pass


def _win32_outer_dimensions(client_w: int, client_h: int) -> Tuple[int, int]:
    """Convert desired client area (1129x801) to outer Win32 window frame size."""
    if os.name != "nt":
        return client_w, client_h
    try:
        user32 = getattr(ctypes, "windll", None) and ctypes.windll.user32
        if user32:
            class _RECT(ctypes.Structure):
                _fields_ = [
                    ("left", ctypes.c_long),
                    ("top", ctypes.c_long),
                    ("right", ctypes.c_long),
                    ("bottom", ctypes.c_long),
                ]

            rect = _RECT(0, 0, client_w, client_h)
            ws_fixed = 0x00CA0000  # WS_OVERLAPPED | WS_CAPTION | WS_SYSMENU | WS_MINIMIZEBOX
            if user32.AdjustWindowRectEx(ctypes.byref(rect), ws_fixed, False, 0):
                return int(rect.right - rect.left), int(rect.bottom - rect.top)
    except Exception:
        pass
    return client_w + 16, client_h + 39


def _apply_windows_dark_chrome(title: str = APP_TITLE):
    """Apply dark titlebar & caption color on Windows 10/11 via DWM attributes."""
    if os.name != "nt":
        return
    try:
        user32 = ctypes.windll.user32
        dwmapi = ctypes.windll.dwmapi
    except Exception:
        return

    hwnd = 0
    for _ in range(25):
        hwnd = user32.FindWindowW(None, title)
        if hwnd:
            break
        time.sleep(0.08)
    if not hwnd:
        return

    dark = ctypes.c_int(1)
    for attr in (20, 19):  # DWMWA_USE_IMMERSIVE_DARK_MODE (Win11 / Win10)
        try:
            dwmapi.DwmSetWindowAttribute(hwnd, attr, ctypes.byref(dark), ctypes.sizeof(dark))
        except Exception:
            pass

    # COLORREF is 0x00BBGGRR -> #191715 caption, #2B2A26 border
    caption_color = ctypes.c_uint32(0x00151719)
    border_color = ctypes.c_uint32(0x00262A2B)
    for attr, val in ((35, caption_color), (34, border_color)):
        try:
            dwmapi.DwmSetWindowAttribute(hwnd, attr, ctypes.byref(val), ctypes.sizeof(val))
        except Exception:
            pass


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _wait_for_server(port: int, timeout: float = 6.0) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.2):
                return True
        except Exception:
            time.sleep(0.08)
    return False


def _run_gtk_window(url: str, server: uvicorn.Server) -> bool:
    """Launch fixed 1129x801 floating window via GTK 3 + WebKit2 (Linux)."""
    try:
        import gi

        gi.require_version("Gtk", "3.0")
        gi.require_version("Gdk", "3.0")
        gi.require_version("WebKit2", "4.1")
        from gi.repository import Gdk, GLib, Gtk, WebKit2
    except Exception:
        return False

    class QuestStudioWindow(Gtk.Window):
        def __init__(self):
            super().__init__(title=APP_TITLE)
            self.set_default_size(APP_WIDTH, APP_HEIGHT)
            self.set_size_request(APP_WIDTH, APP_HEIGHT)
            self.set_resizable(False)

            icon_path = os.path.join(ASSETS_DIR, "quest_studio.ico")
            if os.path.isfile(icon_path):
                try:
                    self.set_icon_from_file(icon_path)
                except Exception:
                    pass

            geom = Gdk.Geometry()
            geom.min_width = APP_WIDTH
            geom.max_width = APP_WIDTH
            geom.base_width = APP_WIDTH
            geom.min_height = APP_HEIGHT
            geom.max_height = APP_HEIGHT
            geom.base_height = APP_HEIGHT
            self.set_geometry_hints(
                None,
                geom,
                Gdk.WindowHints.MIN_SIZE | Gdk.WindowHints.MAX_SIZE | Gdk.WindowHints.BASE_SIZE,
            )
            self.set_position(Gtk.WindowPosition.CENTER)
            self.connect("destroy", self.on_destroy)

            rgba = Gdk.RGBA()
            rgba.parse("#191715")

            webview = WebKit2.WebView()
            webview.set_size_request(APP_WIDTH, APP_HEIGHT)
            settings = webview.get_settings()
            settings.set_enable_javascript(True)
            settings.set_javascript_can_access_clipboard(True)
            webview.set_background_color(rgba)
            webview.load_uri(url)
            self.add(webview)

        def on_destroy(self, _widget):
            game_mgr.stop_all()
            Gtk.main_quit()

    def _handle_sig(_sig, _frame):
        game_mgr.stop_all()
        server.should_exit = True
        Gtk.main_quit()

    signal.signal(signal.SIGINT, _handle_sig)
    if hasattr(signal, "SIGTERM"):
        signal.signal(signal.SIGTERM, _handle_sig)

    GLib.set_prgname("quest-studio")
    GLib.set_application_name(APP_TITLE)
    win = QuestStudioWindow()
    win.show_all()
    Gtk.main()
    return True


def _run_pywebview_window(url: str, _server: uvicorn.Server) -> bool:
    """Launch fixed 1129x801 dark native window via pywebview (Edge WebView2 on Windows)."""
    try:
        import webview

        _enable_windows_dpi_awareness()
        win_w, win_h = _win32_outer_dimensions(APP_WIDTH, APP_HEIGHT)
        storage_dir = os.path.join(DATA_DIR, "webview_cache")
        os.makedirs(storage_dir, exist_ok=True)

        win = webview.create_window(
            APP_TITLE,
            url,
            width=win_w,
            height=win_h,
            resizable=False,
            background_color="#191715",
        )
        win.events.closed += lambda: game_mgr.stop_all()
        if os.name == "nt":
            win.events.shown += lambda: threading.Thread(
                target=_apply_windows_dark_chrome, args=(APP_TITLE,), daemon=True
            ).start()

        start_kwargs = {
            "private_mode": False,
            "storage_path": storage_dir,
        }
        if os.name == "nt":
            start_kwargs["gui"] = "edgechromium"
        webview.start(**start_kwargs)
        return True
    except Exception:
        return False


def _find_chromium_app_browser() -> Optional[str]:
    """Locate Microsoft Edge, Chrome, Brave, or Chromium executable for app-mode window."""
    if os.name == "nt":
        candidates = [
            os.path.join(os.environ.get("ProgramFiles(x86)", ""), "Microsoft", "Edge", "Application", "msedge.exe"),
            os.path.join(os.environ.get("ProgramFiles", ""), "Microsoft", "Edge", "Application", "msedge.exe"),
            os.path.join(os.environ.get("ProgramFiles", ""), "Google", "Chrome", "Application", "chrome.exe"),
            os.path.join(os.environ.get("ProgramFiles(x86)", ""), "Google", "Chrome", "Application", "chrome.exe"),
            os.path.join(os.environ.get("LocalAppData", ""), "Google", "Chrome", "Application", "chrome.exe"),
        ]
        for path in candidates:
            if path and os.path.isfile(path):
                return path
        for name in ("msedge.exe", "chrome.exe", "brave.exe"):
            found = shutil.which(name)
            if found:
                return found
    else:
        for name in ("microsoft-edge", "google-chrome", "chromium", "chromium-browser", "brave-browser"):
            found = shutil.which(name)
            if found:
                return found
    return None


def _run_browser_app_window(url: str, server: uvicorn.Server) -> bool:
    """Zero-dependency desktop fallback via Edge/Chrome --app mode or default browser."""
    _enable_windows_dpi_awareness()
    win_w, win_h = _win32_outer_dimensions(APP_WIDTH, APP_HEIGHT)
    browser = _find_chromium_app_browser()
    if browser:
        profile_dir = tempfile.mkdtemp(prefix="quest_studio_ui_")
        try:
            proc = subprocess.Popen(
                [
                    browser,
                    f"--app={url}",
                    f"--window-size={win_w},{win_h}",
                    f"--user-data-dir={profile_dir}",
                    "--force-dark-mode",
                    "--disable-features=msEdgeStartupBoost",
                    "--no-first-run",
                    "--no-default-browser-check",
                ],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            if os.name == "nt":
                threading.Thread(target=_apply_windows_dark_chrome, args=(APP_TITLE,), daemon=True).start()
            while proc.poll() is None and not server.should_exit:
                time.sleep(0.25)
            return True
        except Exception:
            pass
        finally:
            shutil.rmtree(profile_dir, ignore_errors=True)

    webbrowser.open(url)
    try:
        while not server.should_exit:
            time.sleep(0.5)
    except KeyboardInterrupt:
        pass
    return True


def select_gui_runner():
    """Choose best native GUI backend for current OS & installed packages."""
    if sys.platform != "win32":
        for runner in (_run_gtk_window, _run_pywebview_window, _run_browser_app_window):
            yield runner
    else:
        for runner in (_run_pywebview_window, _run_browser_app_window):
            yield runner


def main():
    _ensure_stdio()
    multiprocessing.freeze_support()
    _enable_windows_dpi_awareness()
    initialize_backend()
    port = _find_free_port()

    config = uvicorn.Config(
        fastapi_app,
        host="127.0.0.1",
        port=port,
        log_level="warning",
        log_config=None,
    )
    server = uvicorn.Server(config)

    t = threading.Thread(target=server.run, daemon=True)
    t.start()
    _wait_for_server(port)

    url = f"http://127.0.0.1:{port}/"

    def _cleanup(_sig=None, _frame=None):
        game_mgr.stop_all()
        server.should_exit = True

    signal.signal(signal.SIGINT, _cleanup)
    if hasattr(signal, "SIGTERM"):
        signal.signal(signal.SIGTERM, _cleanup)

    try:
        for runner in select_gui_runner():
            if runner(url, server):
                break
    finally:
        server.should_exit = True
        game_mgr.stop_all()


if __name__ == "__main__":
    main()
