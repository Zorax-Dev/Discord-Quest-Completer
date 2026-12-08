"""
Cross-platform local process emulation and Discord Desktop IPC Rich Presence manager.
Supports both Linux/POSIX (Unix domain sockets + extensionless/EXE sleepers)
and Windows (Named Pipes \\\\.\\pipe\\discord-ipc-0..9 + native PE sleepers).
"""

import ctypes
import json
import os
import shlex
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import time
import uuid
from typing import Any, Dict, List, Optional, Tuple

from quest_studio.config import ASSETS_DIR, ROBLOX_APP_ID


class _WinNamedPipeTransport:
    """Minimal socket-like wrapper over a Windows Discord IPC Named Pipe."""

    _GENERIC_READ = 0x80000000
    _GENERIC_WRITE = 0x40000000
    _OPEN_EXISTING = 3
    _INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value

    def __init__(self, pipe_path: str, timeout: float = 0.45):
        self._timeout = timeout
        self._k32 = ctypes.windll.kernel32
        if not self._k32.WaitNamedPipeW(pipe_path, max(50, int(timeout * 1000))):
            raise OSError(f"Named pipe unavailable: {pipe_path}")
        handle = self._k32.CreateFileW(
            pipe_path,
            self._GENERIC_READ | self._GENERIC_WRITE,
            0,
            None,
            self._OPEN_EXISTING,
            0,
            None,
        )
        if handle == self._INVALID_HANDLE_VALUE or not handle:
            raise ctypes.WinError()
        self._handle = handle

    def settimeout(self, timeout: float):
        self._timeout = timeout

    def sendall(self, data: bytes):
        written = ctypes.c_ulong(0)
        offset = 0
        while offset < len(data):
            chunk = data[offset:]
            ok = self._k32.WriteFile(self._handle, chunk, len(chunk), ctypes.byref(written), None)
            if not ok or written.value == 0:
                raise ctypes.WinError()
            offset += written.value

    def recv(self, bufsize: int) -> bytes:
        avail = ctypes.c_ulong(0)
        deadline = time.monotonic() + self._timeout
        while True:
            ok = self._k32.PeekNamedPipe(self._handle, None, 0, None, ctypes.byref(avail), None)
            if not ok:
                raise ctypes.WinError()
            if avail.value > 0:
                break
            if time.monotonic() >= deadline:
                raise socket.timeout("Named pipe read timed out")
            time.sleep(0.01)

        to_read = min(bufsize, avail.value)
        buf = ctypes.create_string_buffer(to_read)
        read_bytes = ctypes.c_ulong(0)
        ok = self._k32.ReadFile(self._handle, buf, to_read, ctypes.byref(read_bytes), None)
        if not ok:
            raise ctypes.WinError()
        return buf.raw[:read_bytes.value]

    def close(self):
        if getattr(self, "_handle", None) is not None:
            try:
                self._k32.CloseHandle(self._handle)
            except Exception:
                pass
            self._handle = None


class DiscordLocalIPC:
    """
    Lightweight local Discord Desktop IPC client:
    - POSIX: Unix domain sockets ($XDG_RUNTIME_DIR / /run/user/<uid> / /tmp / Flatpak / Snap)
    - Windows: Named Pipes (\\\\.\\pipe\\discord-ipc-0..9)
    """

    @staticmethod
    def find_socket_paths() -> List[str]:
        if os.name == "nt":
            pipes: List[str] = []
            k32 = getattr(ctypes, "windll", None) and ctypes.windll.kernel32
            for idx in range(10):
                p = rf"\\.\pipe\discord-ipc-{idx}"
                if k32:
                    try:
                        if k32.WaitNamedPipeW(p, 1):
                            pipes.append(p)
                            continue
                    except Exception:
                        pass
                if os.path.exists(p):
                    pipes.append(p)
            return pipes

        candidates: List[str] = []
        bases: List[str] = []
        xdg = os.environ.get("XDG_RUNTIME_DIR")
        if xdg:
            bases.append(xdg)
        if hasattr(os, "getuid"):
            bases.append(f"/run/user/{os.getuid()}")
        bases.append("/tmp")

        seen_dirs = set()
        for base in bases:
            if not base:
                continue
            for sub in ("", "app/com.discordapp.Discord", "snap.discord", ".flatpak/com.discordapp.Discord/xdg-run"):
                d = os.path.join(base, sub) if sub else base
                if d in seen_dirs:
                    continue
                seen_dirs.add(d)
                for idx in range(10):
                    p = os.path.join(d, f"discord-ipc-{idx}")
                    if os.path.exists(p):
                        candidates.append(p)
        return candidates

    @staticmethod
    def encode_frame(opcode: int, payload: dict) -> bytes:
        data = json.dumps(payload, separators=(",", ":")).encode("utf-8")
        return struct.pack("<II", opcode, len(data)) + data

    @staticmethod
    def _send_and_drain(conn: Any, opcode: int, payload: dict):
        conn.sendall(DiscordLocalIPC.encode_frame(opcode, payload))
        try:
            hdr = conn.recv(8)
            if len(hdr) == 8:
                _, length = struct.unpack("<II", hdr)
                if 0 < length <= 65536:
                    conn.recv(length)
        except socket.timeout:
            pass

    @staticmethod
    def _open_transport(path: str, timeout: float = 0.45) -> Any:
        if os.name == "nt" or path.startswith(r"\\.\pipe"):
            return _WinNamedPipeTransport(path, timeout=timeout)
        if not hasattr(socket, "AF_UNIX"):
            raise OSError("Unix domain sockets not supported on this platform")
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        sock.settimeout(timeout)
        sock.connect(path)
        return sock

    @classmethod
    def connect_and_set_activity(
        cls,
        client_id: str,
        pid: int,
        details: str,
        state_text: str = "In Game",
        start_ts: Optional[int] = None,
    ) -> Tuple[Optional[Any], bool]:
        """Attempt to bind local Discord IPC and publish SET_ACTIVITY Rich Presence."""
        for sock_path in cls.find_socket_paths():
            conn: Optional[Any] = None
            try:
                conn = cls._open_transport(sock_path, timeout=0.45)
                cls._send_and_drain(conn, 0, {"v": 1, "client_id": str(client_id)})
                cls._send_and_drain(
                    conn,
                    1,
                    {
                        "cmd": "SET_ACTIVITY",
                        "args": {
                            "pid": int(pid),
                            "activity": {
                                "details": details,
                                "state": state_text,
                                "timestamps": {"start": int(start_ts or time.time())},
                            },
                        },
                        "nonce": str(uuid.uuid4()),
                    },
                )
                return conn, True
            except Exception:
                if conn:
                    try:
                        conn.close()
                    except Exception:
                        pass
        return None, False

    @classmethod
    def clear_and_close(cls, conn: Optional[Any], pid: Optional[int] = None):
        """Clear active RPC activity and close local IPC transport safely."""
        if not conn:
            return
        try:
            if pid:
                conn.settimeout(0.25)
                cls._send_and_drain(
                    conn,
                    1,
                    {
                        "cmd": "SET_ACTIVITY",
                        "args": {"pid": int(pid), "activity": None},
                        "nonce": str(uuid.uuid4()),
                    },
                )
        except Exception:
            pass
        finally:
            try:
                conn.close()
            except Exception:
                pass


class ContinuousGameManager:
    """
    Manages background dummy game/app/Roblox processes that run continuously
    until explicitly stopped across both Linux and Windows.
    """

    _instance = None

    def __new__(cls):
        if cls._instance is None:
            cls._instance = super(ContinuousGameManager, cls).__new__(cls)
            cls._instance.running_processes: Dict[str, dict] = {}
        return cls._instance

    @staticmethod
    def _sanitize_rel_exe_path(exe_name: str, exe_path: Optional[str] = None) -> str:
        """Sanitize relative executable path so it never escapes temp_dir."""
        raw = (exe_path or exe_name or "game.exe").replace("\\", "/")
        parts = [p.strip() for p in raw.split("/") if p.strip() and p.strip() not in (".", "..")]
        if not parts:
            base = os.path.basename(exe_name or "game.exe")
            parts = [base if base and base not in (".", "..") else "game.exe"]
        return os.path.join(*parts)

    @staticmethod
    def _parse_extra_args(args: Optional[str]) -> List[str]:
        if not args:
            return []
        try:
            return shlex.split(args)
        except Exception:
            return args.split()

    @classmethod
    def _spawn_windows_sleeper(
        cls,
        dummy_path: str,
        args: Optional[str] = None,
    ) -> subprocess.Popen:
        """
        Windows requires real Win32 PE binaries rather than shebang scripts.
        1) Prefer bundled standalone win_sleeper.exe (2 KB kernel32.Sleep loop).
        2) Else (when unfrozen) copy pythonw.exe/python.exe with base DLL PATH + PYTHONHOME.
        3) Else fall back cleanly to System32 cmd.exe headless loop.
        """
        extra_args = cls._parse_extra_args(args)
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)

        sleeper_stub = os.path.join(ASSETS_DIR, "win_sleeper.exe")
        if os.path.isfile(sleeper_stub):
            shutil.copy2(sleeper_stub, dummy_path)
            return subprocess.Popen(
                [dummy_path] + extra_args,
                cwd=os.path.dirname(dummy_path),
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=creationflags,
            )

        if not getattr(sys, "frozen", False):
            base_exe = getattr(sys, "_base_executable", None) or sys.executable
            base_dir = os.path.dirname(os.path.abspath(base_exe))
            pythonw = os.path.join(base_dir, "pythonw.exe")
            src_python = pythonw if os.path.isfile(pythonw) else base_exe

            try:
                shutil.copy2(src_python, dummy_path)
                env = os.environ.copy()
                dll_dirs = [
                    d for d in (base_dir, sys.base_prefix, os.path.dirname(sys.executable))
                    if d and os.path.isdir(d)
                ]
                old_path = env.get("PATH", "")
                env["PATH"] = os.pathsep.join(dll_dirs + ([old_path] if old_path else []))
                if sys.base_prefix and os.path.isdir(sys.base_prefix):
                    env["PYTHONHOME"] = sys.base_prefix

                cmd = [dummy_path, "-c", "import time\nwhile True:\n    time.sleep(3600)"] + extra_args
                return subprocess.Popen(
                    cmd,
                    cwd=os.path.dirname(dummy_path),
                    env=env,
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    creationflags=creationflags,
                )
            except Exception:
                pass

        sys_root = os.environ.get("SystemRoot", r"C:\Windows")
        cmd_src = os.path.join(sys_root, "System32", "cmd.exe")
        shutil.copy2(cmd_src, dummy_path)
        return subprocess.Popen(
            [dummy_path, "/d", "/c", "for /L %i in () do @ping -n 3600 127.0.0.1 >nul"],
            cwd=os.path.dirname(dummy_path),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=creationflags,
        )

    @classmethod
    def _spawn_sleeper(
        cls,
        temp_dir: str,
        rel_path: str,
        args: Optional[str] = None,
    ) -> subprocess.Popen:
        dummy_path = os.path.join(temp_dir, rel_path)
        os.makedirs(os.path.dirname(dummy_path), exist_ok=True)

        if os.name == "nt":
            if not dummy_path.lower().endswith(".exe"):
                dummy_path = f"{dummy_path}.exe"
            return cls._spawn_windows_sleeper(dummy_path, args=args)

        with open(dummy_path, "w", encoding="utf-8") as f:
            f.write("#!/usr/bin/env python3\nimport time\nwhile True:\n    time.sleep(3600)\n")
        os.chmod(dummy_path, 0o755)
        cmd = [dummy_path] + cls._parse_extra_args(args)
        return subprocess.Popen(
            cmd,
            cwd=os.path.dirname(dummy_path),
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )

    def _spawn_process_group(
        self,
        exe_name: str,
        safe_rel: str,
        args: Optional[str] = None,
        spawn_linux_alias: bool = False,
        extra_exes: Optional[List[str]] = None,
        ipc_app_id: Optional[str] = None,
        activity_details: Optional[str] = None,
        roblox: bool = False,
        name: str = "",
    ) -> dict:
        """Spawn primary dummy process, secondary aliases/exes, and optional Discord IPC presence."""
        safe_prefix = "".join(c for c in os.path.basename(exe_name) if c.isalnum())[:8] or "game"
        temp_dir = tempfile.mkdtemp(prefix=f"discord_{safe_prefix}_")

        procs: List[subprocess.Popen] = []
        primary_proc = self._spawn_sleeper(temp_dir, safe_rel, args=args)
        procs.append(primary_proc)

        spawned_rels = {os.path.basename(safe_rel).lower()}
        for extra in (extra_exes or []):
            rel_extra = self._sanitize_rel_exe_path(extra, extra)
            if os.path.basename(rel_extra).lower() not in spawned_rels:
                spawned_rels.add(os.path.basename(rel_extra).lower())
                procs.append(self._spawn_sleeper(temp_dir, rel_extra, args=args))

        if spawn_linux_alias and os.name == "posix":
            for cand in [safe_rel] + list(extra_exes or []):
                base_no_ext = os.path.splitext(os.path.basename(cand))[0]
                if base_no_ext and base_no_ext.lower() not in spawned_rels:
                    spawned_rels.add(base_no_ext.lower())
                    alias_rel = os.path.join("_alias", base_no_ext)
                    procs.append(self._spawn_sleeper(temp_dir, alias_rel, args=args))

        ipc_conn = None
        ipc_connected = False
        target_ipc_id = str(ipc_app_id or "").strip() or (ROBLOX_APP_ID if roblox else "")

        if target_ipc_id and target_ipc_id.isdigit():
            details = activity_details or (f"Playing {name}" if name else "In Game")
            state_label = "Roblox" if roblox else "Discord Quest Session"
            ipc_conn, ipc_connected = DiscordLocalIPC.connect_and_set_activity(
                client_id=target_ipc_id,
                pid=primary_proc.pid,
                details=details,
                state_text=state_label,
            )

        return {
            "proc": primary_proc,
            "procs": procs,
            "temp_dir": temp_dir,
            "ipc_sock": ipc_conn,
            "ipc_connected": ipc_connected,
        }

    def start_game(
        self,
        app_id: str,
        name: str,
        exe_name: str,
        exe_path: Optional[str] = None,
        args: Optional[str] = None,
        spawn_linux_alias: bool = False,
        extra_exes: Optional[List[str]] = None,
        roblox: bool = False,
        activity_details: Optional[str] = None,
        ipc_app_id: Optional[str] = None,
    ) -> Tuple[bool, str]:
        """Start a dummy game/app/Roblox process continuously."""
        app_id_key = str(app_id) if app_id else exe_name
        if app_id_key in self.running_processes:
            return True, f"'{name}' is already running on your PC."

        try:
            is_roblox = bool(roblox or app_id_key == ROBLOX_APP_ID or app_id_key.startswith("roblox:"))
            merged_extras = list(extra_exes or [])
            if is_roblox:
                spawn_linux_alias = True
                if "roblox.exe" not in [e.lower() for e in merged_extras] and exe_name.lower() != "roblox.exe":
                    merged_extras.append("roblox.exe")
                if not ipc_app_id:
                    ipc_app_id = ROBLOX_APP_ID
                if not activity_details:
                    activity_details = f"Playing {name}"

            safe_rel = self._sanitize_rel_exe_path(exe_name, exe_path)
            spawned = self._spawn_process_group(
                exe_name=exe_name,
                safe_rel=safe_rel,
                args=args,
                spawn_linux_alias=spawn_linux_alias,
                extra_exes=merged_extras,
                ipc_app_id=ipc_app_id,
                activity_details=activity_details,
                roblox=is_roblox,
                name=name,
            )

            self.running_processes[app_id_key] = {
                "name": name,
                "exe": exe_name,
                "exe_path": safe_rel,
                "app_id": app_id,
                "proc": spawned["proc"],
                "procs": spawned["procs"],
                "temp_dir": spawned["temp_dir"],
                "ipc_sock": spawned["ipc_sock"],
                "ipc_connected": spawned["ipc_connected"],
                "start_time": time.time(),
                "args": args,
                "spawn_linux_alias": spawn_linux_alias,
                "extra_exes": merged_extras,
                "ipc_app_id": ipc_app_id,
                "roblox": is_roblox,
                "activity_details": activity_details,
            }

            ipc_note = " + Discord RPC" if spawned["ipc_connected"] else ""
            return True, f"Started '{name}' ({safe_rel}{ipc_note}) [PID: {spawned['proc'].pid}]."
        except Exception as e:
            return False, f"Failed to start '{name}': {str(e)}"

    @staticmethod
    def _terminate_procs(item: dict):
        primary_pid = item["proc"].pid if item.get("proc") else None
        DiscordLocalIPC.clear_and_close(item.get("ipc_sock"), pid=primary_pid)
        item["ipc_sock"] = None
        item["ipc_connected"] = False

        for p in item.get("procs") or []:
            if not p:
                continue
            try:
                p.terminate()
                p.wait(timeout=1.5)
            except Exception:
                try:
                    p.kill()
                    p.wait(timeout=1.0)
                except Exception:
                    pass
            if os.name == "nt" and p.poll() is None:
                try:
                    subprocess.run(
                        ["taskkill", "/F", "/T", "/PID", str(p.pid)],
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                        timeout=3,
                    )
                except Exception:
                    pass
        temp_dir = item.get("temp_dir")
        if temp_dir and os.path.exists(temp_dir):
            shutil.rmtree(temp_dir, ignore_errors=True)
        item["proc"] = None
        item["procs"] = []
        item["temp_dir"] = None

    def stop_game(self, app_id_or_exe: str) -> Tuple[bool, str]:
        """Stop a specific running game process."""
        app_id_key = str(app_id_or_exe)
        item = self.running_processes.pop(app_id_key, None)
        if not item:
            return False, f"Game '{app_id_or_exe}' is not currently running."

        name = item["name"]
        self._terminate_procs(item)
        return True, f"Stopped '{name}'."

    def stop_all(self) -> int:
        """Stop all running game processes."""
        count = 0
        for k in list(self.running_processes.keys()):
            ok, _ = self.stop_game(k)
            if ok:
                count += 1
        return count

    def get_running_games(self) -> List[dict]:
        """Return list of active running processes."""
        results = []
        now = time.time()
        for k, v in list(self.running_processes.items()):
            proc = v.get("proc")
            if proc and proc.poll() is not None:
                # Auto-respawn so active quest games stay running until Stop / Stop all
                self._terminate_procs(v)
                try:
                    respawned = self._spawn_process_group(
                        exe_name=v["exe"],
                        safe_rel=v["exe_path"],
                        args=v.get("args"),
                        spawn_linux_alias=bool(v.get("spawn_linux_alias")),
                        extra_exes=v.get("extra_exes"),
                        ipc_app_id=v.get("ipc_app_id"),
                        activity_details=v.get("activity_details"),
                        roblox=bool(v.get("roblox")),
                        name=v["name"],
                    )
                    v["proc"] = respawned["proc"]
                    v["procs"] = respawned["procs"]
                    v["temp_dir"] = respawned["temp_dir"]
                    v["ipc_sock"] = respawned["ipc_sock"]
                    v["ipc_connected"] = respawned["ipc_connected"]
                    proc = v["proc"]
                except Exception:
                    pass

            elapsed_secs = int(max(0.0, now - v["start_time"]))
            mins = elapsed_secs // 60
            secs = elapsed_secs % 60
            results.append({
                "key": k,
                "name": v["name"],
                "exe": v["exe"],
                "exe_path": v.get("exe_path", v["exe"]),
                "app_id": v["app_id"],
                "pid": proc.pid if proc else None,
                "uptime": f"{mins:02d}:{secs:02d}",
                "elapsed_secs": elapsed_secs,
                "roblox": bool(v.get("roblox")),
                "ipc_connected": bool(v.get("ipc_connected")),
                "activity_details": v.get("activity_details"),
            })
        return results

    def is_running(self, app_id_or_exe: str) -> bool:
        """Check if game is currently running."""
        return str(app_id_or_exe) in self.running_processes
