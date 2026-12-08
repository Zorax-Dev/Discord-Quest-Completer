"""
Unit and API tests for Quest Studio (modular tokenless architecture).
"""

import json
import os
import socket
import struct
import tempfile
import threading
import unittest
from unittest.mock import MagicMock, patch


class TestTokenlessConfig(unittest.TestCase):
    def test_public_endpoints_and_paths(self):
        from quest_studio import config

        self.assertIn("detectable_games", config.ENDPOINTS)
        self.assertIn("non_game_detectable", config.ENDPOINTS)
        self.assertIn("app_rpc", config.ENDPOINTS)
        self.assertIn("app_directory_search", config.ENDPOINTS)
        self.assertNotIn("quests", config.ENDPOINTS)
        self.assertNotIn("video_progress", config.ENDPOINTS)
        self.assertTrue(os.path.isdir(config.WEB_UI_DIR))
        self.assertTrue(os.path.isdir(config.ASSETS_DIR))
        self.assertTrue(os.path.isdir(config.BUNDLED_DATA_DIR))
        self.assertEqual(config.ROBLOX_APP_ID, "363445589247131668")

        sleeper_stub = os.path.join(config.ASSETS_DIR, "win_sleeper.exe")
        self.assertTrue(os.path.isfile(sleeper_stub))
        with open(sleeper_stub, "rb") as f:
            self.assertEqual(f.read(2), b"MZ")

        icon_file = os.path.join(config.ASSETS_DIR, "quest_studio.ico")
        self.assertTrue(os.path.isfile(icon_file))

        exe_path = os.path.join(config.PROJECT_ROOT, "QuestStudio.exe")
        self.assertTrue(os.path.isfile(exe_path))
        with open(exe_path, "rb") as f:
            self.assertEqual(f.read(2), b"MZ")


class TestCatalogAndRoblox(unittest.TestCase):
    def test_audibles_exoplanet_search(self):
        from quest_studio.catalog import search_games

        res_audible = search_games("audible")
        self.assertTrue(len(res_audible) > 0)
        self.assertEqual(res_audible[0]["id"], "1557799582732124221")
        self.assertEqual(res_audible[0]["exe"], "exoplanet.exe")

        res_multi = search_games("audibles exoplanet")
        self.assertTrue(len(res_multi) > 0)
        self.assertEqual(res_multi[0]["id"], "1557799582732124221")

    def test_untitled_boxing_game_and_roblox_presets(self):
        from quest_studio.catalog import ALL_GAMES, create_roblox_game_entry, search_games
        from quest_studio.config import ROBLOX_APP_ID

        res = search_games("untitled boxing game")
        self.assertTrue(len(res) > 0)
        ubg = next((g for g in res if g["id"] == "roblox:untitled_boxing_game"), None)
        self.assertIsNotNone(ubg)
        self.assertTrue(ubg["roblox"])
        self.assertEqual(ubg["parent_app_id"], ROBLOX_APP_ID)
        self.assertEqual(ubg["exe"], "robloxplayerbeta.exe")
        self.assertIn("roblox.exe", ubg["extra_exes"])

        custom_name = "Test Boxing Arena XYZ"
        try:
            e1 = create_roblox_game_entry(custom_name)
            e2 = create_roblox_game_entry(custom_name)
            self.assertEqual(e1["id"], e2["id"])
            self.assertEqual(e1["parent_app_id"], ROBLOX_APP_ID)
            self.assertEqual(e1["activity_details"], f"Playing {custom_name}")
        finally:
            ALL_GAMES[:] = [g for g in ALL_GAMES if g.get("name") != custom_name]

    def test_newest_games_sorted_first(self):
        from quest_studio.catalog import _sort_games_catalog

        sample = [
            {"id": "356875221078245376", "name": "Old Game 2017", "exe": "old.exe", "has_exe": True, "is_quest": False},
            {"id": "1578622537145782352", "name": "No Exe 2026", "exe": "noexe.exe", "has_exe": False, "is_quest": False},
            {"id": "1569789408557932614", "name": "New Game 2026", "exe": "new.exe", "has_exe": True, "is_quest": False},
            {"id": "1400000000000000000", "name": "Active Quest", "exe": "quest.exe", "has_exe": True, "is_quest": True},
        ]
        ordered = _sort_games_catalog(sample)
        self.assertEqual([g["name"] for g in ordered], [
            "Active Quest",
            "New Game 2026",
            "Old Game 2017",
            "No Exe 2026",
        ])

    @patch("quest_studio.catalog._persist_catalog")
    @patch("requests.get")
    def test_multi_source_sync_and_live_lookup(self, mock_get, _mock_persist):
        from quest_studio.catalog import ALL_GAMES, lookup_app_by_id, sync_detectable_games_from_discord

        backup = list(ALL_GAMES)
        try:
            def side_effect(url, **kwargs):
                resp = MagicMock()
                resp.status_code = 200
                if "non-games/detectable" in url:
                    resp.json.return_value = [
                        {"id": "1461077510887309650", "name": "Opera GX", "executables": [{"os": "win32", "name": "opera.exe", "is_launcher": False}]}
                    ]
                elif "applications/detectable" in url:
                    resp.json.return_value = [
                        {"id": "1590000000000000001", "name": "Future Quest Game", "executables": [{"os": "win32", "name": "future/game.exe", "is_launcher": False}], "aliases": ["FQG"]}
                    ]
                elif "application-directory/search" in url:
                    resp.json.return_value = {
                        "results": [{"type": 1, "data": {"id": "1590000000000000002", "name": "Future Activity", "embedded_surfaces": [0], "tags": ["promo"]}}]
                    }
                elif "/rpc" in url:
                    resp.json.return_value = {
                        "id": "1590000000000000003",
                        "name": "RPC Direct Game",
                        "executables": [{"os": "win32", "name": "rpcgame.exe", "is_launcher": False}],
                        "embedded_surfaces": [],
                        "tags": ["new"],
                    }
                else:
                    resp.json.return_value = {}
                return resp

            mock_get.side_effect = side_effect
            ok, _, _ = sync_detectable_games_from_discord()
            self.assertTrue(ok)
            ids = {g["id"]: g for g in ALL_GAMES}
            self.assertIn("1590000000000000001", ids)
            self.assertIn("roblox:untitled_boxing_game", ids)
            self.assertEqual(ids["1590000000000000001"]["exe"], "game.exe")
            self.assertEqual(ids["1590000000000000001"]["exe_path"], "future/game.exe")

            found = lookup_app_by_id("1590000000000000003", mark_quest=True)
            self.assertIsNotNone(found)
            self.assertEqual(found["exe"], "rpcgame.exe")
            self.assertTrue(found["is_quest"])
        finally:
            ALL_GAMES[:] = backup


class TestDiscordLocalIPCAndProcessMgr(unittest.TestCase):
    def test_ipc_frame_and_mock_socket_handshake(self):
        from quest_studio.config import ROBLOX_APP_ID
        from quest_studio.process_manager import DiscordLocalIPC

        if not hasattr(socket, "AF_UNIX"):
            return

        with tempfile.TemporaryDirectory() as tmpd:
            sock_path = os.path.join(tmpd, "discord-ipc-0")
            received = []
            ready = threading.Event()

            srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            srv.bind(sock_path)
            srv.listen(1)

            def server_thread():
                ready.set()
                conn, _ = srv.accept()
                try:
                    for _ in range(2):
                        hdr = conn.recv(8)
                        if len(hdr) < 8:
                            break
                        op, ln = struct.unpack("<II", hdr)
                        body = conn.recv(ln).decode("utf-8")
                        received.append((op, json.loads(body)))
                        conn.sendall(DiscordLocalIPC.encode_frame(op, {"evt": "READY"}))
                finally:
                    conn.close()
                    srv.close()

            t = threading.Thread(target=server_thread, daemon=True)
            t.start()
            ready.wait(timeout=1.0)

            with patch.object(DiscordLocalIPC, "find_socket_paths", return_value=[sock_path]):
                client_sock, ok = DiscordLocalIPC.connect_and_set_activity(
                    client_id=ROBLOX_APP_ID,
                    pid=4242,
                    details="Playing Untitled Boxing Game",
                    state_text="Roblox",
                )
                self.assertTrue(ok)
                self.assertIsNotNone(client_sock)
                DiscordLocalIPC.clear_and_close(client_sock, pid=None)

            t.join(timeout=1.0)
            self.assertEqual(len(received), 2)
            self.assertEqual(received[0][0], 0)
            self.assertEqual(received[0][1]["client_id"], ROBLOX_APP_ID)
            self.assertEqual(received[1][0], 1)
            self.assertEqual(received[1][1]["cmd"], "SET_ACTIVITY")
            self.assertEqual(received[1][1]["args"]["activity"]["details"], "Playing Untitled Boxing Game")

        with patch.object(DiscordLocalIPC, "find_socket_paths", return_value=[]):
            sock, ok = DiscordLocalIPC.connect_and_set_activity(ROBLOX_APP_ID, 123, "Playing Untitled Boxing Game")
            self.assertIsNone(sock)
            self.assertFalse(ok)

    def test_windows_named_pipe_ipc_and_sleeper(self):
        import ctypes
        from types import SimpleNamespace
        from quest_studio import catalog
        from quest_studio.config import ROBLOX_APP_ID
        from quest_studio.process_manager import ContinuousGameManager, DiscordLocalIPC, _WinNamedPipeTransport

        written_frames = []
        reply_frame = DiscordLocalIPC.encode_frame(0, {"evt": "READY"})

        class FakeKernel32:
            def WaitNamedPipeW(self, path, _ms):
                return 1 if path.endswith("discord-ipc-0") else 0

            def CreateFileW(self, *_args):
                return 777

            def WriteFile(self, _h, data, length, written_ptr, _ov):
                written_frames.append(bytes(data))
                ctypes.cast(written_ptr, ctypes.POINTER(ctypes.c_ulong)).contents.value = length
                return 1

            def PeekNamedPipe(self, _h, _b, _bs, _br, avail_ptr, _bl):
                ctypes.cast(avail_ptr, ctypes.POINTER(ctypes.c_ulong)).contents.value = len(reply_frame)
                return 1

            def ReadFile(self, _h, buf, to_read, read_ptr, _ov):
                chunk = reply_frame[:to_read]
                buf.raw = chunk + b"\x00" * max(0, len(buf) - len(chunk))
                ctypes.cast(read_ptr, ctypes.POINTER(ctypes.c_ulong)).contents.value = len(chunk)
                return 1

            def CloseHandle(self, _h):
                return 1

        fake_windll = SimpleNamespace(kernel32=FakeKernel32())
        with patch("os.name", "nt"), patch.object(ctypes, "windll", fake_windll, create=True):
            pipes = DiscordLocalIPC.find_socket_paths()
            self.assertEqual(pipes, [r"\\.\pipe\discord-ipc-0"])
            conn, ok = DiscordLocalIPC.connect_and_set_activity(
                client_id=ROBLOX_APP_ID,
                pid=999,
                details="Playing Untitled Boxing Game",
                state_text="Roblox",
            )
            self.assertTrue(ok)
            self.assertIsInstance(conn, _WinNamedPipeTransport)
            DiscordLocalIPC.clear_and_close(conn, pid=999)
            self.assertGreaterEqual(len(written_frames), 2)

            with patch("socket.create_connection", side_effect=OSError("closed")):
                self.assertTrue(catalog.is_discord_client_open())

        # Test Windows PE sleeper stub copy & System32 cmd.exe fallback
        with tempfile.TemporaryDirectory() as tmpd:
            with patch("os.name", "nt"), patch("shutil.copy2") as mock_copy, patch("subprocess.Popen") as mock_popen:
                mock_popen.return_value = MagicMock(pid=1234)
                ContinuousGameManager._spawn_sleeper(tmpd, "robloxplayerbeta", args="--flag")
                copied_src, copied_dst = mock_copy.call_args[0]
                self.assertTrue(copied_src.lower().endswith("win_sleeper.exe"))
                self.assertTrue(copied_dst.lower().endswith("robloxplayerbeta.exe"))
                cmd_passed = mock_popen.call_args[0][0]
                self.assertEqual(cmd_passed[0], copied_dst)
                self.assertIn("--flag", cmd_passed)

                # When win_sleeper.exe is unavailable and Python copy fails -> cmd.exe fallback
                with patch("os.path.isfile", return_value=False):
                    mock_copy.side_effect = [PermissionError("WindowsApps blocked"), None]
                    ContinuousGameManager._spawn_sleeper(tmpd, "firefox.exe")
                    self.assertIn("cmd.exe", mock_copy.call_args[0][0].lower())

    @patch("quest_studio.process_manager.DiscordLocalIPC.connect_and_set_activity", return_value=(None, False))
    def test_process_lifecycle_and_roblox_spawn(self, _mock_ipc):
        from quest_studio.config import ROBLOX_APP_ID
        from quest_studio.process_manager import ContinuousGameManager

        mgr = ContinuousGameManager()
        safe = mgr._sanitize_rel_exe_path("game.exe", "../../weird/folder/game.exe")
        self.assertFalse(safe.startswith("/"))
        self.assertNotIn("..", safe)
        self.assertEqual(safe, os.path.join("weird", "folder", "game.exe"))

        ok, msg = mgr.start_game("1491208267928703226", "Firefox", "firefox.exe", spawn_linux_alias=True)
        try:
            self.assertTrue(ok)
            self.assertTrue(mgr.is_running("1491208267928703226"))
            self.assertIn("firefox.exe", msg)
        finally:
            mgr.stop_game("1491208267928703226")

        ok_rb, _ = mgr.start_game(
            app_id="roblox:untitled_boxing_game",
            name="Untitled Boxing Game",
            exe_name="robloxplayerbeta.exe",
            extra_exes=["roblox.exe"],
            roblox=True,
            activity_details="Playing Untitled Boxing Game",
            ipc_app_id=ROBLOX_APP_ID,
        )
        try:
            self.assertTrue(ok_rb)
            item = mgr.running_processes["roblox:untitled_boxing_game"]
            self.assertGreaterEqual(len(item["procs"]), 2)
            self.assertTrue(item["roblox"])

            # Simulate unexpected child exit -> must stay running / auto-respawn until stop_game
            old_pid = item["proc"].pid
            item["proc"].kill()
            item["proc"].wait(timeout=2)
            running = mgr.get_running_games()
            rb = next((r for r in running if r["key"] == "roblox:untitled_boxing_game"), None)
            self.assertIsNotNone(rb)
            self.assertNotEqual(rb["pid"], old_pid)
        finally:
            mgr.stop_game("roblox:untitled_boxing_game")


class TestWebServerTokenlessAPI(unittest.TestCase):
    @patch("quest_studio.process_manager.DiscordLocalIPC.connect_and_set_activity", return_value=(None, False))
    def test_clean_routes_and_roblox_endpoint(self, _mock_ipc):
        from quest_studio import web_server

        paths = {route.path for route in web_server.app.routes}
        for removed in (
            "/api/token/connect",
            "/api/token/disconnect",
            "/api/quests",
            "/api/quests/solve",
            "/api/quests/solve-video",
            "/api/quests/claim-all",
            "/api/quests/job",
            "/api/sessions",
            "/api/games/pause",
            "/api/games/resume",
        ):
            self.assertNotIn(removed, paths)

        orig_settings = dict(web_server.state.settings)
        try:
            for theme_name in ("stone-heart", "harmonious", "ink"):
                res = web_server.update_settings(web_server.SettingsReq(theme=theme_name))
                self.assertEqual(res["theme"], theme_name)

            st = web_server.get_state()
            self.assertIn("counts", st)
            self.assertIn("roblox", st["counts"])
            self.assertNotIn("token_connected", st)

            rblx = web_server.list_games(filter="roblox", q="", limit=20)
            self.assertTrue(any("Untitled Boxing Game" in g["name"] for g in rblx["games"]))

            apps = web_server.list_games(filter="apps", q="", limit=20)
            self.assertTrue(any(g["name"] == "Firefox" for g in apps["games"]))

            rb_start = web_server.start_roblox_experience(web_server.RobloxStartReq(name="Untitled Boxing Game"))
            self.assertTrue(rb_start["ok"])
            self.assertTrue(any(r["name"] == "Untitled Boxing Game" for r in rb_start["running_games"]))

            web_server.stop_game_route(web_server.KeyReq(key="roblox:untitled_boxing_game"))

            html_path = os.path.join(web_server.WEB_UI_DIR, "index.html")
            with open(html_path, "r", encoding="utf-8") as f:
                html = f.read().lower()
            self.assertIn("untitled boxing", html)
            self.assertNotIn("token-input", html)
            self.assertNotIn("complete videos", html)
            self.assertNotIn("quest timer", html)
            self.assertNotIn("card-tracker", html)

            # Verify GUI-only main entrypoint, Windows dark chrome & viewport sizing
            import main as gui_main
            self.assertEqual(gui_main.APP_WIDTH, 1129)
            self.assertEqual(gui_main.APP_HEIGHT, 801)
            with patch.object(gui_main.sys, "platform", "win32"):
                win_runners = [fn.__name__ for fn in gui_main.select_gui_runner()]
                self.assertEqual(win_runners, ["_run_pywebview_window", "_run_browser_app_window"])
                # Verify WebView2 failure cleanly falls back (returns False) instead of crashing
                with patch.dict("sys.modules", {"webview": MagicMock(create_window=MagicMock(side_effect=RuntimeError("WebView2 missing")))}):
                    self.assertFalse(gui_main._run_pywebview_window("http://127.0.0.1:1/", MagicMock()))
            with patch.object(gui_main.sys, "platform", "linux"):
                lin_runners = [fn.__name__ for fn in gui_main.select_gui_runner()]
                self.assertEqual(lin_runners[0], "_run_gtk_window")
            with self.assertRaises(ImportError):
                import quest_studio.cli_ui  # noqa: F401
        finally:
            web_server.game_mgr.stop_all()
            web_server.state.settings = orig_settings
            web_server.state.save_settings()


if __name__ == "__main__":
    unittest.main()

