#!/usr/bin/env python3
"""Self-contained MPV WebUI server (Windows-focused, stdlib-only).

Serves a control UI and bridges commands to mpv via the
Windows named pipe JSON IPC (default: \\\\.\\pipe\\mpvsocket).
"""
from __future__ import annotations

import argparse
import json
import os
import re
import socket
import subprocess
import sys
import threading
import time
import webbrowser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

if os.name == "nt":
    import msvcrt

HOST = "0.0.0.0"
PORT = 8080
BASE_DIR = Path(__file__).resolve().parent
CONFIG_PATH = BASE_DIR / "config.json"
PROFILES_PATH = BASE_DIR / "profiles.json"
SETTINGS_PATH = BASE_DIR / "webui_settings.json"
ICONS_DIR = BASE_DIR / "Icons"
ICON_ICO_PATH = ICONS_DIR / "holocron-icon.ico"
ICON_SVG_PATH = ICONS_DIR / "holocron-icon.svg"
LOGO_SVG_PATH = ICONS_DIR / "holocron-logo.svg"
DEFAULT_PIPE = r"\\.\pipe\mpvsocket"
APP_NAME = "Holocron"

# Properties we poll from mpv for the UI / auto-profile logic.
POLL_PROPS = {
    "pause": "pause",
    "time-pos": "time-pos",
    "duration": "duration",
    "volume": "volume",
    "mute": "mute",
    "filename": "filename",
    "media-title": "media-title",
    "video-codec": "video-codec",
    "width": "width",
    "height": "height",
    "container-fps": "container-fps",
    "estimated-vf-fps": "estimated-vf-fps",
    "display-fps": "display-fps",
    "osd-width": "osd-width",
    "osd-height": "osd-height",
    "display-width": "display-width",
    "display-height": "display-height",
    "audio-delay": "audio-delay",
    "current-vo": "current-vo",
    "hwdec-current": "hwdec-current",
    "frame-drop-count": "frame-drop-count",
    "decoder-frame-drop-count": "decoder-frame-drop-count",
    "mistimed-frame-count": "mistimed-frame-count",
    "vo-passes": "vo-passes",
    "video-params/gamma": "video-params/gamma",
    "video-params/primaries": "video-params/primaries",
    "video-params/colormatrix": "video-params/colormatrix",
    "video-params/pixelformat": "video-params/pixelformat",
    "video-params/average-bpp": "video-params/average-bpp",
    "video-params/w": "video-params/w",
    "video-params/h": "video-params/h",
    "video-params/dw": "video-params/dw",
    "video-params/dh": "video-params/dh",
    "video-params/max-luma": "video-params/max-luma",
    "video-params/min-luma": "video-params/min-luma",
    "video-params/max-cll": "video-params/max-cll",
    "video-params/max-fall": "video-params/max-fall",
    "video-params/sig-peak": "video-params/sig-peak",
    "video-params/aspect": "video-params/aspect",
    "video-params/aspect-name": "video-params/aspect-name",
    "path": "path",
    # controlled properties (also read back)
    "target-peak": "target-peak",
    "target-prim": "target-prim",
    "target-trc": "target-trc",
    "video-out-params/primaries": "video-out-params/primaries",
    "video-out-params/gamma": "video-out-params/gamma",
    "video-out-params/pixelformat": "video-out-params/pixelformat",
    "video-out-params/colorlevels": "video-out-params/colorlevels",
    "d3d11-output-format": "d3d11-output-format",
    "video-output-levels": "video-output-levels",
    "display-params/pixelformat": "display-params/pixelformat",
    "display-params/colorlevels": "display-params/colorlevels",
    "display-params/colormatrix": "display-params/colormatrix",
    "display-params/primaries": "display-params/primaries",
    "display-params/gamma": "display-params/gamma",
    "tone-mapping": "tone-mapping",
    "tone-mapping-knee-offset": "tone-mapping-knee-offset",
    "tone-mapping-slope-tuning": "tone-mapping-slope-tuning",
    "tone-mapping-slope-offset": "tone-mapping-slope-offset",
    "tone-mapping-spline-contrast": "tone-mapping-spline-contrast",
    "hdr-compute-peak": "hdr-compute-peak",
    "hdr-peak-percentile": "hdr-peak-percentile",
    "hdr-peak-decay-rate": "hdr-peak-decay-rate",
    "hdr-scene-threshold-low": "hdr-scene-threshold-low",
    "hdr-scene-threshold-high": "hdr-scene-threshold-high",
    "hdr-contrast-recovery": "hdr-contrast-recovery",
    "hdr-contrast-smoothness": "hdr-contrast-smoothness",
    "gamut-mapping-mode": "gamut-mapping-mode",
    "deband": "deband",
    "deband-iterations": "deband-iterations",
    "deband-threshold": "deband-threshold",
    "dither-depth": "dither-depth",
    "dither": "dither",
    "target-contrast": "target-contrast",
    "error-diffusion": "error-diffusion",
    "video-margin-ratio-top": "video-margin-ratio-top",
    "video-margin-ratio-bottom": "video-margin-ratio-bottom",
    "video-margin-ratio-left": "video-margin-ratio-left",
    "video-margin-ratio-right": "video-margin-ratio-right",
    "video-aspect-override": "video-aspect-override",
    "keepaspect": "keepaspect",
    "video-crop": "video-crop",
    "panscan": "panscan",
    "sub-use-margins": "sub-use-margins",
    "scale": "scale",
    "cscale": "cscale",
    "dscale": "dscale",
    "scale-antiring": "scale-antiring",
    "cscale-antiring": "cscale-antiring",
    "linear-downscaling": "linear-downscaling",
    "sigmoid-upscaling": "sigmoid-upscaling",
    "correct-downscaling": "correct-downscaling",
    "lut": "lut",
    "brightness": "brightness",
    "contrast": "contrast",
    "saturation": "saturation",
    "gamma": "gamma",
    "gamma-factor": "gamma-factor",
    "hue": "hue",
    "aid": "aid",
    "sid": "sid",
    "track-list": "track-list",
    "chapter": "chapter",
    "chapter-list": "chapter-list",
}

# Properties that are safe & meaningful to persist/apply as "settings".
MANAGED_PROPS = [
    "target-peak", "tone-mapping", "tone-mapping-param", "tone-mapping-mode", "tone-mapping-knee-offset",
    "tone-mapping-slope-tuning", "tone-mapping-slope-offset", "tone-mapping-spline-contrast",
    "hdr-compute-peak",
    "hdr-peak-percentile", "hdr-peak-decay-rate", "hdr-scene-threshold-low",
    "hdr-scene-threshold-high", "hdr-contrast-recovery", "hdr-contrast-smoothness",
    "gamut-mapping-mode", "deband", "deband-iterations",
    "deband-threshold", "dither-depth", "dither", "target-contrast", "error-diffusion",
    "video-margin-ratio-top", "video-margin-ratio-bottom",
    "video-margin-ratio-left", "video-margin-ratio-right", "video-aspect-override", "keepaspect",
    "panscan", "sub-use-margins", "scale", "cscale", "dscale", "scale-antiring",
    "cscale-antiring", "linear-downscaling", "sigmoid-upscaling", "correct-downscaling",
    "brightness", "contrast", "saturation", "gamma", "gamma-factor",
    "target-trc", "target-prim", "target-colorspace-hint", "target-colorspace-hint-mode", "hue", "lut",
]

DEFAULT_PROFILES = {
    "profiles": [
        {
            "id": "p-hdr-cinema",
            "name": "2.35 HDR Cinema (Luna)",
            "settings": {
                "target-peak": 140, "tone-mapping": "spline", "tone-mapping-param": 0.0, "tone-mapping-mode": "auto", "tone-mapping-slope-tuning": 1.5, "tone-mapping-slope-offset": 0.2, "tone-mapping-spline-contrast": 0.5, "hdr-peak-decay-rate": 20,
                "hdr-compute-peak": "yes", "hdr-peak-percentile": 99.95,
                "hdr-scene-threshold-low": 1.0, "hdr-scene-threshold-high": 3.0,
                "gamut-mapping-mode": "perceptual", "deband": "yes", "deband-iterations": 2,
                "deband-threshold": 32, "video-aspect-override": "2.35", "keepaspect": "yes",
                "video-margin-ratio-top": 0.1217, "video-margin-ratio-bottom": 0.1217,
                "video-margin-ratio-left": 0.0, "video-margin-ratio-right": 0.0,
                "sub-use-margins": "yes", "scale": "ewa_lanczossharp", "cscale": "ewa_lanczos",
                "scale-antiring": 0.7, "brightness": 0, "contrast": 0, "saturation": 0,
                "gamma": 0, "lut": ""
            }
        },
        {
            "id": "p-sdr-stretch",
            "name": "2.35 SDR Stretched",
            "settings": {
                "target-peak": 140, "tone-mapping": "spline", "tone-mapping-param": 0.0, "tone-mapping-mode": "auto", "tone-mapping-slope-tuning": 1.5, "tone-mapping-slope-offset": 0.2, "tone-mapping-spline-contrast": 0.5, "hdr-peak-decay-rate": 20,
                "hdr-compute-peak": "no", "hdr-peak-percentile": 99.95, "hdr-scene-threshold-low": 1.0, "hdr-scene-threshold-high": 3.0, "gamut-mapping-mode": "perceptual",
                "deband": "no", "video-aspect-override": "2.35", "keepaspect": "yes",
                "video-margin-ratio-top": 0.1217, "video-margin-ratio-bottom": 0.1217,
                "video-margin-ratio-left": 0.0, "video-margin-ratio-right": 0.0,
                "sub-use-margins": "yes", "scale": "ewa_lanczossharp", "cscale": "ewa_lanczos",
                "scale-antiring": 0.7, "brightness": 0, "contrast": 0, "saturation": 0,
                "gamma": 0, "lut": ""
            }
        },
        {
            "id": "p-native",
            "name": "16:9 Native",
            "settings": {
                "target-peak": 140, "tone-mapping": "spline", "tone-mapping-param": 0.0, "tone-mapping-mode": "auto", "tone-mapping-slope-tuning": 1.5, "tone-mapping-slope-offset": 0.2, "tone-mapping-spline-contrast": 0.5, "hdr-peak-decay-rate": 20,
                "hdr-compute-peak": "yes", "hdr-peak-percentile": 99.95, "hdr-scene-threshold-low": 1.0, "hdr-scene-threshold-high": 3.0, "gamut-mapping-mode": "perceptual",
                "deband": "no", "video-aspect-override": "no", "keepaspect": "yes",
                "video-margin-ratio-top": 0.0, "video-margin-ratio-bottom": 0.0,
                "video-margin-ratio-left": 0.0, "video-margin-ratio-right": 0.0,
                "sub-use-margins": "no", "scale": "ewa_lanczossharp", "cscale": "ewa_lanczos",
                "scale-antiring": 0.7, "brightness": 0, "contrast": 0, "saturation": 0,
                "gamma": 0, "lut": ""
            }
        }
    ],
    "auto_rules": {
        "HDR10 / PQ": "p-hdr-cinema",
        "Dolby Vision": "p-hdr-cinema",
        "HLG": "p-hdr-cinema",
        "SDR": "p-sdr-stretch"
    }
}


def now_ms() -> int:
    return int(time.time() * 1000)


def detect_default_mpv_conf() -> str:
    candidates = []
    appdata = os.environ.get("APPDATA")
    if appdata:
        candidates.append(Path(appdata) / "mpv" / "mpv.conf")
    # portable_config next to a likely mpv install is hard to guess; also check common locations
    for env_name in ("MPV_HOME", "MPV_CONFIG_DIR"):
        v = os.environ.get(env_name)
        if v:
            candidates.append(Path(v) / "mpv.conf")
    candidates.append(BASE_DIR / "portable_config" / "mpv.conf")
    for c in candidates:
        if c.exists():
            return str(c)
    # default to APPDATA location even if missing
    if appdata:
        return str(Path(appdata) / "mpv" / "mpv.conf")
    return str(BASE_DIR / "mpv.conf")


def load_json(path: Path, default):
    try:
        if path.exists():
            return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        pass
    return default


def save_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    tmp.replace(path)


def load_config() -> dict:
    cfg = load_json(CONFIG_PATH, {})
    if not isinstance(cfg, dict):
        cfg = {}
    cfg.setdefault("pipe", DEFAULT_PIPE)
    cfg.setdefault("mpv_conf_path", detect_default_mpv_conf())
    cfg.setdefault("auto_apply_profiles", True)
    return cfg


def load_profiles() -> dict:
    data = load_json(PROFILES_PATH, None)
    if not isinstance(data, dict) or "profiles" not in data:
        data = json.loads(json.dumps(DEFAULT_PROFILES))
        save_json(PROFILES_PATH, data)
    data.setdefault("profiles", [])
    data.setdefault("auto_rules", {})
    return data

BOOL_PROPS = {"hdr-compute-peak", "deband", "sub-use-margins", "keepaspect"}
UI_SETTINGS = {"ui_stretch_fill", "ui_gamut_auto", "ui_refresh_auto", "ui_refresh_rates", "ui_refresh_restore", "ui_hdr_mode", "ui_hdr_output", "ui_target_trc"}
ALL_SETTINGS = set(MANAGED_PROPS) | UI_SETTINGS


def normalize_setting_value(name, value):
    if name == "ui_target_trc":
        sv = str(value).strip().lower()
        return "gamma2.2" if sv == "gamma2.2" else "bt.1886"
    if name == "ui_hdr_mode":
        sv = str(value).strip().lower()
        return "passthrough" if sv in ("passthrough", "hdr") else "tonemap"
    if name in ("ui_stretch_fill", "ui_gamut_auto", "ui_refresh_auto", "ui_refresh_restore", "ui_hdr_output"):
        if isinstance(value, bool):
            return "yes" if value else "no"
        sv = str(value).strip().lower()
        if sv in ("true", "yes", "1", "on"):
            return "yes"
        if sv in ("false", "no", "0", "off", ""):
            return "no"
        return "no"
    if name == "ui_refresh_rates":
        allowed_valid = {"23", "24", "25", "29", "30", "50", "59", "60"}
        if isinstance(value, list):
            items = [str(x).strip() for x in value]
        else:
            items = [x.strip() for x in str(value or "").split(",")]
        clean = [x for x in items if x in allowed_valid]
        return ",".join(dict.fromkeys(clean))
    if name == "video-aspect-override":
        sv = str(value).strip().lower()
        if sv in ("", "no", "false", "-1", "-2"):
            return "no"
        try:
            if float(sv) <= 0:
                return "no"
        except Exception:
            pass
        return value
    if name in BOOL_PROPS:
        if isinstance(value, bool):
            return "yes" if value else "no"
        sv = str(value).strip().lower()
        if sv in ("true", "yes", "1", "on"):
            return "yes"
        if sv in ("false", "no", "0", "off", ""):
            return "no"
        return value
    return value


def normalize_settings(settings: dict) -> dict:
    out = {}
    for k, v in (settings or {}).items():
        if k in ALL_SETTINGS:
            out[k] = normalize_setting_value(k, v)
    return out


def load_saved_settings() -> dict:
    data = load_json(SETTINGS_PATH, {})
    if isinstance(data, dict) and isinstance(data.get("settings"), dict):
        data = data.get("settings")
    if not isinstance(data, dict):
        return {}
    return normalize_settings(data)


def save_saved_settings(settings: dict) -> str:
    clean = normalize_settings(settings or {})
    save_json(SETTINGS_PATH, {"saved_at": now_ms(), "settings": clean})
    return str(SETTINGS_PATH)


class MPVIPC:
    """Minimal mpv JSON IPC client for Windows named pipes (synchronous).

    Uses a single-threaded request/response model to avoid Windows named-pipe
    concurrent read/write issues on the same handle.
    """

    def __init__(self, pipe_path: str):
        self.pipe_path = pipe_path
        self.lock = threading.Lock()
        self._fp = None
        self._buf = b""
        self._req_id = 0

    @property
    def connected(self) -> bool:
        return self._fp is not None

    def connect(self) -> bool:
        with self.lock:
            if self._fp is not None:
                return True
            return self._connect_locked()

    def _connect_locked(self) -> bool:
        self._close_locked()
        try:
            # Open synchronously. All reads/writes happen under self.lock.
            fp = open(self.pipe_path, "r+b", buffering=0)
            self._buf = b""
            if os.name == "nt":
                # Set pipe to nonblocking read mode so we can poll safely.
                import ctypes
                from ctypes import wintypes
                kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
                handle = wintypes.HANDLE(msvcrt.get_osfhandle(fp.fileno()))
                PIPE_READMODE_BYTE = 0x00000000
                PIPE_NOWAIT = 0x00000001
                mode = wintypes.DWORD(PIPE_READMODE_BYTE | PIPE_NOWAIT)
                ok = kernel32.SetNamedPipeHandleState(handle, ctypes.byref(mode), None, None)
                if not ok:
                    # Fall back; reads may block but connect still works in many cases.
                    pass
            self._fp = fp
            return True
        except Exception:
            self._fp = None
            self._buf = b""
            return False

    def close(self) -> None:
        with self.lock:
            self._close_locked()

    def _close_locked(self) -> None:
        fp = self._fp
        self._fp = None
        self._buf = b""
        if fp:
            try:
                fp.close()
            except Exception:
                pass

    def _next_id_locked(self) -> int:
        self._req_id += 1
        if self._req_id > 2_000_000_000:
            self._req_id = 1
        return self._req_id

    def _readline_locked(self, timeout: float) -> bytes | None:
        deadline = time.time() + timeout
        while time.time() < deadline:
            if b"\n" in self._buf:
                line, self._buf = self._buf.split(b"\n", 1)
                return line
            if self._fp is None:
                return None
            # Peek before reading to avoid blocking forever on Windows named pipes.
            chunk = self._peek_read_locked()
            if chunk:
                self._buf += chunk
                continue
            time.sleep(0.001)
        return None

    def _peek_read_locked(self) -> bytes:
        """Read available bytes without blocking indefinitely (Windows)."""
        fp = self._fp
        if fp is None:
            return b""
        if os.name == "nt":
            try:
                return os.read(fp.fileno(), 65536)
            except BlockingIOError:
                return b""
            except OSError as e:
                # ERROR_NO_DATA (232) = no data available in nonblocking pipe mode
                if getattr(e, "winerror", None) == 232:
                    return b""
                raise
        else:
            try:
                import select
                r, _, _ = select.select([fp], [], [], 0)
                if r:
                    return os.read(fp.fileno(), 65536)
            except Exception:
                pass
            return b""

    def command(self, cmd: list, timeout: float = 1.0) -> dict:
        with self.lock:
            if self._fp is None:
                if not self._connect_locked():
                    return {"error": "mpv_not_connected"}
            rid = self._next_id_locked()
            payload = json.dumps({"command": cmd, "request_id": rid}, separators=(",", ":")).encode("utf-8") + b"\n"
            try:
                self._fp.write(payload)
                self._fp.flush()
            except Exception:
                self._close_locked()
                return {"error": "mpv_not_connected"}

            deadline = time.time() + timeout
            while True:
                remaining = deadline - time.time()
                if remaining <= 0:
                    # Drop any incomplete partial line to avoid corrupting the next response.
                    if self._buf and b"\n" not in self._buf:
                        self._buf = b""
                    return {"error": "timeout"}
                try:
                    line = self._readline_locked(timeout=min(0.2, remaining))
                except Exception:
                    self._close_locked()
                    return {"error": "mpv_not_connected"}
                if line is None:
                    # No complete line available right now; keep waiting until overall deadline.
                    continue
                line = line.strip()
                if not line:
                    continue
                try:
                    msg = json.loads(line.decode("utf-8", errors="replace"))
                except Exception:
                    continue
                if not isinstance(msg, dict):
                    continue
                # Ignore mpv events; return only the matching response.
                if msg.get("request_id") == rid:
                    return msg
                # else keep waiting for our response

    def get_property(self, name: str, default=None):
        res = self.command(["get_property", name], timeout=0.8)
        if res.get("error") == "success":
            return res.get("data", default)
        # Some properties error when unavailable (e.g. no video) - return default quietly.
        return default

    def set_property(self, name: str, value) -> dict:
        return self.command(["set_property", name, value], timeout=0.8)

    def set_option(self, name: str, value) -> dict:
        res = self.set_property(name, value)
        if res.get("error") == "success":
            return res
        res2 = self.set_property(f"options/{name}", value)
        if res2.get("error") == "success":
            return res2
        return self.command(["set", name, format_conf_value(value)], timeout=0.8)

    def get_all(self) -> dict:
        out = {}
        for key, prop in POLL_PROPS.items():
            if not self.connected:
                break
            out[key] = self.get_property(prop)
        return out

def normalize_signal(props: dict) -> str:
    gamma = (props.get("video-params/gamma") or "").lower()
    prim = (props.get("video-params/primaries") or "").lower()
    if "pq" in gamma or "st2084" in gamma or "dolby" in gamma:
        # Heuristic: mpv doesn't expose DV profile cleanly here; treat PQ as HDR10/PQ.
        # DV detection can be refined by codec string.
        codec = (props.get("video-codec") or "").lower()
        if "dolby" in codec or "dovi" in codec or "dvhe" in codec or "dvav" in codec:
            return "Dolby Vision"
        return "HDR10 / PQ"
    if "hlg" in gamma or "arib" in gamma:
        return "HLG"
    if gamma in ("", "bt.1886", "srgb", "gamma1.8", "gamma2.2"):
        # also check primaries; bt.2020+bt.1886 is sometimes used oddly but treat as SDR
        return "SDR"
    # unknown gamma but has video
    if props.get("width") or props.get("height"):
        return "SDR"
    return "Unknown"


def safe_float(v, default=None):
    try:
        if v is None or v == "":
            return default
        return float(v)
    except Exception:
        return default


class SystemMonitor:
    """Lightweight Windows CPU/NVIDIA GPU monitor (stdlib-only)."""

    def __init__(self):
        self._prev_idle = 0
        self._prev_kernel = 0
        self._prev_user = 0
        self._last_hw_ts = 0.0
        self.cpu_pct: int | None = None
        self.cpu_temp: int | None = None
        self.gpu_pct: int | None = None
        self.gpu_temp: int | None = None
        self.drop_hist: list[tuple[float, int, int]] = []  # (ts, vo_drops, src_hiccups)
        self._nvidia_smi = self._find_nvidia_smi()

    @staticmethod
    def _find_nvidia_smi() -> str | None:
        if os.name != "nt":
            return None
        candidates = [
            r"C:\Windows\System32\nvidia-smi.exe",
            r"C:\Program Files\NVIDIA Corporation\NVSMI\nvidia-smi.exe",
        ]
        for c in candidates:
            if os.path.exists(c):
                return c
        return "nvidia-smi"

    def _read_cpu_pct(self) -> int | None:
        if os.name != "nt":
            return None
        try:
            import ctypes
            from ctypes import wintypes

            idle = wintypes.FILETIME()
            kernel = wintypes.FILETIME()
            user = wintypes.FILETIME()
            if not ctypes.windll.kernel32.GetSystemTimes(ctypes.byref(idle), ctypes.byref(kernel), ctypes.byref(user)):
                return self.cpu_pct
            i = (idle.dwHighDateTime << 32) | idle.dwLowDateTime
            k = (kernel.dwHighDateTime << 32) | kernel.dwLowDateTime
            u = (user.dwHighDateTime << 32) | user.dwLowDateTime
            if self._prev_kernel or self._prev_user:
                di = i - self._prev_idle
                dk = k - self._prev_kernel
                du = u - self._prev_user
                total = dk + du
                if total > 0:
                    busy = max(0, total - di)
                    self.cpu_pct = int(round((busy / total) * 100))
            self._prev_idle, self._prev_kernel, self._prev_user = i, k, u
        except Exception:
            pass
        return self.cpu_pct

    def _read_nvidia(self) -> tuple[int | None, int | None]:
        if not self._nvidia_smi:
            return self.gpu_pct, self.gpu_temp
        try:
            si = subprocess.STARTUPINFO()
            si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
            out = subprocess.check_output(
                [self._nvidia_smi, "--query-gpu=utilization.gpu,temperature.gpu", "--format=csv,noheader,nounits"],
                startupinfo=si,
                creationflags=0x08000000,  # CREATE_NO_WINDOW
                timeout=1.5,
                stderr=subprocess.DEVNULL,
            ).decode("utf-8", errors="ignore").strip()
            if out:
                first_line = out.splitlines()[0]
                parts = [p.strip() for p in first_line.split(",")]
                if len(parts) >= 2:
                    if parts[0].isdigit():
                        self.gpu_pct = int(parts[0])
                    if parts[1].isdigit():
                        self.gpu_temp = int(parts[1])
        except Exception:
            pass
        return self.gpu_pct, self.gpu_temp

    def _read_cpu_temp(self) -> int | None:
        if os.name != "nt":
            return None
        try:
            si = subprocess.STARTUPINFO()
            si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
            cmd = (
                "Get-CimInstance -Namespace root/wmi -ClassName MSAcpi_ThermalZoneTemperature "
                "-ErrorAction SilentlyContinue | Select-Object -First 1 -ExpandProperty CurrentTemperature"
            )
            out = subprocess.check_output(
                ["powershell", "-NoProfile", "-NonInteractive", "-Command", cmd],
                startupinfo=si,
                creationflags=0x08000000,
                timeout=1.5,
                stderr=subprocess.DEVNULL,
            ).decode("utf-8", errors="ignore").strip()
            if out and out.isdigit():
                c = int(round((int(out) / 10.0) - 273.15))
                if 0 < c < 130:
                    self.cpu_temp = c
        except Exception:
            pass
        return self.cpu_temp

    def _read_display_encoding(self) -> tuple[str | None, int | None]:
        """Query Windows DisplayConfig for active wire color encoding & bits-per-channel."""
        if os.name != "nt":
            return None, None
        try:
            import ctypes
            from ctypes import wintypes

            user32 = ctypes.windll.user32
            QDC_ONLY_ACTIVE_PATHS = 0x00000002
            DISPLAYCONFIG_DEVICE_INFO_GET_ADVANCED_COLOR_INFO = 9

            class LUID(ctypes.Structure):
                _fields_ = [("LowPart", wintypes.DWORD), ("HighPart", wintypes.LONG)]

            class DISPLAYCONFIG_PATH_SOURCE_INFO(ctypes.Structure):
                _fields_ = [
                    ("adapterId", LUID),
                    ("id", wintypes.UINT),
                    ("modeInfoIdx", wintypes.UINT),
                    ("statusFlags", wintypes.UINT),
                ]

            class DISPLAYCONFIG_RATIONAL(ctypes.Structure):
                _fields_ = [("Numerator", wintypes.UINT), ("Denominator", wintypes.UINT)]

            class DISPLAYCONFIG_PATH_TARGET_INFO(ctypes.Structure):
                _fields_ = [
                    ("adapterId", LUID),
                    ("id", wintypes.UINT),
                    ("modeInfoIdx", wintypes.UINT),
                    ("outputTechnology", wintypes.UINT),
                    ("rotation", wintypes.UINT),
                    ("scaling", wintypes.UINT),
                    ("refreshRate", DISPLAYCONFIG_RATIONAL),
                    ("scanLineOrdering", wintypes.UINT),
                    ("targetAvailable", wintypes.BOOL),
                    ("statusFlags", wintypes.UINT),
                ]

            class DISPLAYCONFIG_PATH_INFO(ctypes.Structure):
                _fields_ = [
                    ("sourceInfo", DISPLAYCONFIG_PATH_SOURCE_INFO),
                    ("targetInfo", DISPLAYCONFIG_PATH_TARGET_INFO),
                    ("flags", wintypes.UINT),
                ]

            class DISPLAYCONFIG_MODE_INFO(ctypes.Structure):
                _fields_ = [
                    ("infoType", wintypes.UINT),
                    ("id", wintypes.UINT),
                    ("adapterId", LUID),
                    ("raw", ctypes.c_byte * 48),
                ]

            class DISPLAYCONFIG_DEVICE_INFO_HEADER(ctypes.Structure):
                _fields_ = [
                    ("type", wintypes.UINT),
                    ("size", wintypes.UINT),
                    ("adapterId", LUID),
                    ("id", wintypes.UINT),
                ]

            class DISPLAYCONFIG_GET_ADVANCED_COLOR_INFO(ctypes.Structure):
                _fields_ = [
                    ("header", DISPLAYCONFIG_DEVICE_INFO_HEADER),
                    ("value", wintypes.UINT),
                    ("colorEncoding", wintypes.UINT),
                    ("bitsPerColorChannel", wintypes.UINT),
                ]

            num_paths = wintypes.UINT()
            num_modes = wintypes.UINT()
            if user32.GetDisplayConfigBufferSizes(QDC_ONLY_ACTIVE_PATHS, ctypes.byref(num_paths), ctypes.byref(num_modes)) != 0:
                return None, None

            paths = (DISPLAYCONFIG_PATH_INFO * num_paths.value)()
            modes = (DISPLAYCONFIG_MODE_INFO * num_modes.value)()
            if user32.QueryDisplayConfig(
                QDC_ONLY_ACTIVE_PATHS,
                ctypes.byref(num_paths),
                paths,
                ctypes.byref(num_modes),
                modes,
                None,
            ) != 0:
                return None, None

            enc_map = {
                0: "RGB",
                1: "YCbCr 4:4:4",
                2: "YCbCr 4:2:2",
                3: "YCbCr 4:2:0",
            }
            for i in range(num_paths.value):
                info = DISPLAYCONFIG_GET_ADVANCED_COLOR_INFO()
                info.header.type = DISPLAYCONFIG_DEVICE_INFO_GET_ADVANCED_COLOR_INFO
                info.header.size = ctypes.sizeof(DISPLAYCONFIG_GET_ADVANCED_COLOR_INFO)
                info.header.adapterId = paths[i].targetInfo.adapterId
                info.header.id = paths[i].targetInfo.id
                if user32.DisplayConfigGetDeviceInfo(ctypes.byref(info.header)) == 0:
                    bpc = int(info.bitsPerColorChannel)
                    if bpc in (6, 8, 10, 12, 16):
                        enc = enc_map.get(int(info.colorEncoding), "RGB")
                        return enc, bpc
        except Exception:
            pass
        return None, None

    def sample(self, vo_drops: int, src_hiccups: int) -> dict:
        now = time.time()
        self._read_cpu_pct()
        if now - self._last_hw_ts >= 2.0:
            self._last_hw_ts = now
            self._read_nvidia()
            if self.cpu_temp is None:
                self._read_cpu_temp()

        disp_enc, disp_bpc = self._read_display_encoding()

        # Maintain 10-minute rolling window for drops/hiccups
        if self.drop_hist and (vo_drops < self.drop_hist[-1][1] or src_hiccups < self.drop_hist[-1][2]):
            # New video started / counters reset
            self.drop_hist.clear()
        self.drop_hist.append((now, vo_drops, src_hiccups))
        cutoff = now - 600.0
        while len(self.drop_hist) > 1 and self.drop_hist[0][0] < cutoff:
            self.drop_hist.pop(0)

        base_vo = self.drop_hist[0][1] if self.drop_hist else vo_drops
        base_src = self.drop_hist[0][2] if self.drop_hist else src_hiccups
        return {
            "cpu_pct": self.cpu_pct,
            "cpu_temp": self.cpu_temp,
            "gpu_pct": self.gpu_pct,
            "gpu_temp": self.gpu_temp,
            "disp_enc": disp_enc,
            "disp_bpc": disp_bpc,
            "vo_drops_10m": max(0, vo_drops - base_vo),
            "vo_drops_total": max(0, vo_drops),
            "src_hiccups_10m": max(0, src_hiccups - base_src),
            "src_hiccups_total": max(0, src_hiccups),
        }


class RefreshRateController:
    """Switches Windows display refresh rate for the monitor containing mpv."""

    def __init__(self):
        self.original_rates: dict[str, int] = {}
        self.active_switch: tuple[str, int] | None = None
        self.last_switch_ts = 0.0
        self.status_text = "Idle"

    def _find_mpv_display(self) -> str | None:
        if os.name != "nt":
            return None
        try:
            import ctypes
            from ctypes import wintypes

            user32 = ctypes.windll.user32
            MONITOR_DEFAULTTOPRIMARY = 1
            MONITOR_DEFAULTTONEAREST = 2

            class RECT(ctypes.Structure):
                _fields_ = [("left", wintypes.LONG), ("top", wintypes.LONG), ("right", wintypes.LONG), ("bottom", wintypes.LONG)]

            class MONITORINFOEXW(ctypes.Structure):
                _fields_ = [
                    ("cbSize", wintypes.DWORD),
                    ("rcMonitor", RECT),
                    ("rcWork", RECT),
                    ("dwFlags", wintypes.DWORD),
                    ("szDevice", wintypes.WCHAR * 32),
                ]

            found_hwnd = wintypes.HWND(0)

            @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
            def enum_cb(hwnd, _lparam):
                nonlocal found_hwnd
                if not user32.IsWindowVisible(hwnd):
                    return True
                cls_buf = ctypes.create_unicode_buffer(128)
                user32.GetClassNameW(hwnd, cls_buf, 128)
                if cls_buf.value.lower() == "mpv":
                    found_hwnd = hwnd
                    return False
                title_len = user32.GetWindowTextLengthW(hwnd)
                if title_len > 0:
                    t_buf = ctypes.create_unicode_buffer(title_len + 1)
                    user32.GetWindowTextW(hwnd, t_buf, title_len + 1)
                    if t_buf.value.endswith(" - mpv") or t_buf.value == "mpv":
                        found_hwnd = hwnd
                        return False
                return True

            user32.EnumWindows(enum_cb, 0)
            hmon = user32.MonitorFromWindow(found_hwnd, MONITOR_DEFAULTTONEAREST) if found_hwnd else user32.MonitorFromWindow(0, MONITOR_DEFAULTTOPRIMARY)
            if not hmon:
                return None

            mi = MONITORINFOEXW()
            mi.cbSize = ctypes.sizeof(MONITORINFOEXW)
            user32.GetMonitorInfoW.argtypes = [wintypes.HMONITOR, ctypes.POINTER(MONITORINFOEXW)]
            user32.GetMonitorInfoW.restype = wintypes.BOOL
            if user32.GetMonitorInfoW(hmon, ctypes.byref(mi)):
                return mi.szDevice
        except Exception:
            pass
        return None

    def _devmode_struct(self):
        import ctypes
        from ctypes import wintypes

        class DEVMODEW(ctypes.Structure):
            _fields_ = [
                ("dmDeviceName", wintypes.WCHAR * 32),
                ("dmSpecVersion", wintypes.WORD),
                ("dmDriverVersion", wintypes.WORD),
                ("dmSize", wintypes.WORD),
                ("dmDriverExtra", wintypes.WORD),
                ("dmFields", wintypes.DWORD),
                ("dmPositionX", wintypes.LONG),
                ("dmPositionY", wintypes.LONG),
                ("dmDisplayOrientation", wintypes.DWORD),
                ("dmDisplayFixedOutput", wintypes.DWORD),
                ("dmColor", ctypes.c_short),
                ("dmDuplex", ctypes.c_short),
                ("dmYResolution", ctypes.c_short),
                ("dmTTOption", ctypes.c_short),
                ("dmCollate", ctypes.c_short),
                ("dmFormName", wintypes.WCHAR * 32),
                ("dmLogPixels", wintypes.WORD),
                ("dmBitsPerPel", wintypes.DWORD),
                ("dmPelsWidth", wintypes.DWORD),
                ("dmPelsHeight", wintypes.DWORD),
                ("dmDisplayFlags", wintypes.DWORD),
                ("dmDisplayFrequency", wintypes.DWORD),
                ("dmICMMethod", wintypes.DWORD),
                ("dmICMIntent", wintypes.DWORD),
                ("dmMediaType", wintypes.DWORD),
                ("dmDitherType", wintypes.DWORD),
                ("dmReserved1", wintypes.DWORD),
                ("dmReserved2", wintypes.DWORD),
                ("dmPanningWidth", wintypes.DWORD),
                ("dmPanningHeight", wintypes.DWORD),
            ]

        dm = DEVMODEW()
        dm.dmSize = ctypes.sizeof(DEVMODEW)
        return ctypes, dm

    def _get_current_hz(self, device_name: str) -> int | None:
        if os.name != "nt":
            return None
        try:
            ctypes, dm = self._devmode_struct()
            if ctypes.windll.user32.EnumDisplaySettingsW(device_name, -1, ctypes.byref(dm)):
                return int(dm.dmDisplayFrequency)
        except Exception:
            pass
        return None

    def _set_hz(self, device_name: str, target_hz: int) -> bool:
        if os.name != "nt":
            return False
        try:
            ctypes, dm = self._devmode_struct()
            user32 = ctypes.windll.user32
            if not user32.EnumDisplaySettingsW(device_name, -1, ctypes.byref(dm)):
                return False
            if int(dm.dmDisplayFrequency) == int(target_hz):
                return True
            dm.dmDisplayFrequency = int(target_hz)
            dm.dmFields = 0x00400000  # DM_DISPLAYFREQUENCY
            return user32.ChangeDisplaySettingsExW(device_name, ctypes.byref(dm), None, 0x00000001, None) == 0
        except Exception:
            return False

    @staticmethod
    def _pick_target_hz(fps: float, allowed: set[int]) -> int | None:
        if not allowed or fps <= 1.0:
            return None
        candidates: list[int] = []
        if abs(fps - 23.976) < 0.03:
            candidates = [23, 47, 48]
        elif abs(fps - 24.0) < 0.03:
            candidates = [24, 48]
        elif abs(fps - 25.0) < 0.05:
            candidates = [25, 50]
        elif abs(fps - 29.97) < 0.05:
            candidates = [29, 59]
        elif abs(fps - 30.0) < 0.05:
            candidates = [30, 60]
        elif abs(fps - 50.0) < 0.08:
            candidates = [50]
        elif abs(fps - 59.94) < 0.08:
            candidates = [59]
        elif abs(fps - 60.0) < 0.08:
            candidates = [60]
        else:
            nearest = int(round(fps))
            candidates = [nearest, nearest * 2]

        for c in candidates:
            if c in allowed:
                return c
        return None

    def restore(self) -> None:
        if not self.active_switch:
            return
        dev, _ = self.active_switch
        orig = self.original_rates.pop(dev, None)
        self.active_switch = None
        if orig is not None:
            cur = self._get_current_hz(dev)
            if cur is not None and cur != orig:
                self._set_hz(dev, orig)
        self.status_text = "Restored desktop rate"

    def update(self, enabled: bool, allowed_str: str, restore_on_stop: bool, connected: bool, fps: float, has_video: bool) -> str:
        if not enabled:
            if self.active_switch and restore_on_stop:
                self.restore()
            self.status_text = "Disabled"
            return self.status_text

        if not connected or not has_video or fps <= 1.0:
            if self.active_switch and restore_on_stop:
                self.restore()
            self.status_text = "Waiting for video"
            return self.status_text

        allowed: set[int] = set()
        for part in str(allowed_str or "").split(","):
            part = part.strip()
            if part.isdigit():
                allowed.add(int(part))

        target_hz = self._pick_target_hz(fps, allowed)
        if target_hz is None:
            self.status_text = f"No enabled mode for {fps:.3f} fps"
            return self.status_text

        dev = self._find_mpv_display()
        if not dev:
            self.status_text = "Display not found"
            return self.status_text

        if self.active_switch and self.active_switch[0] != dev and restore_on_stop:
            self.restore()

        short_dev = dev.lstrip("\\.")
        cur_hz = self._get_current_hz(dev)
        if cur_hz == target_hz:
            self.status_text = f"{short_dev}: {target_hz} Hz"
            return self.status_text

        if time.time() - self.last_switch_ts < 3.0:
            return self.status_text

        if dev not in self.original_rates and cur_hz is not None:
            self.original_rates[dev] = cur_hz

        if self._set_hz(dev, target_hz):
            self.active_switch = (dev, target_hz)
            self.status_text = f"{short_dev}: {cur_hz} Hz -> {target_hz} Hz"
        else:
            self.status_text = f"Failed switching to {target_hz} Hz"
        return self.status_text


class WindowsHDRController:
    """Toggles Windows HDR (Advanced Color) on the monitor containing mpv."""

    def __init__(self):
        self.original_hdr: dict[str, bool] = {}
        self.active_hdr: dict[str, bool] = {}
        self.last_switch_ts = 0.0
        self.status_text = "Windows HDR OFF"

    def _find_mpv_target_id(self) -> tuple[str | None, object | None, int | None]:
        """Return (gdi_device_name, adapter_luid, target_id) for the monitor containing mpv."""
        if os.name != "nt":
            return None, None, None
        try:
            import ctypes
            from ctypes import wintypes

            user32 = ctypes.windll.user32
            MONITOR_DEFAULTTOPRIMARY = 1
            MONITOR_DEFAULTTONEAREST = 2

            class RECT(ctypes.Structure):
                _fields_ = [("left", wintypes.LONG), ("top", wintypes.LONG), ("right", wintypes.LONG), ("bottom", wintypes.LONG)]

            class MONITORINFOEXW(ctypes.Structure):
                _fields_ = [
                    ("cbSize", wintypes.DWORD),
                    ("rcMonitor", RECT),
                    ("rcWork", RECT),
                    ("dwFlags", wintypes.DWORD),
                    ("szDevice", wintypes.WCHAR * 32),
                ]

            found_hwnd = wintypes.HWND(0)

            @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
            def enum_cb(hwnd, _lparam):
                nonlocal found_hwnd
                if not user32.IsWindowVisible(hwnd):
                    return True
                cls_buf = ctypes.create_unicode_buffer(128)
                user32.GetClassNameW(hwnd, cls_buf, 128)
                if cls_buf.value.lower() == "mpv":
                    found_hwnd = hwnd
                    return False
                title_len = user32.GetWindowTextLengthW(hwnd)
                if title_len > 0:
                    t_buf = ctypes.create_unicode_buffer(title_len + 1)
                    user32.GetWindowTextW(hwnd, t_buf, title_len + 1)
                    if t_buf.value.endswith(" - mpv") or t_buf.value == "mpv":
                        found_hwnd = hwnd
                        return False
                return True

            user32.EnumWindows(enum_cb, 0)
            hmon = user32.MonitorFromWindow(found_hwnd, MONITOR_DEFAULTTONEAREST) if found_hwnd else user32.MonitorFromWindow(0, MONITOR_DEFAULTTOPRIMARY)
            if not hmon:
                return None, None, None

            mi = MONITORINFOEXW()
            mi.cbSize = ctypes.sizeof(MONITORINFOEXW)
            user32.GetMonitorInfoW.argtypes = [wintypes.HMONITOR, ctypes.POINTER(MONITORINFOEXW)]
            user32.GetMonitorInfoW.restype = wintypes.BOOL
            if not user32.GetMonitorInfoW(hmon, ctypes.byref(mi)):
                return None, None, None
            dev_name = mi.szDevice

            QDC_ONLY_ACTIVE_PATHS = 0x00000002
            DISPLAYCONFIG_DEVICE_INFO_GET_SOURCE_NAME = 1

            class LUID(ctypes.Structure):
                _fields_ = [("LowPart", wintypes.DWORD), ("HighPart", wintypes.LONG)]

            class DISPLAYCONFIG_PATH_SOURCE_INFO(ctypes.Structure):
                _fields_ = [("adapterId", LUID), ("id", wintypes.UINT), ("modeInfoIdx", wintypes.UINT), ("statusFlags", wintypes.UINT)]

            class DISPLAYCONFIG_RATIONAL(ctypes.Structure):
                _fields_ = [("Numerator", wintypes.UINT), ("Denominator", wintypes.UINT)]

            class DISPLAYCONFIG_PATH_TARGET_INFO(ctypes.Structure):
                _fields_ = [
                    ("adapterId", LUID), ("id", wintypes.UINT), ("modeInfoIdx", wintypes.UINT),
                    ("outputTechnology", wintypes.UINT), ("rotation", wintypes.UINT), ("scaling", wintypes.UINT),
                    ("refreshRate", DISPLAYCONFIG_RATIONAL), ("scanLineOrdering", wintypes.UINT),
                    ("targetAvailable", wintypes.BOOL), ("statusFlags", wintypes.UINT),
                ]

            class DISPLAYCONFIG_PATH_INFO(ctypes.Structure):
                _fields_ = [("sourceInfo", DISPLAYCONFIG_PATH_SOURCE_INFO), ("targetInfo", DISPLAYCONFIG_PATH_TARGET_INFO), ("flags", wintypes.UINT)]

            class DISPLAYCONFIG_MODE_INFO(ctypes.Structure):
                _fields_ = [("infoType", wintypes.UINT), ("id", wintypes.UINT), ("adapterId", LUID), ("raw", ctypes.c_byte * 48)]

            class DISPLAYCONFIG_DEVICE_INFO_HEADER(ctypes.Structure):
                _fields_ = [("type", wintypes.UINT), ("size", wintypes.UINT), ("adapterId", LUID), ("id", wintypes.UINT)]

            class DISPLAYCONFIG_SOURCE_DEVICE_NAME(ctypes.Structure):
                _fields_ = [("header", DISPLAYCONFIG_DEVICE_INFO_HEADER), ("viewGdiDeviceName", wintypes.WCHAR * 32)]

            num_paths = wintypes.UINT()
            num_modes = wintypes.UINT()
            if user32.GetDisplayConfigBufferSizes(QDC_ONLY_ACTIVE_PATHS, ctypes.byref(num_paths), ctypes.byref(num_modes)) != 0:
                return dev_name, None, None

            paths = (DISPLAYCONFIG_PATH_INFO * num_paths.value)()
            modes = (DISPLAYCONFIG_MODE_INFO * num_modes.value)()
            if user32.QueryDisplayConfig(QDC_ONLY_ACTIVE_PATHS, ctypes.byref(num_paths), paths, ctypes.byref(num_modes), modes, None) != 0:
                return dev_name, None, None

            for i in range(num_paths.value):
                src = DISPLAYCONFIG_SOURCE_DEVICE_NAME()
                src.header.type = DISPLAYCONFIG_DEVICE_INFO_GET_SOURCE_NAME
                src.header.size = ctypes.sizeof(DISPLAYCONFIG_SOURCE_DEVICE_NAME)
                src.header.adapterId = paths[i].sourceInfo.adapterId
                src.header.id = paths[i].sourceInfo.id
                if user32.DisplayConfigGetDeviceInfo(ctypes.byref(src.header)) == 0:
                    if src.viewGdiDeviceName == dev_name:
                        return dev_name, paths[i].targetInfo.adapterId, int(paths[i].targetInfo.id)
        except Exception:
            pass
        return None, None, None

    def _get_hdr_enabled(self, adapter_id, target_id: int) -> bool | None:
        if os.name != "nt" or adapter_id is None or target_id is None:
            return None
        try:
            import ctypes
            from ctypes import wintypes

            DISPLAYCONFIG_DEVICE_INFO_GET_ADVANCED_COLOR_INFO = 9

            class DISPLAYCONFIG_DEVICE_INFO_HEADER(ctypes.Structure):
                _fields_ = [("type", wintypes.UINT), ("size", wintypes.UINT), ("adapterId", type(adapter_id)), ("id", wintypes.UINT)]

            class DISPLAYCONFIG_GET_ADVANCED_COLOR_INFO(ctypes.Structure):
                _fields_ = [
                    ("header", DISPLAYCONFIG_DEVICE_INFO_HEADER),
                    ("value", wintypes.UINT),
                    ("colorEncoding", wintypes.UINT),
                    ("bitsPerColorChannel", wintypes.UINT),
                ]

            info = DISPLAYCONFIG_GET_ADVANCED_COLOR_INFO()
            info.header.type = DISPLAYCONFIG_DEVICE_INFO_GET_ADVANCED_COLOR_INFO
            info.header.size = ctypes.sizeof(DISPLAYCONFIG_GET_ADVANCED_COLOR_INFO)
            info.header.adapterId = adapter_id
            info.header.id = target_id
            if ctypes.windll.user32.DisplayConfigGetDeviceInfo(ctypes.byref(info.header)) == 0:
                return bool(info.value & 0x2)
        except Exception:
            pass
        return None

    def _set_hdr_enabled(self, adapter_id, target_id: int, enable: bool) -> bool:
        if os.name != "nt" or adapter_id is None or target_id is None:
            return False
        try:
            import ctypes
            from ctypes import wintypes

            DISPLAYCONFIG_DEVICE_INFO_SET_ADVANCED_COLOR_STATE = 10

            class DISPLAYCONFIG_DEVICE_INFO_HEADER(ctypes.Structure):
                _fields_ = [("type", wintypes.UINT), ("size", wintypes.UINT), ("adapterId", type(adapter_id)), ("id", wintypes.UINT)]

            class DISPLAYCONFIG_SET_ADVANCED_COLOR_STATE(ctypes.Structure):
                _fields_ = [
                    ("header", DISPLAYCONFIG_DEVICE_INFO_HEADER),
                    ("value", wintypes.UINT),
                ]

            state = DISPLAYCONFIG_SET_ADVANCED_COLOR_STATE()
            state.header.type = DISPLAYCONFIG_DEVICE_INFO_SET_ADVANCED_COLOR_STATE
            state.header.size = ctypes.sizeof(DISPLAYCONFIG_SET_ADVANCED_COLOR_STATE)
            state.header.adapterId = adapter_id
            state.header.id = target_id
            state.value = 1 if enable else 0
            return ctypes.windll.user32.DisplayConfigSetDeviceInfo(ctypes.byref(state.header)) == 0
        except Exception:
            return False

    def set_mode(self, want_hdr: bool) -> str:
        dev, adapter_id, target_id = self._find_mpv_target_id()
        if not dev or adapter_id is None or target_id is None:
            self.status_text = "Display not found"
            return self.status_text

        short_dev = dev.lstrip("\\.")
        cur = self._get_hdr_enabled(adapter_id, target_id)
        if cur is None:
            self.status_text = f"{short_dev}: HDR unsupported"
            return self.status_text

        if dev not in self.original_hdr:
            self.original_hdr[dev] = cur

        if cur == want_hdr:
            self.active_hdr[dev] = want_hdr
            self.status_text = f"{short_dev}: Windows HDR {'ON' if want_hdr else 'OFF'}"
            return self.status_text

        if time.time() - self.last_switch_ts < 2.5:
            return self.status_text

        self.last_switch_ts = time.time()
        if self._set_hdr_enabled(adapter_id, target_id, want_hdr):
            self.active_hdr[dev] = want_hdr
            self.status_text = f"{short_dev}: Windows HDR {'ON' if want_hdr else 'OFF'}"
        else:
            self.status_text = f"{short_dev}: Failed toggling Windows HDR"
        return self.status_text

    def restore(self) -> None:
        dev, adapter_id, target_id = self._find_mpv_target_id()
        if dev and dev in self.original_hdr and adapter_id is not None and target_id is not None:
            orig = self.original_hdr.pop(dev)
            cur = self._get_hdr_enabled(adapter_id, target_id)
            if cur is not None and cur != orig:
                self._set_hdr_enabled(adapter_id, target_id, orig)

    def refresh_status(self) -> str:
        dev, adapter_id, target_id = self._find_mpv_target_id()
        if not dev or adapter_id is None or target_id is None:
            return self.status_text
        short_dev = dev.lstrip("\\.")
        cur = self._get_hdr_enabled(adapter_id, target_id)
        if cur is not None:
            self.status_text = f"{short_dev}: Windows HDR {'ON' if cur else 'OFF'}"
        return self.status_text

class State:
    def __init__(self):
        self.lock = threading.Lock()
        self.config = load_config()
        self.profiles = load_profiles()
        self.saved_settings = load_saved_settings()
        self.ipc = MPVIPC(self.config.get("pipe", DEFAULT_PIPE))
        self.sysmon = SystemMonitor()
        self.refresh_ctrl = RefreshRateController()
        self.hdr_ctrl = WindowsHDRController()
        self.perf: dict = {}
        self.props: dict = {}
        self.last_good_props: dict = {}
        self.connected = False
        self.last_error = ""
        self.signal = "Unknown"
        self.last_signal = "Unknown"
        self.last_applied_signal = None
        self.last_poll_ms = 0
        self.poll_thread: threading.Thread | None = None
        self.stop = threading.Event()
        self.last_auto_profile = None
        self._saved_settings_applied = False
        self._wanted_tmm = None
        self._wanted_dither = self.saved_settings.get("dither") if isinstance(self.saved_settings, dict) else None
        self._wanted_trc = self.saved_settings.get("target-trc") if isinstance(self.saved_settings, dict) else None
        self._wanted_peak = self.saved_settings.get("target-peak") if isinstance(self.saved_settings, dict) else None
    def snapshot(self) -> dict:
        with self.lock:
            props = dict(self.props)
            # Ensure UI settings are always present for frontend restore.
            for k, dv in (
                ("ui_stretch_fill", "no"),
                ("ui_gamut_auto", "no"),
                ("ui_refresh_auto", "no"),
                ("ui_refresh_rates", "23,24,50,59,60"),
                ("ui_refresh_restore", "yes"),
                ("ui_hdr_mode", "tonemap"),
                ("ui_hdr_output", "no"),
                ("ui_target_trc", "bt.1886"),
            ):
                if k not in props and isinstance(self.saved_settings, dict) and k in self.saved_settings:
                    props[k] = self.saved_settings[k]
                if k not in props:
                    props[k] = dv
            return {
                "connected": self.connected,
                "pipe": self.config.get("pipe"),
                "mpv_conf_path": self.config.get("mpv_conf_path"),
                "auto_apply_profiles": self.config.get("auto_apply_profiles", True),
                "signal": self.signal,
                "last_auto_profile": self.last_auto_profile,
                "props": props,
                "perf": dict(self.perf),
                "profiles": self.profiles,
                "last_poll_ms": self.last_poll_ms,
                "server_time": now_ms(),
            }

    def _get_number_prop(self, name: str, default: float = 0.0) -> float:
        # Prefer cached/polled prop, then query mpv directly.
        with self.lock:
            val = self.props.get(name)
        if val is None:
            val = self.ipc.get_property(name)
            if val is not None:
                with self.lock:
                    self.props[name] = val
        try:
            if val is None or val == "":
                return default
            return float(val)
        except Exception:
            return default

    def apply_mask_settings(self, settings: dict) -> list[dict[str, Any]]:
        """Apply total mask percentages using mpv scale/pan (reliable). Margins are always cleared."""
        def _f(name, default=0.0):
            try:
                return max(0.0, min(0.49, float(settings.get(name, default))))
            except Exception:
                return default
        top = _f("video-margin-ratio-top", 0.0)
        bottom = _f("video-margin-ratio-bottom", 0.0)
        left = _f("video-margin-ratio-left", 0.0)
        right = _f("video-margin-ratio-right", 0.0)
        stretch_mode = normalize_setting_value("ui_stretch_fill", settings.get("ui_stretch_fill", self.saved_settings.get("ui_stretch_fill", "no") if isinstance(self.saved_settings, dict) else "no"))

        unmasked_w = 1.0 - (left + right)
        unmasked_h = 1.0 - (top + bottom)
        if unmasked_w <= 0.01 or unmasked_h <= 0.01:
            return [{"name": "mask", "value": None, "result": {"error": "invalid_mask_range"}}]

        # Output AR from actual mpv window/osd dimensions (fallback 16:9)
        osd_w = self._get_number_prop("osd-width", 0.0)
        osd_h = self._get_number_prop("osd-height", 0.0)
        output_ar = (osd_w / osd_h) if (osd_w > 10 and osd_h > 10) else (16.0 / 9.0)

        # Video AR for non-stretch fit (prefer video-params/aspect, fallback to output_ar)
        video_ar = self._get_number_prop("video-params/aspect", 0.0)
        if video_ar <= 0.1:
            dw = self._get_number_prop("video-params/dw", 0.0)
            dh = self._get_number_prop("video-params/dh", 0.0)
            if dw > 0 and dh > 0:
                video_ar = dw / dh
        if video_ar <= 0.1:
            video_ar = output_ar

        # Account for mpv's pre-fitted base rectangle inside the output panel.
        aspect_override = "no"
        base_w = min(1.0, video_ar / output_ar)
        base_h = min(1.0, output_ar / video_ar)

        if stretch_mode == "yes":
            # Stretch X and Y independently so the video fills the exact unmasked opening.
            scale_x = unmasked_w / max(0.01, base_w)
            scale_y = unmasked_h / max(0.01, base_h)
            final_w = unmasked_w
            final_h = unmasked_h
        else:
            scale = min(unmasked_w / max(0.01, base_w), unmasked_h / max(0.01, base_h))
            scale_x = scale
            scale_y = scale
            final_w = base_w * scale
            final_h = base_h * scale

        # mpv pans relative to the scaled video dimensions, not the screen panel.
        pan_x = (left - right) / (2.0 * max(0.01, final_w))
        pan_y = (top - bottom) / (2.0 * max(0.01, final_h))

        cmds = [
            # Always clear margins; masking is done via scale/pan.
            ("video-margin-ratio-left", 0.0),
            ("video-margin-ratio-right", 0.0),
            ("video-margin-ratio-top", 0.0),
            ("video-margin-ratio-bottom", 0.0),
            ("keepaspect", "yes"),
            ("video-aspect-override", aspect_override),
            ("video-scale-x", scale_x),
            ("video-scale-y", scale_y),
            ("video-pan-x", pan_x),
            ("video-pan-y", pan_y),
        ]
        results = []
        mask_prop_names = {"video-margin-ratio-left", "video-margin-ratio-right", "video-margin-ratio-top", "video-margin-ratio-bottom"}
        for name, value in cmds:
            res = self.ipc.set_property(name, value)
            results.append({"name": name, "value": value, "result": res})
            if name not in mask_prop_names and res.get("error") == "success":
                with self.lock:
                    self.props[name] = value
        # Keep UI state values (total mask sliders) as source of truth.
        with self.lock:
            self.props["ui_stretch_fill"] = stretch_mode
            self.props["video-margin-ratio-top"] = top
            self.props["video-margin-ratio-bottom"] = bottom
            self.props["video-margin-ratio-left"] = left
            self.props["video-margin-ratio-right"] = right
            self.props["video-aspect-override"] = normalize_setting_value("video-aspect-override", aspect_override)
        return results

    def apply_settings(self, settings: dict) -> list:
        results = []
        mask_keys = {"video-margin-ratio-top","video-margin-ratio-bottom","video-margin-ratio-left","video-margin-ratio-right"}
        has_mask_related = any(k in settings for k in (mask_keys | {"ui_stretch_fill"}))

        # 1. Process UI-only flags first so background pollers immediately see updated state
        has_hdr_ui_change = False
        for k, v in settings.items():
            if k in UI_SETTINGS:
                v = normalize_setting_value(k, v)
                with self.lock:
                    self.saved_settings[k] = v
                    self.props[k] = v
                if k in ("ui_hdr_mode", "ui_hdr_output"):
                    has_hdr_ui_change = True
                results.append({"name": k, "value": v, "result": {"error": "stored_ui_setting"}})

        if has_hdr_ui_change:
            with self.lock:
                cur_mode = normalize_setting_value("ui_hdr_mode", self.props.get("ui_hdr_mode") or self.saved_settings.get("ui_hdr_mode", "tonemap"))
                cur_out = normalize_setting_value("ui_hdr_output", self.props.get("ui_hdr_output") or self.saved_settings.get("ui_hdr_output", "no"))
            self.hdr_ctrl.set_mode((cur_mode == "passthrough") or (cur_out == "yes"))

        # 2. Apply mpv properties (ensure hint-mode is set before target-trc, and target-peak is applied last)
        priority = {
            "target-colorspace-hint": 0,
            "target-colorspace-hint-mode": 1,
            "target-trc": 2,
            "target-prim": 3,
            "target-peak": 99,
        }
        ordered_items = sorted(settings.items(), key=lambda kv: priority.get(kv[0], 50))
        for k, v in ordered_items:
            if k not in MANAGED_PROPS:
                continue
            v = normalize_setting_value(k, v)
            if k not in MANAGED_PROPS:
                continue
            if k in mask_keys:
                # store mask value locally; actual mpv application is done via apply_mask_settings()
                with self.lock:
                    self.props[k] = v
                results.append({"name": k, "value": v, "result": {"error": "stored_mask_setting"}})
                continue
            res = self.ipc.set_option(k, v)
            results.append({"name": k, "value": v, "result": res})
            with self.lock:
                if k == "tone-mapping-mode":
                    self._wanted_tmm = v
                    self.props[k] = v
                elif k == "dither":
                    self._wanted_dither = v
                    self.props[k] = v
                elif k == "target-trc":
                    self._wanted_trc = v
                    self.props[k] = v
                elif k == "target-peak":
                    self._wanted_peak = v
                    self.props[k] = v
                elif res.get("error") == "success":
                    self.props[k] = v
        if has_mask_related:

            # Use current merged mask/UI values (settings may be partial)
            merged = {}
            with self.lock:
                merged.update(self.saved_settings or {})
                merged.update(self.props or {})
            merged.update({k: normalize_setting_value(k, v) for k, v in settings.items() if k in (mask_keys | UI_SETTINGS)})
            results.extend(self.apply_mask_settings(merged))
            with self.lock:
                for mk in mask_keys:
                    if mk in merged:
                        self.props[mk] = merged[mk]
                for uk in UI_SETTINGS:
                    if uk in merged:
                        self.props[uk] = merged[uk]
                        self.saved_settings[uk] = merged[uk]
        return results

    def poll_loop(self):
        while not self.stop.is_set():
            try:
                self._poll_once()
            except Exception as e:
                with self.lock:
                    self.last_error = str(e)
            self.stop.wait(1.0)

    def _poll_once(self):
        if not self.ipc.connected:
            self.ipc.connect()
        props = self.ipc.get_all() if self.ipc.connected else {}
        connected = bool(self.ipc.connected)
        # Consider connected if command channel works; some props may be None when idle.
        signal = normalize_signal(props) if connected else "Unknown"
        auto_applied = None
        with self.lock:
            prev_props = dict(self.props or {})
            self.connected = connected
            self.props = props if connected else dict(prev_props)
            # Preserve mask slider values (source of truth is WebUI; we apply them via scale/pan transform).
            for mk in ("video-margin-ratio-top","video-margin-ratio-bottom","video-margin-ratio-left","video-margin-ratio-right"):
                if mk in prev_props and prev_props.get(mk) is not None:
                    self.props[mk] = prev_props.get(mk)
                elif isinstance(self.saved_settings, dict) and mk in self.saved_settings:
                    self.props[mk] = self.saved_settings.get(mk)
            if connected and props:
                # Preserve UI-only settings
                for uk in UI_SETTINGS:
                    if uk in prev_props and prev_props.get(uk) is not None:
                        self.props[uk] = prev_props.get(uk)
                    elif isinstance(self.saved_settings, dict) and uk in self.saved_settings:
                        self.props[uk] = self.saved_settings.get(uk)
                # Also preserve keepaspect/aspect override if we recently set them and mpv reports odd sentinel values.
                if "video-aspect-override" in self.props:
                    self.props["video-aspect-override"] = normalize_setting_value("video-aspect-override", self.props.get("video-aspect-override"))
                if "keepaspect" in self.props:
                    self.props["keepaspect"] = normalize_setting_value("keepaspect", self.props.get("keepaspect"))
                if self._wanted_tmm is not None:
                    self.props["tone-mapping-mode"] = self._wanted_tmm
                if self._wanted_dither is not None:
                    self.props["dither"] = self._wanted_dither
                if self._wanted_trc is not None:
                    self.props["target-trc"] = self._wanted_trc
                if self._wanted_peak is not None:
                    self.props["target-peak"] = self._wanted_peak
                if self.props.get("target-contrast") in (None, "", "auto") and isinstance(self.saved_settings, dict):
                    saved_tc = self.saved_settings.get("target-contrast")
                    if saved_tc not in (None, "", "auto"):
                        self.props["target-contrast"] = saved_tc
                self.last_good_props = dict(self.props)
            # When mpv isn't connected, keep showing saved settings so UI reflects what will be applied.
            if not connected and (not self.props) and isinstance(self.saved_settings, dict) and self.saved_settings:
                self.props = dict(self.saved_settings)
            self.last_signal = self.signal
            self.signal = signal
            self.last_poll_ms = now_ms()
            auto_enabled = self.config.get("auto_apply_profiles", True)
            rules = (self.profiles.get("auto_rules") or {})
            profiles = {p.get("id"): p for p in self.profiles.get("profiles", []) if isinstance(p, dict)}

        # Apply saved WebUI settings once when mpv connects (preferred over auto profile defaults).
        if connected:
            with self.lock:
                should_apply_saved = (not self._saved_settings_applied) and isinstance(self.saved_settings, dict) and len(self.saved_settings) > 0
            if should_apply_saved:
                self.apply_settings(self.saved_settings)
                self.ipc.set_property("sid", "no")
                with self.lock:
                    self._saved_settings_applied = True
                    self.props["sid"] = "no"
                    self.last_auto_profile = {"signal": signal, "profile": "Saved WebUI settings", "at": now_ms()}
            elif not self._saved_settings_applied:
                self.ipc.set_property("sid", "no")
                with self.lock:
                    self._saved_settings_applied = True
                    self.props["sid"] = "no"

        # Re-apply mask transform when a new file loads or output dimensions change (scale/pan depends on osd/video AR).
        if connected and props:
            prev_w = prev_props.get("osd-width")
            prev_h = prev_props.get("osd-height")
            cur_w = props.get("osd-width")
            cur_h = props.get("osd-height")
            prev_path = prev_props.get("path")
            cur_path = props.get("path")
            dims_changed = (cur_w, cur_h) != (prev_w, prev_h) and cur_w not in (None, 0, "") and cur_h not in (None, 0, "")
            file_changed = cur_path != prev_path and cur_path not in (None, "")
            if file_changed:
                self.ipc.set_property("sid", "no")
                with self.lock:
                    self.props["sid"] = "no"
                    merged = dict(self.saved_settings or {})
                if merged:
                    self.apply_settings(merged)
            elif dims_changed:
                with self.lock:
                    merged = {}
                    merged.update(self.saved_settings or {})
                    merged.update(self.props or {})
                has_any = any(k in merged for k in ("video-margin-ratio-top","video-margin-ratio-bottom","video-margin-ratio-left","video-margin-ratio-right","ui_stretch_fill","ui_screen_ar"))
                if has_any:
                    self.apply_mask_settings(merged)

        # Update Windows display refresh rate for the monitor containing mpv
        with self.lock:
            rr_auto = str(self.props.get("ui_refresh_auto") or self.saved_settings.get("ui_refresh_auto") or "no").lower() == "yes"
            rr_rates = str(self.props.get("ui_refresh_rates") or self.saved_settings.get("ui_refresh_rates") or "23,24,50,59,60")
            rr_restore = str(self.props.get("ui_refresh_restore") or self.saved_settings.get("ui_refresh_restore") or "yes").lower() == "yes"
        fps_val = safe_float(props.get("container-fps"), 0.0) or safe_float(props.get("estimated-vf-fps"), 0.0) or 0.0
        has_vid = bool(props.get("width") or props.get("height")) if connected else False
        rr_status = self.refresh_ctrl.update(rr_auto, rr_rates, rr_restore, connected, fps_val, has_vid)

        # Sample CPU/GPU & 10-minute drop counters
        vo_drops = int(props.get("frame-drop-count") or 0) if connected else 0
        dec_drops = int(props.get("decoder-frame-drop-count") or 0) if connected else 0
        mistimed = int(props.get("mistimed-frame-count") or 0) if connected else 0
        perf_sample = self.sysmon.sample(vo_drops, dec_drops + mistimed)
        perf_sample["refresh_status"] = rr_status
        perf_sample["hdr_status"] = self.hdr_ctrl.refresh_status()
        with self.lock:
            self.perf = perf_sample

        # Auto-switch target-prim for HDR / BT.2020 vs SDR / BT.709 when ui_gamut_auto is enabled
        if connected and signal != "Unknown":
            with self.lock:
                gamut_auto = str(self.props.get("ui_gamut_auto") or self.saved_settings.get("ui_gamut_auto") or "no").lower() == "yes"
                cur_prim = str(self.props.get("target-prim") or "").lower()
                src_prim = str(self.props.get("video-params/primaries") or "").lower()
            if gamut_auto:
                is_hdr_or_2020 = signal in ("HDR10 / PQ", "Dolby Vision", "HLG") or src_prim == "bt.2020"
                want_prim = "bt.2020" if is_hdr_or_2020 else "bt.709"
                if cur_prim != want_prim:
                    self.ipc.set_option("target-prim", want_prim)
                    with self.lock:
                        self.props["target-prim"] = want_prim

        # Auto-apply on signal change (only when no saved settings file is being used)
        if connected and auto_enabled and signal != "Unknown" and signal != self.last_applied_signal:
            with self.lock:
                has_saved = bool(self.saved_settings)
            if not has_saved:
                target_pid = rules.get(signal)
                prof = profiles.get(target_pid) if target_pid else None
                if prof and isinstance(prof.get("settings"), dict):
                    self.apply_settings(prof["settings"])
                    with self.lock:
                        self.last_applied_signal = signal
                        self.last_auto_profile = {"signal": signal, "profile": prof.get("name", target_pid), "at": now_ms()}

STATE = State()

def read_body(handler: BaseHTTPRequestHandler) -> bytes:
    length = int(handler.headers.get("Content-Length") or 0)
    if length <= 0:
        return b""
    return handler.rfile.read(length)


def json_response(handler: BaseHTTPRequestHandler, status: int, obj) -> None:
    data = json.dumps(obj, ensure_ascii=False).encode("utf-8")
    handler.send_response(status)
    handler.send_header("Content-Type", "application/json; charset=utf-8")
    handler.send_header("Content-Length", str(len(data)))
    handler.send_header("Cache-Control", "no-store")
    handler.end_headers()
    handler.wfile.write(data)


def text_response(handler: BaseHTTPRequestHandler, status: int, text: str, content_type="text/plain; charset=utf-8") -> None:
    data = text.encode("utf-8")
    handler.send_response(status)
    handler.send_header("Content-Type", content_type)
    handler.send_header("Content-Length", str(len(data)))
    handler.send_header("Cache-Control", "no-store")
    handler.end_headers()
    handler.wfile.write(data)

def mpv_conf_update(conf_path: str, settings: dict) -> dict:
    p = Path(conf_path)
    p.parent.mkdir(parents=True, exist_ok=True)
    original = p.read_text(encoding="utf-8", errors="replace") if p.exists() else ""
    lines = original.splitlines()
    # Map property -> conf key (mostly same; a few mpv names map directly)
    key_map = {k: k for k in MANAGED_PROPS}
    # mpv.conf uses option names without quotes generally; booleans yes/no ok.
    remaining = {key_map[k]: v for k, v in settings.items() if k in key_map}
    out = []
    seen = set()
    key_re = re.compile(r"^\s*([A-Za-z0-9_\-]+)\s*=\s*(.*)$")
    for line in lines:
        m = key_re.match(line)
        if not m:
            out.append(line)
            continue
        key = m.group(1).strip()
        if key in remaining:
            val = remaining[key]
            if val is None or val == "":
                # remove option by skipping it
                seen.add(key)
                continue
            out.append(f"{key}={format_conf_value(val)}")
            seen.add(key)
        else:
            out.append(line)
    # append missing keys under a managed block
    missing = [(k, remaining[k]) for k in remaining.keys() if k not in seen and remaining[k] not in (None, "")]
    if missing:
        if out and out[-1].strip() != "":
            out.append("")
        out.append("# --- MPV WebUI managed settings ---")
        for k, v in missing:
            out.append(f"{k}={format_conf_value(v)}")
    new_text = "\n".join(out).rstrip() + "\n"
    # backup
    backup_path = None
    if p.exists():
        backup_path = str(p.with_suffix(p.suffix + f".bak-{time.strftime('%Y%m%d-%H%M%S')}"))
        Path(backup_path).write_text(original, encoding="utf-8")
    p.write_text(new_text, encoding="utf-8")
    return {"ok": True, "path": str(p), "backup": backup_path, "written": len(missing) + len(seen)}


def format_conf_value(v):
    if isinstance(v, bool):
        return "yes" if v else "no"
    if isinstance(v, float):
        # keep reasonable precision, strip trailing zeros
        s = f"{v:.6f}".rstrip("0").rstrip(".")
        return s or "0"
    return str(v)

HTML_PAGE = r'''<!doctype html>
<html lang="en" data-theme="dark">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<meta name="color-scheme" content="dark light">
<title>Holocron</title>
<link rel="icon" href="/favicon.ico" type="image/x-icon">
<style>
:root {
  --bg:#07090d; --bg-glow:#0e1724; --surface:#0e1218; --surface2:#0a0d12; --raised:#141922; --raised2:#1b222e; --well:#06080b;
  --line:rgba(255,255,255,.075); --line2:rgba(255,255,255,.14);
  --text:#f1f5f9; --muted:#94a3b8; --engrave:#64748b; --faint:#475569;
  --cyan:#38bdf8; --cyan-hi:#7dd3fc; --cyan-soft:rgba(56,189,248,.14); --cyan-glow:rgba(56,189,248,.35);
  --accent:#f59e0b; --accent-hi:#fbbf24; --accent-ink:#1a1205; --accent-soft:rgba(245,158,11,.14); --accent-glow:rgba(245,158,11,.35);
  --s-frame:#f59e0b; --s-curve:#38bdf8; --s-target:#38bdf8;
  --curve:#38bdf8; --ref:rgba(255,255,255,.22); --grid:rgba(255,255,255,.05); --axis:#64748b;
  --good:#34d399; --warn:#fbbf24; --serious:#fb923c; --critical:#f87171; --info:#38bdf8;
  --r:#ff7a6e; --g:#5fdb86; --b:#7aa6ff;
  --bevel:rgba(255,255,255,.06); --shadow:0 16px 36px rgba(0,0,0,.55);
  --track:rgba(255,255,255,.10);
  --mono:"JetBrains Mono", ui-monospace, "Cascadia Mono", Consolas, Menlo, monospace;
  --fam:"Inter", "Segoe UI Variable Text", "Segoe UI", system-ui, -apple-system, sans-serif;
}
:root[data-accent="lavender"] { --accent:#b79af0; --accent-hi:#d3c0ff; --accent-ink:#140d1f; --accent-soft:rgba(183,154,240,.13); --accent-glow:rgba(183,154,240,.40); --curve:#c3a6f7; --s-curve:#8d6fc4; }
:root[data-accent="aqua"] { --accent:#63d0c8; --accent-hi:#9df0e8; --accent-ink:#081514; --accent-soft:rgba(99,208,200,.13); --accent-glow:rgba(99,208,200,.40); --curve:#7adfd8; --s-curve:#3caea5; }
:root[data-accent="blue"] { --accent:#6aa8f7; --accent-hi:#a8cbff; --accent-ink:#08111d; --accent-soft:rgba(106,168,247,.13); --accent-glow:rgba(106,168,247,.40); --curve:#84b8fb; --s-curve:#4a86d6; }
:root[data-accent="green"] { --accent:#79c98b; --accent-hi:#b0e8bc; --accent-ink:#08130b; --accent-soft:rgba(121,201,139,.13); --accent-glow:rgba(121,201,139,.40); --curve:#8fdaa0; --s-curve:#4ea862; }
* { box-sizing:border-box; }
html { -webkit-text-size-adjust:100%; }
body { margin:0; min-height:100vh; color:var(--text); background:var(--bg);
  background-image:radial-gradient(1100px 520px at 12% -8%, var(--bg-glow), transparent 70%); background-attachment:fixed;
  font:14px/1.45 var(--fam); -webkit-font-smoothing:antialiased; overflow-x:hidden; }
button,input,select { font:inherit; color:inherit; }
.num { font-variant-numeric:tabular-nums; font-family:var(--mono); }
.mono { font-family:var(--mono); }
.muted { color:var(--muted); }
:focus-visible { outline:2px solid var(--accent); outline-offset:2px; }
header { position:sticky; top:0; z-index:30; display:grid; grid-template-columns:minmax(0,1fr) auto minmax(0,1fr); align-items:center; gap:10px; min-height:66px;
  padding:16px max(16px, env(safe-area-inset-right)) 8px max(16px, env(safe-area-inset-left));
  background:color-mix(in srgb, var(--bg) 84%, transparent); backdrop-filter:blur(14px) saturate(1.2); -webkit-backdrop-filter:blur(14px) saturate(1.2);
  border-bottom:1px solid var(--line); }
.hl { display:flex; align-items:center; gap:12px; min-width:0; flex-wrap:wrap; }
.hr { display:flex; align-items:center; gap:10px; justify-content:flex-end; min-width:0; flex-wrap:wrap; }
.brand { display:flex; align-items:center; gap:10px; flex:none; }
.mark { width:38px; height:38px; flex:none; position:relative; overflow:visible; background:none; box-shadow:none; }
.mark img, .mark svg { width:100%; height:100%; display:block; }
.wordmark { font-size:14px; font-weight:700; letter-spacing:.2px; white-space:nowrap; }
.wordmark span { color:var(--muted); font-weight:600; margin-left:4px; }
.status-pill { display:inline-flex; align-items:center; gap:8px; padding:5px 10px; border-radius:999px; background:var(--raised); border:1px solid var(--line); color:var(--muted); font-size:12px; min-width:0; }
.dot { width:8px; height:8px; border-radius:50%; background:var(--faint); box-shadow:0 0 0 3px rgba(255,255,255,.03); flex:none; }
.dot.ok { background:var(--good); box-shadow:0 0 0 3px rgba(76,195,138,.12); }
.dot.bad { background:var(--critical); box-shadow:0 0 0 3px rgba(239,90,90,.12); }
.signal-pill { display:inline-flex; align-items:center; gap:8px; padding:5px 10px; border-radius:999px; background:var(--surface2); border:1px solid var(--line); font-size:12px; color:var(--text); min-width:0; white-space:nowrap; }
.signal-pill .k { color:var(--muted); }
.ptabs { display:flex; gap:2px; background:var(--raised); border:1px solid var(--line); border-radius:12px; padding:3px; flex:none; overflow:auto; max-width:100%; }
.ptabs button { border:0; background:transparent; color:var(--muted); font-size:13px; font-weight:650; height:30px; padding:0 14px; border-radius:9px; cursor:pointer; white-space:nowrap; }
.ptabs button.on { background:var(--surface); color:var(--text); box-shadow:0 1px 3px rgba(0,0,0,.25), 0 0 0 1px var(--line2); }
.search { display:flex; align-items:center; gap:8px; min-width:220px; max-width:340px; flex:1 1 220px; background:var(--surface2); border:1px solid var(--line2); border-radius:10px; padding:0 10px; height:36px; }
.search input { background:transparent; border:0; outline:none; width:100%; min-width:0; color:var(--text); font-size:13px; }
.search .icon { color:var(--engrave); font-size:13px; }
.btn { border:1px solid var(--line2); background:var(--raised); color:var(--text); height:34px; padding:0 12px; border-radius:10px; cursor:pointer; font-size:12px; font-weight:650; transition:all .14s ease; }
.btn:hover { background:var(--raised2); }
.btn.primary { background:var(--cyan-soft); border-color:rgba(56,189,248,.55); color:var(--cyan-hi); box-shadow:0 0 14px rgba(56,189,248,.16); }
.btn.ghost { background:transparent; }
.btn.small { height:28px; padding:0 9px; border-radius:8px; font-size:11px; }
.wrap { max-width:1360px; margin:0 auto; padding:20px 20px 48px; }
.page { display:none; min-height: calc(100vh - 140px); }
.page.active { display:block; }
.grid { display:grid; grid-template-columns: minmax(0, 1.05fr) minmax(0, 1fr); gap:18px; align-items:start; }
.grid.single { max-width:960px; margin:0 auto; grid-template-columns: minmax(0, 1fr); }
.sticky-col { position:sticky; top:84px; display:flex; flex-direction:column; gap:18px; }
@media (max-width: 1120px) { .grid { grid-template-columns:1fr; } .sticky-col { position:static; } header { grid-template-columns:1fr; height:auto; } .hr{justify-content:flex-start;} .ptabs{order:3;} }
.card { background:linear-gradient(180deg, rgba(255,255,255,.035) 0%, rgba(255,255,255,.01) 100%), var(--surface); border:1px solid var(--line); border-radius:14px; box-shadow:var(--shadow), inset 0 1px 0 var(--bevel); overflow:hidden; transition:border-color .15s ease; }
.card:hover { border-color:var(--line2); }
.card .hd { display:flex; align-items:center; justify-content:space-between; gap:12px; padding:14px 18px 11px; border-bottom:1px solid var(--line); }
.card .hd h2 { margin:0; font-size:13px; font-weight:700; letter-spacing:.25px; color:var(--text); }
.card .hd .sub { margin-top:3px; font-size:12px; color:var(--muted); }
.card .hd .val { font-family:var(--mono) !important; font-size:12px !important; font-weight:600; color:var(--cyan-hi) !important; background:var(--well); border:1px solid var(--line2); padding:3px 9px !important; border-radius:7px; white-space:nowrap; }
.card .bd { padding:16px 18px; }
.stack { display:flex; flex-direction:column; gap:18px; }
.section-title { font-size:11px; font-weight:750; letter-spacing:.7px; text-transform:uppercase; color:var(--engrave); margin:0 0 10px; }
.subtabs { display:flex; gap:6px; flex-wrap:wrap; margin-bottom:14px; }
.pill { border:1px solid var(--line2); background:var(--raised); color:var(--muted); padding:7px 14px; border-radius:9px; font-size:12px; font-weight:600; cursor:pointer; transition:all .14s ease; }
.pill:hover { background:var(--raised2); color:var(--text); }
.pill.on { background:var(--cyan-soft); color:var(--cyan-hi); border-color:rgba(56,189,248,.55); box-shadow:0 0 14px rgba(56,189,248,.16); }
.pillrow { display:flex; flex-wrap:wrap; gap:8px; }
.control { padding:13px 0; border-bottom:1px solid var(--line); }
.control:last-child { border-bottom:0; padding-bottom:0; }
.control:first-of-type { padding-top:0; }
.control-head { display:flex; align-items:center; justify-content:space-between; gap:12px; margin-bottom:9px; }
.control-head .label { font-size:13px; font-weight:600; }
.control-head .desc { font-size:11px; color:var(--muted); margin-top:2px; }
.control-head .val { font-family:var(--mono); font-size:12px; font-weight:600; color:var(--cyan-hi); background:var(--well); border:1px solid var(--line2); padding:3px 9px; border-radius:7px; white-space:nowrap; }
.row { display:flex; align-items:center; gap:10px; }
.row.wrap { flex-wrap:wrap; }
.slider-wrap { display:flex; align-items:center; gap:8px; flex:1; min-width:0; }
input[type=range] { -webkit-appearance:none; appearance:none; width:100%; height:5px; border-radius:5px; background:linear-gradient(90deg, var(--cyan) 0%, var(--cyan) var(--pct,50%), var(--track) var(--pct,50%), var(--track) 100%); outline:none; }
input[type=range]::-webkit-slider-thumb { -webkit-appearance:none; width:16px; height:16px; border-radius:50%; background:var(--cyan-hi); border:2px solid #07090d; box-shadow:0 0 10px var(--cyan-glow); cursor:pointer; }
input[type=range]::-moz-range-thumb { width:16px; height:16px; border-radius:50%; background:var(--cyan-hi); border:2px solid #07090d; box-shadow:0 0 10px var(--cyan-glow); cursor:pointer; }
.nudge { width:28px; height:28px; border-radius:8px; border:1px solid var(--line2); background:var(--raised); color:var(--text); cursor:pointer; font-size:14px; line-height:1; flex:none; }
.nudge:hover { background:var(--raised2); }
.toggle { display:inline-flex; align-items:center; gap:10px; cursor:pointer; user-select:none; }
.toggle input { display:none; }
.switch { width:40px; height:22px; border-radius:999px; background:var(--raised2); border:1px solid var(--line2); position:relative; transition:.15s; flex:none; }
.switch::after { content:""; position:absolute; top:2px; left:2px; width:16px; height:16px; border-radius:50%; background:var(--muted); transition:.15s; }
.toggle input:checked + .switch { background:var(--cyan-soft); border-color:rgba(56,189,248,.55); box-shadow:0 0 12px rgba(56,189,248,.18); }
.toggle input:checked + .switch::after { left:20px; background:var(--cyan-hi); box-shadow:0 0 8px var(--cyan-glow); }
.toggle .tlabel { font-size:12px; color:var(--muted); }
.banner { display:flex; align-items:flex-start; justify-content:space-between; gap:12px; padding:10px 12px; border-radius:12px; background:rgba(91,154,230,.08); border:1px solid rgba(91,154,230,.22); color:#cfe2ff; margin-bottom:12px; }
.banner.warn { background:rgba(224,162,58,.08); border-color:rgba(224,162,58,.22); color:#f4deb0; }
.banner .title { font-size:12px; font-weight:700; }
.banner .txt { font-size:12px; color:inherit; opacity:.9; margin-top:2px; }
.kv { display:grid; grid-template-columns: minmax(120px, 180px) minmax(0,1fr); gap:8px 14px; font-size:12px; }
.kv .k { color:var(--muted); }
.kv .v { color:var(--text); font-family:var(--mono); word-break:break-word; }
.io-grid { display:grid; grid-template-columns:1fr 1fr; gap:14px; margin-bottom:16px; }
@media (max-width:760px){ .io-grid{ grid-template-columns:1fr; } }
.io-box { background:var(--surface2); border:1px solid var(--line); border-radius:14px; padding:14px 16px; }
.io-top { display:flex; align-items:center; justify-content:space-between; gap:10px; margin-bottom:10px; min-height:24px; }
.io-title { font-size:11px; font-weight:750; letter-spacing:.7px; text-transform:uppercase; color:var(--engrave); }
.io-source { font-size:11px; color:var(--muted); background:var(--raised); border:1px solid var(--line2); padding:3px 9px; border-radius:8px; max-width:210px; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }
.io-badge { display:inline-block; padding:2px 9px; border-radius:999px; font-size:11px; font-weight:750; letter-spacing:.3px; background:rgba(99,208,200,.14); border:1px solid rgba(99,208,200,.38); color:#7adfd8; }
.io-badge.sdr { background:rgba(255,255,255,.06); border-color:var(--line2); color:var(--muted); }
.io-hero { font-size:15px; font-weight:750; color:var(--text); margin-bottom:12px; letter-spacing:.1px; }
.io-kv { display:grid; grid-template-columns:115px minmax(0,1fr); gap:7px 12px; font-size:12px; }
.io-kv .k { color:var(--muted); text-decoration:underline dotted rgba(255,255,255,.18); text-underline-offset:3px; }
.io-kv .v { color:var(--text); font-family:var(--mono); word-break:break-word; }
.perf-list { display:grid; grid-template-columns:1fr auto; gap:14px 16px; align-items:center; font-size:14px; }
.perf-list .k { color:var(--muted); font-weight:500; }
.perf-list .v { color:var(--text); font-family:var(--mono); text-align:right; font-weight:500; }
.meter { display:flex; gap:16px; flex-wrap:wrap; align-items:flex-end; margin-bottom:14px; }
.meter .big { font-size:28px; font-weight:750; line-height:1; color:var(--text); }
.meter .unit { font-size:12px; color:var(--muted); margin-left:4px; }
.meter .label { font-size:11px; color:var(--muted); margin-top:4px; }
.meter .arrow { color:var(--engrave); font-size:20px; padding-bottom:8px; }
svg.chart { width:100%; height:auto; display:block; background:linear-gradient(180deg, rgba(255,255,255,.015), rgba(255,255,255,0)); border:1px solid var(--line); border-radius:12px; }
.legend { display:flex; gap:14px; flex-wrap:wrap; margin-top:10px; font-size:11px; color:var(--muted); }
.leg { display:flex; align-items:center; gap:6px; }
.sw { width:10px; height:10px; border-radius:3px; background:var(--accent); }
.note { font-size:11px; color:var(--muted); margin-top:8px; line-height:1.5; }
.list { display:flex; flex-direction:column; gap:8px; }
.list-item { display:flex; align-items:center; justify-content:space-between; gap:10px; padding:10px 12px; background:var(--surface2); border:1px solid var(--line); border-radius:12px; }
.list-item .name { font-size:13px; font-weight:650; }
.list-item .meta { font-size:11px; color:var(--muted); margin-top:2px; }
.list-item .actions { display:flex; gap:6px; align-items:center; flex-wrap:wrap; }
.star { border:0; background:transparent; color:var(--faint); cursor:pointer; font-size:16px; padding:0 4px; }
.star.on { color:var(--accent); }
.chip { display:inline-flex; align-items:center; gap:6px; padding:4px 8px; border-radius:999px; background:var(--raised); border:1px solid var(--line); font-size:11px; color:var(--muted); }
.field { display:flex; flex-direction:column; gap:6px; margin-bottom:12px; }
.field label { font-size:12px; color:var(--muted); font-weight:600; }
.field input[type=text], .field input[type=number], .field select, textarea {
  width:100%; background:var(--well); color:var(--text); border:1px solid var(--line2); border-radius:10px; padding:9px 10px; font-size:13px; min-width:0;
}
.field input[type=text]:focus, .field select:focus { outline:2px solid color-mix(in srgb, var(--accent) 35%, transparent); border-color:color-mix(in srgb, var(--accent) 40%, transparent); }
.inline { display:flex; gap:8px; align-items:center; }
.inline > * { flex:1; }
.inline > .btn, .inline > .nudge { flex:none; }
.hidden { display:none !important; }
.muted-box { padding:12px; border-radius:12px; background:var(--surface2); border:1px dashed var(--line2); color:var(--muted); font-size:12px; }
.two { display:grid; grid-template-columns:1fr 1fr; gap:10px; }
@media (max-width:700px){ .two{grid-template-columns:1fr;} .meter{gap:10px;} .search{max-width:none;} }
.footer-note { margin-top:16px; font-size:11px; color:var(--engrave); }
.kbd { font-family:var(--mono); font-size:10px; padding:1px 5px; border-radius:5px; border:1px solid var(--line2); background:var(--raised); color:var(--muted); }
.small-muted { font-size:11px; color:var(--muted); }
.danger { color:#ffb0a8; }
#accent-swatches { display:flex; gap:8px; flex-wrap:wrap; }
.swatch { width:24px; height:24px; border-radius:999px; border:2px solid transparent; cursor:pointer; box-shadow:inset 0 0 0 1px rgba(255,255,255,.18); }
.swatch.on { border-color:var(--text); box-shadow:0 0 0 2px color-mix(in srgb, var(--accent) 30%, transparent); }
.swatch[data-accent="amber"]{background:#e3ad5c;} .swatch[data-accent="lavender"]{background:#b79af0;} .swatch[data-accent="aqua"]{background:#63d0c8;} .swatch[data-accent="blue"]{background:#6aa8f7;} .swatch[data-accent="green"]{background:#79c98b;}
</style>
</head>
<body>
<header>
  <div class="hl">
    <div class="brand">
      <div class="mark" aria-hidden="true">
        <img src="/assets/holocron-logo.svg" alt="">
      </div>
      <div class="wordmark">Holocron</div>
    </div>
    <div class="status-pill" id="conn-pill" title="Connection to mpv IPC pipe">
      <span class="dot bad" id="conn-dot"></span>
      <span id="conn-text">Disconnected</span>
    </div>
    <div class="signal-pill" id="signal-pill"><span class="k">Signal</span> <span class="num" id="signal-text">-</span></div>
  </div>
  <nav class="ptabs" id="main-tabs" aria-label="Main sections">
    <button data-page="tone" class="on">Tone Mapping</button>
    <button data-page="aspect">Aspect</button>
    <button data-page="calibration">Processing</button>
    <button data-page="lut3d">Output</button>
    <button data-page="playback">Playback</button>
    <button data-page="info">Info</button>
  </nav>
  <div class="hr">
        <button class="btn" id="btn-save-settings" title="Save current settings to webui_settings.json">Save settings</button>
  </div>
</header>
<div class="wrap">
  <!-- TONE MAPPING PAGE -->
  <section class="page active" id="page-tone">
    <div class="grid">
      <div class="sticky-col">
        <div class="card" id="tone-telemetry-card">
          <div class="hd">
            <div>
              <h2>Live tone-mapping telemetry</h2>
              <div class="sub">Measured scene peak mapped to your screen target in real time (mpv/libplacebo).</div>
            </div>
            <div class="chip" id="tone-mode-chip">curve: <span class="num" id="chip-curve">spline</span></div>
          </div>
          <div class="bd">
            <div id="sdr-banner" class="banner warn hidden">
              <div>
                <div class="title">SDR is playing - tone mapping applies to HDR</div>
                <div class="txt">These controls are kept for HDR (PQ/HLG). You can still adjust them now; they'll take effect when HDR plays.</div>
              </div>
              <button class="btn small" id="btn-show-hdr-controls">Show HDR controls</button>
            </div>
            <div class="meter">
              <div>
                <div class="big" style="color:var(--accent-hi)"><span class="num" id="meter-src">-</span><span class="unit">nits</span></div>
                <div class="label">Mastering peak (source)</div>
              </div>
              <div class="arrow">&rarr;</div>
              <div>
                <div class="big" style="color:var(--cyan-hi)"><span class="num" id="meter-dst">-</span><span class="unit">nits</span></div>
                <div class="label">Mapped screen peak (target)</div>
              </div>
              <div style="margin-left:auto;text-align:right">
                <div class="small-muted">Signal</div>
                <div style="font-weight:700" id="meter-signal">Unknown</div>
                <div class="small-muted num" id="meter-format">-</div>
              </div>
            </div>
            <svg class="chart" id="tone-curve" viewBox="0 0 620 340" preserveAspectRatio="none" aria-label="Tone curve"></svg>
            <div class="legend">
              <div class="leg"><span class="sw" style="background:var(--curve)"></span>Active curve</div>
              <div class="leg"><span class="sw" style="background:var(--ref)"></span>Reference (no compression)</div>
              <div class="leg"><span class="sw" style="background:var(--s-target)"></span>Target peak</div>
              <div class="leg"><span class="sw" style="background:var(--s-frame)"></span>Source peak</div>
            </div>
            <div class="note" id="curve-note">Curve is a visual approximation of the selected mpv tone-mapping operator for the current target/source peak. mpv/libplacebo applies the actual mapping on-GPU.</div>
          </div>
        </div>
      </div>

      <div class="stack">
        <div class="card" id="tone-hdr-handling-card">
          <div class="hd">
            <div>
              <h2>HDR handling</h2>
              <div class="sub">Choose whether to pass HDR directly to the display or tone map using pixel shaders.</div>
            </div>
            <div class="val" id="val-ui_hdr_mode" style="font-family:var(--mono);font-size:12px;color:var(--accent-hi);white-space:nowrap;padding-top:2px;">Tone map HDR</div>
          </div>
          <div class="bd">
            <div class="control" data-search="hdr handling passthrough tone map pixel shaders output video in hdr format" data-prop="ui_hdr_mode" style="padding:0;">
              <div class="pillrow" id="hdr-handling-buttons">
                <button class="pill" type="button" id="btn-hdr-passthrough" data-mode="passthrough">Passthrough HDR to display</button>
                <button class="pill on" type="button" id="btn-hdr-tonemap" data-mode="tonemap">Tone map HDR</button>
              </div>
              <div id="hdr-output-format-wrap" style="margin-top:14px; padding-top:12px; border-top:1px solid var(--line);">
                <label class="toggle">
                  <input type="checkbox" id="inp-ui_hdr_output">
                  <span class="switch"></span>
                  <span class="tlabel">Output video in HDR format</span>
                </label>
              </div>
              <div class="small-muted" style="margin-top:10px;">Display state: <span class="mono" id="hdr-display-status">Windows HDR OFF</span></div>
            </div>
          </div>
        </div>

        <div class="card" id="tone-controls-card">
          <div class="hd">
            <div>
              <h2>Tone mapping controls</h2>
              <div class="sub">Changes apply immediately to mpv (next frame).</div>
            </div>
          </div>
          <div class="bd">
            <div class="subtabs" id="tone-subtabs">
              <button class="pill on" data-subtab="picture">Tone Mapping Parameters</button>
              <button class="pill" data-subtab="adaptation">Adaptation speed</button>
              <button class="pill" data-subtab="contrast">Contrast recovery</button>
            </div>

            <div id="tone-subtab-picture" class="tone-subtab">
              <div class="control" data-search="target peak brightness nits screen target-peak" data-prop="target-peak">
                <div class="control-head">
                  <div>
                    <div class="label">Target peak brightness</div>
                    <div class="desc">Your screen's real peak (nits). HDR is mapped down to this. Default 140 for a dim projector/cinema room.</div>
                  </div>
                  <div class="val"><span id="val-target-peak">140</span> nits</div>
                </div>
                <div class="row">
                  <button class="nudge" data-nudge="target-peak:-5">-</button>
                  <div class="slider-wrap"><input type="range" id="inp-target-peak" min="50" max="300" step="5" value="140"></div>
                  <button class="nudge" data-nudge="target-peak:5">+</button>
                </div>
              </div>
            </div>
          </div>
        </div>

        <div class="card" id="tone-curve-card">
          <div class="hd">
            <div>
              <h2>Tone mapping curve</h2>
              <div class="sub">How highlights roll off. <span class="mono">spline</span> is the default here; <span class="mono">bt.2390</span> is a smooth EETF-style roll-off.</div>
            </div>
            <div class="val" id="val-tone-mapping" style="font-family:var(--mono);font-size:12px;color:var(--accent-hi);white-space:nowrap;padding-top:2px;">spline</div>
          </div>
          <div class="bd">
            <div class="control" data-search="tone mapping curve operator bt2390 spline st2094 reinhard clip" data-prop="tone-mapping" style="padding:0;">
              <div class="pillrow" id="pills-tone-mapping">
                <button class="pill" data-value="bt.2390">bt.2390 (Luna)</button>
                <button class="pill on" data-value="spline">spline</button>
                <button class="pill" data-value="st2094-40">st2094-40</button>
                <button class="pill" data-value="reinhard">reinhard</button>
                <button class="pill" data-value="clip">clip</button>
              </div>
            </div>
          </div>
        </div>

        <div class="card" id="tone-gamut-card">
          <div class="hd">
            <div>
              <h2>Gamut mapping</h2>
              <div class="sub">How out-of-gamut colors are mapped into your display gamut.</div>
            </div>
            <div class="val" id="val-gamut-mapping-mode" style="font-family:var(--mono);font-size:12px;color:var(--accent-hi);white-space:nowrap;padding-top:2px;">perceptual</div>
          </div>
          <div class="bd">
            <div class="control" data-search="gamut mapping mode perceptual saturation desaturate clip color" data-prop="gamut-mapping-mode" style="padding:0;">
              <div class="pillrow" id="pills-gamut-mapping-mode">
                <button class="pill on" data-value="perceptual">perceptual</button>
                <button class="pill" data-value="saturation">saturation</button>
                <button class="pill" data-value="relative">relative</button>
                <button class="pill" data-value="desaturate">desaturate</button>
                <button class="pill" data-value="clip">clip</button>
              </div>
            </div>
          </div>
        </div>

        <div class="card" id="tone-params-card">
          <div class="hd">
            <div>
              <h2>Curve parameters</h2>
              <div class="sub">Fine-tune highlight roll-off and spline shape.</div>
            </div>
          </div>
          <div class="bd">
            <div class="control" data-search="tone mapping knee offset bt2390 shoulder" data-prop="tone-mapping-knee-offset">
              <div class="control-head">
                <div>
                  <div class="label">BT.2390 knee offset</div>
                  <div class="desc">Knee point offset for <span class="mono">bt.2390</span> (<span class="mono">tone-mapping-knee-offset</span>) - (Default 1.00)</div>
                </div>
                <div class="val" id="val-tone-mapping-knee-offset">1.00</div>
              </div>
              <div class="row">
                <button class="nudge" data-nudge="tone-mapping-knee-offset:-0.05">-</button>
                <div class="slider-wrap"><input type="range" id="inp-tone-mapping-knee-offset" min="0.5" max="2.0" step="0.05" value="1.0"></div>
                <button class="nudge" data-nudge="tone-mapping-knee-offset:0.05">+</button>
              </div>
            </div>

            <div class="control" data-search="tone mapping slope tuning spline" data-prop="tone-mapping-slope-tuning">
              <div class="control-head">
                <div>
                  <div class="label">Slope tuning</div>
                  <div class="desc">Spline tone-mapping slope tuning (<span class="mono">tone-mapping-slope-tuning</span>) - (Default 1.5)</div>
                </div>
                <div class="val" id="val-tone-mapping-slope-tuning">1.50</div>
              </div>
              <div class="row">
                <button class="nudge" data-nudge="tone-mapping-slope-tuning:-0.1">-</button>
                <div class="slider-wrap"><input type="range" id="inp-tone-mapping-slope-tuning" min="0" max="10" step="0.1" value="1.5"></div>
                <button class="nudge" data-nudge="tone-mapping-slope-tuning:0.1">+</button>
              </div>
            </div>

            <div class="control" data-search="tone mapping slope offset spline" data-prop="tone-mapping-slope-offset">
              <div class="control-head">
                <div>
                  <div class="label">Slope offset</div>
                  <div class="desc">Spline tone-mapping slope offset (<span class="mono">tone-mapping-slope-offset</span>) - (Default 0.2) / (Tuning setting 0.1)</div>
                </div>
                <div class="val" id="val-tone-mapping-slope-offset">0.20</div>
              </div>
              <div class="row">
                <button class="nudge" data-nudge="tone-mapping-slope-offset:-0.05">-</button>
                <div class="slider-wrap"><input type="range" id="inp-tone-mapping-slope-offset" min="0" max="1" step="0.05" value="0.2"></div>
                <button class="nudge" data-nudge="tone-mapping-slope-offset:0.05">+</button>
              </div>
            </div>

            <div class="control" data-search="tone mapping spline contrast" data-prop="tone-mapping-spline-contrast">
              <div class="control-head">
                <div>
                  <div class="label">Spline contrast</div>
                  <div class="desc">Spline contrast (<span class="mono">tone-mapping-spline-contrast</span>) - (Default 0.5) / (Tuning setting 0.95)</div>
                </div>
                <div class="val" id="val-tone-mapping-spline-contrast">0.50</div>
              </div>
              <div class="row">
                <button class="nudge" data-nudge="tone-mapping-spline-contrast:-0.05">-</button>
                <div class="slider-wrap"><input type="range" id="inp-tone-mapping-spline-contrast" min="0" max="1.5" step="0.05" value="0.5"></div>
                <button class="nudge" data-nudge="tone-mapping-spline-contrast:0.05">+</button>
              </div>
            </div>
          </div>
        </div>

        <div id="tone-subtab-adaptation" class="card tone-subtab hidden">
          <div class="bd">
              <div class="control" data-search="dynamic peak detection hdr compute peak" data-prop="hdr-compute-peak">
                <div class="control-head">
                  <div>
                    <div class="label">Dynamic peak detection</div>
                    <div class="desc">Compute scene peak dynamically (<span class="mono">hdr-compute-peak</span>) instead of relying only on static metadata.</div>
                  </div>
                  <div class="val" id="val-hdr-compute-peak">yes</div>
                </div>
                <label class="toggle"><input type="checkbox" id="inp-hdr-compute-peak" checked><span class="switch"></span><span class="tlabel">Enable dynamic peak detection</span></label>
              </div>

              <div class="control" data-search="peak percentile hdr-peak-percentile" data-prop="hdr-peak-percentile">
                <div class="control-head">
                  <div>
                    <div class="label">Peak percentile</div>
                    <div class="desc">Percentile used for detected peak. 100 = true max (can flicker); slightly lower is more stable.</div>
                  </div>
                  <div class="val" id="val-hdr-peak-percentile">99.95</div>
                </div>
                <div class="row">
                  <button class="nudge" data-nudge="hdr-peak-percentile:-0.1">-</button>
                  <div class="slider-wrap"><input type="range" id="inp-hdr-peak-percentile" min="90" max="100" step="0.01" value="99.95"></div>
                  <button class="nudge" data-nudge="hdr-peak-percentile:0.1">+</button>
                </div>
              </div>

              <div class="control" data-search="hdr peak decay rate adaptation speed" data-prop="hdr-peak-decay-rate">
                <div class="control-head">
                  <div>
                    <div class="label">Peak decay rate</div>
                    <div class="desc">How quickly the detected peak decays (<span class="mono">hdr-peak-decay-rate</span>).</div>
                  </div>
                  <div class="val" id="val-hdr-peak-decay-rate">20.0</div>
                </div>
                <div class="row">
                  <button class="nudge" data-nudge="hdr-peak-decay-rate:-1">-</button>
                  <div class="slider-wrap"><input type="range" id="inp-hdr-peak-decay-rate" min="1" max="100" step="0.1" value="20"></div>
                  <button class="nudge" data-nudge="hdr-peak-decay-rate:1">+</button>
                </div>
              </div>

              <div class="control" data-search="scene threshold low adaptation speed hdr-scene-threshold-low" data-prop="hdr-scene-threshold-low">
                <div class="control-head">
                  <div>
                    <div class="label">Scene change threshold (low)</div>
                    <div class="desc">Lower = more sensitive to scene changes. Controls how quickly the peak adapts down.</div>
                  </div>
                  <div class="val" id="val-hdr-scene-threshold-low">1.0</div>
                </div>
                <div class="row">
                  <button class="nudge" data-nudge="hdr-scene-threshold-low:-0.5">-</button>
                  <div class="slider-wrap"><input type="range" id="inp-hdr-scene-threshold-low" min="0" max="20" step="0.1" value="1.0"></div>
                  <button class="nudge" data-nudge="hdr-scene-threshold-low:0.5">+</button>
                </div>
              </div>

              <div class="control" data-search="scene threshold high adaptation speed hdr-scene-threshold-high" data-prop="hdr-scene-threshold-high">
                <div class="control-head">
                  <div>
                    <div class="label">Scene change threshold (high)</div>
                    <div class="desc">Higher = allows brightness to rise faster on bright scene changes.</div>
                  </div>
                  <div class="val" id="val-hdr-scene-threshold-high">3.0</div>
                </div>
                <div class="row">
                  <button class="nudge" data-nudge="hdr-scene-threshold-high:-0.5">-</button>
                  <div class="slider-wrap"><input type="range" id="inp-hdr-scene-threshold-high" min="0" max="20" step="0.1" value="3.0"></div>
                  <button class="nudge" data-nudge="hdr-scene-threshold-high:0.5">+</button>
                </div>
              </div>
            </div>
        </div>

        <div id="tone-subtab-contrast" class="card tone-subtab hidden">
          <div class="bd">
              <div class="control" data-search="contrast recovery preset hdr contrast smoothness" data-prop="hdr-contrast-recovery">
                <div class="control-head">
                  <div>
                    <div class="label">Contrast recovery presets</div>
                    <div class="desc">Sets <span class="mono">hdr-contrast-recovery</span> and <span class="mono">hdr-contrast-smoothness</span> together.</div>
                  </div>
                </div>
                <div class="pillrow" id="contrast-recovery-presets">
                  <button class="pill" data-recovery="0.0" data-smoothness="3.5">Disabled</button>
                  <button class="pill" data-recovery="0.15" data-smoothness="3.5">Log Very Low</button>
                  <button class="pill" data-recovery="0.30" data-smoothness="3.5">Log Low</button>
                  <button class="pill" data-recovery="0.40" data-smoothness="6.0">Log Low - Medium</button>
                  <button class="pill" data-recovery="0.50" data-smoothness="10.0">Log Medium</button>
                  <button class="pill" data-recovery="0.65" data-smoothness="14.0">Log Medium - High</button>
                  <button class="pill" data-recovery="0.80" data-smoothness="18.0">Log High</button>
                </div>
              </div>

              <div class="control" data-search="hdr contrast recovery highlight detail contrast" data-prop="hdr-contrast-recovery">
                <div class="control-head">
                  <div>
                    <div class="label">Contrast recovery</div>
                    <div class="desc">Restores local contrast lost during tone mapping (<span class="mono">hdr-contrast-recovery</span>). Higher can bring back highlight detail but may look harsh.</div>
                  </div>
                  <div class="val" id="val-hdr-contrast-recovery">0.00</div>
                </div>
                <div class="row">
                  <button class="nudge" data-nudge="hdr-contrast-recovery:-0.05">-</button>
                  <div class="slider-wrap"><input type="range" id="inp-hdr-contrast-recovery" min="0" max="2" step="0.05" value="0"></div>
                  <button class="nudge" data-nudge="hdr-contrast-recovery:0.05">+</button>
                </div>
              </div>

              <div class="control" data-search="hdr contrast smoothness recovery smooth" data-prop="hdr-contrast-smoothness">
                <div class="control-head">
                  <div>
                    <div class="label">Contrast smoothness</div>
                    <div class="desc">Controls how smoothly contrast recovery is applied (<span class="mono">hdr-contrast-smoothness</span>).</div>
                  </div>
                  <div class="val" id="val-hdr-contrast-smoothness">3.5</div>
                </div>
              <div class="row">
                <button class="nudge" data-nudge="hdr-contrast-smoothness:-0.5">-</button>
                <div class="slider-wrap"><input type="range" id="inp-hdr-contrast-smoothness" min="1" max="100" step="0.5" value="3.5"></div>
                <button class="nudge" data-nudge="hdr-contrast-smoothness:0.5">+</button>
              </div>
            </div>
          </div>
        </div>
      </div>
    </div>
  </section>
  <!-- ASPECT PAGE -->
  <section class="page" id="page-aspect">
    <div class="grid">
      <div class="sticky-col">
        <div class="card">
          <div class="hd">
            <div>
              <h2>Projector Screen Output</h2>
            </div>
          </div>
          <div class="bd">
            <svg class="chart" id="aspect-diagram" viewBox="0 0 720 467" preserveAspectRatio="xMidYMid meet" aria-label="Aspect diagram"></svg>
            <div class="legend">
              <div class="leg"><span class="sw" style="background:#3b414a"></span>Projector panel (16:9)</div>
              <div class="leg"><span class="sw" style="background:#111318"></span>Masked area</div>
              <div class="leg"><span class="sw" style="background:rgba(56,189,248,.22); border:1px solid rgba(56,189,248,.9)"></span>Active picture</div>
              <div class="leg"><span class="sw" style="background:rgba(91,154,230,.35)"></span>Black bars / crop region</div>
            </div>
            <div class="note" id="aspect-note">* "Strip Black Bars" uses mpv's <span class="mono">autocrop.lua</span> script-binding and does not crop active picture content.</div>
          </div>
        </div>
      </div>

      <div class="stack">
        <div class="card">
          <div class="hd">
            <div>
              <h2>Masking</h2>
              <div class="sub">Mask black borders in whole pixels from your 16:9 projector panel (<span class="mono" id="mask-panel-res">3840 × 2160</span>).</div>
            </div>
            <button class="btn small" id="btn-mask-clear">Clear masks</button>
          </div>
          <div class="bd">
            <div class="control" data-search="top mask margin video-margin-ratio-top border scale pan pixels" data-prop="video-margin-ratio-top">
              <div class="control-head">
                <div>
                  <div class="label">Top mask</div>
                  <div class="desc">Pixels masked from top edge.</div>
                </div>
                <div class="val" id="val-video-margin-ratio-top">0 px</div>
              </div>
              <div class="row">
                <button class="nudge" data-px-nudge="video-margin-ratio-top:-1">-</button>
                <div class="slider-wrap"><input type="range" id="inp-video-margin-ratio-top" data-px-edge="top" min="0" max="540" step="1" value="0"></div>
                <button class="nudge" data-px-nudge="video-margin-ratio-top:1">+</button>
              </div>
            </div>
            <div class="control" data-search="bottom mask margin video-margin-ratio-bottom border scale pan pixels" data-prop="video-margin-ratio-bottom">
              <div class="control-head">
                <div>
                  <div class="label">Bottom mask</div>
                  <div class="desc">Pixels masked from bottom edge.</div>
                </div>
                <div class="val" id="val-video-margin-ratio-bottom">0 px</div>
              </div>
              <div class="row">
                <button class="nudge" data-px-nudge="video-margin-ratio-bottom:-1">-</button>
                <div class="slider-wrap"><input type="range" id="inp-video-margin-ratio-bottom" data-px-edge="bottom" min="0" max="540" step="1" value="0"></div>
                <button class="nudge" data-px-nudge="video-margin-ratio-bottom:1">+</button>
              </div>
            </div>
            <div class="control" data-search="left mask margin video-margin-ratio-left border scale pan pixels" data-prop="video-margin-ratio-left">
              <div class="control-head">
                <div>
                  <div class="label">Left mask</div>
                  <div class="desc">Pixels masked from left edge.</div>
                </div>
                <div class="val" id="val-video-margin-ratio-left">0 px</div>
              </div>
              <div class="row">
                <button class="nudge" data-px-nudge="video-margin-ratio-left:-1">-</button>
                <div class="slider-wrap"><input type="range" id="inp-video-margin-ratio-left" data-px-edge="left" min="0" max="960" step="1" value="0"></div>
                <button class="nudge" data-px-nudge="video-margin-ratio-left:1">+</button>
              </div>
            </div>
            <div class="control" data-search="right mask margin video-margin-ratio-right border scale pan pixels" data-prop="video-margin-ratio-right">
              <div class="control-head">
                <div>
                  <div class="label">Right mask</div>
                  <div class="desc">Pixels masked from right edge.</div>
                </div>
                <div class="val" id="val-video-margin-ratio-right">0 px</div>
              </div>
              <div class="row">
                <button class="nudge" data-px-nudge="video-margin-ratio-right:-1">-</button>
                <div class="slider-wrap"><input type="range" id="inp-video-margin-ratio-right" data-px-edge="right" min="0" max="960" step="1" value="0"></div>
                <button class="nudge" data-px-nudge="video-margin-ratio-right:1">+</button>
              </div>
            </div>
          </div>
        </div>

        <div class="card">
          <div class="hd">
            <div>
              <h2>Stretch to fill</h2>
              <div class="sub">When off, native aspect is preserved (<span class="mono">video-aspect-override=no</span>). When on, image stretches to fill the unmasked screen opening.</div>
            </div>
            <div class="val" id="val-ui_stretch_fill" style="font-family:var(--mono);font-size:12px;color:var(--accent-hi);white-space:nowrap;">no</div>
          </div>
          <div class="bd">
            <div class="control" data-search="stretch fill anamorphic screen aspect" data-prop="ui_stretch_fill" style="padding:0;">
              <label class="toggle"><input type="checkbox" id="inp-ui_stretch_fill"><span class="switch"></span><span class="tlabel">Stretch to Fill</span></label>
            </div>
          </div>
        </div>

        <div class="card">
          <div class="hd">
            <div>
              <h2>Hardcoded black-bar removal</h2>
              <div class="sub">Uses <span class="mono">autocrop.lua</span> to detect and strip pure-black bars without cropping active picture content.</div>
            </div>
            <div class="val" id="val-video-crop" style="font-family:var(--mono);font-size:12px;color:var(--accent-hi);white-space:nowrap;">-</div>
          </div>
          <div class="bd">
            <div class="control" data-search="strip black bars autocrop crop reset remove letterbox" data-prop="video-crop" style="padding:0;">
              <div class="pillrow" style="align-items:center;">
                <button class="btn primary" id="btn-autocrop-none" style="margin:0;">None</button>
                <button class="btn" id="btn-autocrop" style="margin:0;">Remove black bars</button>
                <span class="small-muted">Current crop: <span class="mono" id="crop-readout">none</span></span>
              </div>
              <div class="small-muted" style="margin-top:12px;">Requires <span class="mono">autocrop.lua</span> installed in mpv scripts (see README). If missing, the button will have no effect.</div>
            </div>
          </div>
        </div>

        <div class="card">
          <div class="hd">
            <div>
              <h2>Subtitle margin lock</h2>
              <div class="sub">Keep subtitles inside the masked/margin area (<span class="mono">sub-use-margins</span>).</div>
            </div>
            <div class="val" id="val-sub-use-margins" style="font-family:var(--mono);font-size:12px;color:var(--accent-hi);white-space:nowrap;">yes</div>
          </div>
          <div class="bd">
            <div class="control" data-search="subtitle margins sub-use-margins subs" data-prop="sub-use-margins">
              <label class="toggle"><input type="checkbox" id="inp-sub-use-margins" checked><span class="switch"></span><span class="tlabel">Keep subtitles inside mask</span></label>
            </div>
          </div>
        </div>
      </div>
    </div>
  </section>
  <!-- CALIBRATION PAGE -->
  <section class="page" id="page-calibration">
    <div class="grid single">
      <div class="stack">
        <div class="card">
          <div class="hd">
            <div>
              <h2>Upscaling & sharpening</h2>
              <div class="sub">mpv <span class="mono">gpu-next</span> scaling controls. Changes apply live.</div>
            </div>
          </div>
          <div class="bd">
            <div class="control" data-search="scale luma upscaler ewa lanczos sharp jinc mitchell bilinear" data-prop="scale">
              <div class="control-head">
                <div>
                  <div class="label">Luma upscaler</div>
                  <div class="desc"><span class="mono">scale</span> - primary luma scaler. <span class="mono">ewa_lanczossharp</span> is a sharp Jinc-style option.</div>
                </div>
                <div class="val" id="val-scale">ewa_lanczossharp</div>
              </div>
              <div class="pillrow" id="pills-scale">
                <button class="pill" data-value="ewa_lanczossharp">ewa_lanczossharp (Jinc)</button>
                <button class="pill" data-value="ewa_lanczos">ewa_lanczos</button>
                <button class="pill" data-value="mitchell">mitchell</button>
                <button class="pill" data-value="bilinear">bilinear</button>
              </div>
            </div>

            <div class="control" data-search="cscale chroma upscaler ewa lanczos mitchell bilinear" data-prop="cscale">
              <div class="control-head">
                <div>
                  <div class="label">Chroma upscaler</div>
                  <div class="desc"><span class="mono">cscale</span> - chroma scaler (usually softer than luma is fine).</div>
                </div>
                <div class="val" id="val-cscale">ewa_lanczos</div>
              </div>
              <div class="pillrow" id="pills-cscale">
                <button class="pill" data-value="ewa_lanczos">ewa_lanczos</button>
                <button class="pill" data-value="mitchell">mitchell</button>
                <button class="pill" data-value="bilinear">bilinear</button>
                <button class="pill" data-value="catmull_rom">catmull_rom</button>
              </div>
            </div>
          </div>
        </div>

        <div class="card">
          <div class="hd">
            <div>
              <h2>Anti-ringing</h2>
              <div class="sub"><span class="mono">scale-antiring</span> - reduces ringing from sharp scalers. 0.7 is a common default.</div>
            </div>
            <div class="val" id="val-scale-antiring" style="font-family:var(--mono);font-size:12px;color:var(--accent-hi);white-space:nowrap;padding-top:2px;">0.70</div>
          </div>
          <div class="bd">
            <div class="control" data-search="scale antiring ringing scale-antiring" data-prop="scale-antiring" style="padding:0;">
              <div class="row">
                <button class="nudge" data-nudge="scale-antiring:-0.05">-</button>
                <div class="slider-wrap"><input type="range" id="inp-scale-antiring" min="0" max="1" step="0.05" value="0.7"></div>
                <button class="nudge" data-nudge="scale-antiring:0.05">+</button>
              </div>
            </div>
          </div>
        </div>

        <div class="card">
          <div class="hd">
            <div>
              <h2>Downscaler</h2>
              <div class="sub"><span class="mono">dscale</span> - used when scaling down.</div>
            </div>
            <div class="val" id="val-dscale" style="font-family:var(--mono);font-size:12px;color:var(--accent-hi);white-space:nowrap;padding-top:2px;">hermite</div>
          </div>
          <div class="bd">
            <div class="control" data-search="dscale downscaler downscaling" data-prop="dscale" style="padding:0;">
              <div class="pillrow" id="pills-dscale">
                <button class="pill" data-value="hermite">hermite</button>
                <button class="pill" data-value="mitchell">mitchell</button>
                <button class="pill" data-value="catmull_rom">catmull_rom</button>
                <button class="pill" data-value="lanczos">lanczos</button>
              </div>
            </div>
          </div>
        </div>

        <div class="card">
          <div class="hd">
            <div>
              <h2>Debanding</h2>
              <div class="sub">Reduces color banding in gradients.</div>
            </div>
          </div>
          <div class="bd">
            <div class="control" data-search="deband banding toggle" data-prop="deband">
              <div class="control-head">
                <div>
                  <div class="label">Debanding</div>
                  <div class="desc">Reduces color banding in gradients (useful on 8-bit sources or bad streams).</div>
                </div>
                <div class="val" id="val-deband">no</div>
              </div>
              <label class="toggle"><input type="checkbox" id="inp-deband"><span class="switch"></span><span class="tlabel">Enable debanding</span></label>
            </div>
            <div class="control" data-search="deband iterations quality" data-prop="deband-iterations">
              <div class="control-head">
                <div>
                  <div class="label">Deband iterations</div>
                  <div class="desc">More iterations = stronger debanding, more GPU cost.</div>
                </div>
                <div class="val" id="val-deband-iterations">1</div>
              </div>
              <div class="row">
                <button class="nudge" data-nudge="deband-iterations:-1">-</button>
                <div class="slider-wrap"><input type="range" id="inp-deband-iterations" min="1" max="4" step="1" value="1"></div>
                <button class="nudge" data-nudge="deband-iterations:1">+</button>
              </div>
            </div>
            <div class="control" data-search="deband threshold strength" data-prop="deband-threshold">
              <div class="control-head">
                <div>
                  <div class="label">Deband threshold</div>
                  <div class="desc">Strength threshold. Too high can blur detail.</div>
                </div>
                <div class="val" id="val-deband-threshold">32</div>
              </div>
              <div class="row">
                <button class="nudge" data-nudge="deband-threshold:-4">-</button>
                <div class="slider-wrap"><input type="range" id="inp-deband-threshold" min="16" max="64" step="4" value="32"></div>
                <button class="nudge" data-nudge="deband-threshold:4">+</button>
              </div>
            </div>
          </div>
        </div>

      </div>
    </div>
  </section>
  <!-- OUTPUT PAGE -->
  <section class="page" id="page-lut3d">
    <div class="grid single">
      <div class="stack">
        <div class="card">
          <div class="hd">
            <div>
              <h2>Gamma Controls</h2>
              <div class="sub">Output transfer (target-trc) and gamma adjustments.</div>
            </div>
          </div>
          <div class="bd">
            <div class="control" data-search="target trc transfer gamma output auto gamma2.2 bt.1886 srgb" data-prop="target-trc">
              <div class="control-head">
                <div>
                  <div class="label">Target TRC</div>
                  <div class="desc">Output transfer curve used by mpv (<span class="mono">target-trc</span>).</div>
                </div>
                <div class="val" id="val-target-trc">auto</div>
              </div>
              <div class="pillrow" id="pills-target-trc">
                <button class="pill" data-value="gamma2.2">Gamma 2.2</button>
                <button class="pill on" data-value="bt.1886">Gamma 2.4 (BT.1886)</button>
              </div>
            </div>
          </div>
        </div>

        <div class="card">
          <div class="hd">
            <div>
              <h2>Relative Gamma Adjustment</h2>
              <div class="sub">Fine-tune gamma response relative to the selected output transfer.</div>
            </div>
          </div>
          <div class="bd">
            <div class="control" data-search="gamma brightness midtones relative adjustment" data-prop="gamma">
              <div class="control-head">
                <div>
                  <div class="label">Gamma</div>
                  <div class="desc">Relative gamma adjustment (<span class="mono">--gamma</span>). Default 0.</div>
                </div>
                <div class="val" id="val-gamma">0</div>
              </div>
              <div class="row">
                <button class="nudge" data-nudge="gamma:-1">-</button>
                <div class="slider-wrap"><input type="range" id="inp-gamma" min="-100" max="100" step="1" value="0"></div>
                <button class="nudge" data-nudge="gamma:1">+</button>
              </div>
            </div>

            <div class="control" data-search="gamma factor multiplier pow" data-prop="gamma-factor">
              <div class="control-head">
                <div>
                  <div class="label">Gamma Factor</div>
                  <div class="desc">Gamma factor multiplier (<span class="mono">--gamma-factor</span>). Default 1.0.</div>
                </div>
                <div class="val" id="val-gamma-factor">1.00</div>
              </div>
              <div class="row">
                <button class="nudge" data-nudge="gamma-factor:-0.01">-</button>
                <div class="slider-wrap"><input type="range" id="inp-gamma-factor" min="0.1" max="2.0" step="0.01" value="1.0"></div>
                <button class="nudge" data-nudge="gamma-factor:0.01">+</button>
              </div>
            </div>
          </div>
        </div>

        <div class="card">
          <div class="hd">
            <div>
              <h2>Gamut Controls</h2>
              <div class="sub">Set output primaries.</div>
            </div>
          </div>
          <div class="bd">
            <div class="control" data-search="target primaries gamut bt709 bt2020 auto" data-prop="target-prim">
              <div class="control-head">
                <div>
                  <div class="label">Target gamut</div>
                  <div class="desc">Controls <span class="mono">target-prim</span>. Auto selects BT.2020 for HDR/BT.2020 and BT.709 for SDR.</div>
                </div>
                <div class="val" id="val-target-prim">auto</div>
              </div>
              <div class="pillrow" id="gamut-mode-buttons">
                <button class="pill" id="btn-gamut-auto" type="button">Auto</button>
                <button class="pill" id="btn-gamut-bt709" type="button">BT.709</button>
                <button class="pill" id="btn-gamut-bt2020" type="button">BT.2020</button>
              </div>
            </div>
          </div>
        </div>

        <div class="card">
          <div class="hd">
            <div>
              <h2>Refresh Rate Switching</h2>
              <div class="sub">Automatically matches Windows display refresh rate to video frame rate on mpv's active monitor.</div>
            </div>
          </div>
          <div class="bd">
            <div class="control" data-search="auto refresh rate hz frame rate switch" data-prop="ui_refresh_auto">
              <div class="control-head">
                <div>
                  <div class="label">Auto refresh rate</div>
                  <div class="desc">Switches the monitor containing mpv when video playback starts.</div>
                </div>
                <div class="val" id="val-ui_refresh_auto">no</div>
              </div>
              <label class="toggle"><input type="checkbox" id="inp-ui_refresh_auto"><span class="switch"></span><span class="tlabel">Enable automatic refresh-rate switching</span></label>
              <div class="small-muted" style="margin-top:8px;">Status: <span class="mono" id="refresh-status-text">Idle</span></div>
            </div>

            <div class="control" data-search="allowed refresh rates 23 24 25 29 30 50 59 60 hz" data-prop="ui_refresh_rates">
              <div class="control-head">
                <div>
                  <div class="label">Allowed refresh rates</div>
                  <div class="desc">Only selected refresh rates will be used. Unchecked rates fall back to a clean 2x multiple if enabled (e.g., 25 fps &rarr; 50 Hz).</div>
                </div>
                <div class="val" id="val-ui_refresh_rates">23, 24, 50, 59, 60 Hz</div>
              </div>
              <div class="pillrow" id="refresh-rate-pills">
                <button class="pill on" type="button" data-rate="23">23 Hz (23.976)</button>
                <button class="pill on" type="button" data-rate="24">24 Hz</button>
                <button class="pill" type="button" data-rate="25">25 Hz</button>
                <button class="pill" type="button" data-rate="29">29 Hz (29.97)</button>
                <button class="pill" type="button" data-rate="30">30 Hz</button>
                <button class="pill on" type="button" data-rate="50">50 Hz</button>
                <button class="pill on" type="button" data-rate="59">59 Hz (59.94)</button>
                <button class="pill on" type="button" data-rate="60">60 Hz</button>
              </div>
            </div>

            <div class="control" data-search="restore desktop refresh rate stop exit" data-prop="ui_refresh_restore">
              <div class="control-head">
                <div>
                  <div class="label">Restore rate when stopped</div>
                  <div class="desc">Returns the monitor to its original desktop refresh rate when playback stops or mpv closes.</div>
                </div>
                <div class="val" id="val-ui_refresh_restore">yes</div>
              </div>
              <label class="toggle"><input type="checkbox" id="inp-ui_refresh_restore" checked><span class="switch"></span><span class="tlabel">Restore original refresh rate on stop</span></label>
            </div>
          </div>
        </div>

        <div class="card">
          <div class="hd">
            <div>
              <h2>Dithering</h2>
              <div class="sub">Quantization dithering for output bit depth conversion (<span class="mono">vo=gpu-next</span>).</div>
            </div>
          </div>
          <div class="bd">
            <div class="control" data-search="dither depth bit auto no 8 10 12" data-prop="dither-depth">
              <div class="control-head">
                <div>
                  <div class="label">Dither depth</div>
                  <div class="desc">Target output bit depth (<span class="mono">dither-depth</span>). <span class="mono">auto</span> fits most setups; <span class="mono">no</span> disables dithering.</div>
                </div>
                <div class="val" id="val-dither-depth">auto</div>
              </div>
              <div class="pillrow" id="pills-dither-depth">
                <button class="pill on" data-value="auto">auto</button>
                <button class="pill" data-value="no">no</button>
                <button class="pill" data-value="8">8</button>
                <button class="pill" data-value="10">10</button>
                <button class="pill" data-value="12">12</button>
              </div>
            </div>

            <div class="control" data-search="dither algorithm fruit ordered error-diffusion no" data-prop="dither">
              <div class="control-head">
                <div>
                  <div class="label">Dithering algorithm</div>
                  <div class="desc">Sets <span class="mono">dither</span> (<span class="mono">fruit</span> = general purpose, <span class="mono">ordered</span> = lightweight, <span class="mono">error-diffusion</span> = high per-frame quality).</div>
                </div>
                <div class="val" id="val-dither">fruit</div>
              </div>
              <div class="pillrow" id="pills-dither">
                <button class="pill on" data-value="fruit">fruit</button>
                <button class="pill" data-value="ordered">ordered</button>
                <button class="pill" data-value="error-diffusion">error-diffusion</button>
                <button class="pill" data-value="no">no</button>
              </div>
            </div>

            <div class="control" data-search="error diffusion kernel sierra-lite floyd-steinberg atkinson" data-prop="error-diffusion">
              <div class="control-head">
                <div>
                  <div class="label">Error diffusion kernel</div>
                  <div class="desc">Kernel used when <span class="mono">dither=error-diffusion</span> is active (<span class="mono">error-diffusion</span>).</div>
                </div>
                <div class="val" id="val-error-diffusion">sierra-lite</div>
              </div>
              <div class="pillrow" id="pills-error-diffusion">
                <button class="pill on" data-value="sierra-lite">sierra-lite</button>
                <button class="pill" data-value="floyd-steinberg">floyd-steinberg</button>
                <button class="pill" data-value="atkinson">atkinson</button>
                <button class="pill" data-value="burkes">burkes</button>
                <button class="pill" data-value="simple">simple</button>
              </div>
            </div>
          </div>
        </div>

        <div class="card">
          <div class="hd">
            <div>
              <h2>Target contrast</h2>
              <div class="sub">Output contrast assumption used for dithering/black handling (<span class="mono">target-contrast</span>).</div>
            </div>
          </div>
          <div class="bd">
            <div class="control" data-search="target contrast dither auto inf" data-prop="target-contrast">
              <div class="control-head">
                <div>
                  <div class="label">Target contrast</div>
                  <div class="desc">Sets <span class="mono">target-contrast</span>. <span class="mono">auto</span> uses the detected/default contrast; higher values assume deeper black. <span class="mono">inf</span> disables output black compensation.</div>
                </div>
                <div class="val" id="val-target-contrast">auto</div>
              </div>
              <div class="row">
                <button class="nudge" data-nudge="target-contrast:-1">-</button>
                <div class="slider-wrap"><input type="range" id="inp-target-contrast" min="0" max="12" step="1" value="0"></div>
                <button class="nudge" data-nudge="target-contrast:1">+</button>
              </div>
            </div>
          </div>
        </div>

        <div class="card">
          <div class="hd">
            <div>
              <h2>3D LUT & color controls</h2>
              <div class="sub">Optional calibration LUT and basic picture adjustments.</div>
            </div>
          </div>
          <div class="bd">
            <div class="control" data-search="lut 3d cube calibration color lookup table" data-prop="lut">
              <div class="control-head">
                <div>
                  <div class="label">3D LUT (.cube)</div>
                  <div class="desc">Sets <span class="mono">lut</span> to a .cube file path. Clear to disable.</div>
                </div>
                <div class="val" id="val-lut">none</div>
              </div>
              <div class="inline">
                <input type="text" id="inp-lut" placeholder="C:\path\to\display.cube" spellcheck="false">
                <button class="btn" id="btn-apply-lut">Apply</button>
                <button class="btn" id="btn-clear-lut">Clear</button>
              </div>
              <div class="note">Path must be accessible to mpv on this PC. For GPU-next, mpv also supports <span class="mono">--lut</span> in config.</div>
            </div>
          </div>
        </div>

      </div>
    </div>
  </section>
  <!-- PLAYBACK PAGE -->
  <section class="page" id="page-playback">
    <div class="grid single">
      <div class="stack">
        <div class="card">
          <div class="hd">
            <div>
              <h2>HTPC playback & tracks</h2>
              <div class="sub">Minimal remote controls over the same IPC pipe.</div>
            </div>
          </div>
          <div class="bd">
            <div class="row wrap" style="margin-bottom:12px">
              <button class="btn" id="btn-seek-back">-30s</button>
              <button class="btn primary" id="btn-playpause">Play / Pause</button>
              <button class="btn" id="btn-seek-forward">+30s</button>
              <button class="btn" id="btn-ch-prev">Chapter Prev</button>
              <button class="btn" id="btn-ch-next">Chapter Next</button>
            </div>
            <div class="field">
              <label>Position</label>
              <input type="range" id="inp-seek" min="0" max="1000" value="0">
              <div class="row" style="justify-content:space-between; font-size:11px; color:var(--muted); margin-top:4px;">
                <span class="num" id="pos-time">0:00</span>
                <span class="num" id="dur-time">0:00</span>
              </div>
            </div>
            <div class="two">
              <div class="field">
                <label for="sel-aid">Audio track</label>
                <select id="sel-aid"></select>
              </div>
              <div class="field">
                <label for="sel-sid">Subtitle track</label>
                <select id="sel-sid"></select>
              </div>
            </div>
          </div>
        </div>
      </div>
    </div>
  </section>

  <!-- INFO PAGE -->
  <section class="page" id="page-info">
    <div class="grid single">
      <div class="stack">
        <div class="card">
          <div class="hd">
            <div>
              <h2>Input and Output state</h2>
              <div class="sub">Live movie stream metadata and tone-mapping state reported by mpv.</div>
            </div>
          </div>
          <div class="bd">
            <div class="io-grid" id="io-inspector" style="margin-bottom:0;"></div>
          </div>
        </div>

        <div class="card">
          <div class="hd">
            <div>
              <h2>Performance</h2>
              <div class="sub">Real-time frame timings, hardware load, and drop counters.</div>
            </div>
          </div>
          <div class="bd">
            <div class="perf-list" id="perf-panel"></div>
          </div>
        </div>
      </div>
    </div>
  </section>
</div>

<script>
(() => {
  const $ = (s, r=document) => r.querySelector(s);
  const $$ = (s, r=document) => Array.from(r.querySelectorAll(s));
  let _contrastPresetOverride = null; // {r,s,until}
  const _recentlySent = {}; // prop -> timestamp
  const state = {
    snapshot: null,
    props: {},
    connected: false,
    profilesData: {profiles:[], auto_rules:{}},
    pinned: JSON.parse(localStorage.getItem('mpvui.pinned') || '[]'),
    accent: localStorage.getItem('mpvui.accent') || 'amber',
    showHdrControls: false,
    changed: [],
    sending: new Set(),
    lastPatternWasActive: false,
    seekDragging: false,
  };

  function fmt(v, digits=2) {
    if (v === null || v === undefined || v === '' || Number.isNaN(Number(v))) return '-';
    const n = Number(v);
    if (!Number.isFinite(n)) return String(v);
    return n.toFixed(digits);
  }
  function fmtTrim(v, digits=4) {
    if (v === null || v === undefined || v === '' || Number.isNaN(Number(v))) return '-';
    const n = Number(v); if (!Number.isFinite(n)) return String(v);
    const s = n.toFixed(digits);
    return s.replace(/\.0+$/,'').replace(/(\.\d*?)0+$/,'$1').replace(/\.$/,'');
  }
  function escapeHtml(s) {
    return String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;', "'": '&#39;'}[c]));
  }
  function showToast(msg, bad=false) {
    let t = document.getElementById('toast');
    if (!t) {
      t = document.createElement('div');
      t.id = 'toast';
      t.style.cssText = 'position:fixed;bottom:18px;left:50%;transform:translateX(-50%);background:#1c1f24;color:#f3f1ed;padding:10px 14px;border:1px solid rgba(255,255,255,.08);border-radius:10px;box-shadow:0 10px 24px rgba(0,0,0,.35);z-index:9999;font-size:13px;opacity:0;transition:opacity .15s ease;pointer-events:none;max-width:min(92vw,560px);text-align:center;';
      document.body.appendChild(t);
    }
    t.textContent = String(msg ?? '');
    t.style.borderColor = bad ? 'rgba(255,107,107,.45)' : 'rgba(240,179,90,.35)';
    t.style.opacity = '1';
    clearTimeout(t._timer);
    t._timer = setTimeout(() => { t.style.opacity = '0'; }, 1800);
  }
  function fmtTime(sec) {
    sec = Number(sec || 0);
    if (!Number.isFinite(sec) || sec < 0) sec = 0;
    const h = Math.floor(sec/3600), m = Math.floor((sec%3600)/60), s = Math.floor(sec%60);
    if (h > 0) return h + ':' + String(m).padStart(2,'0') + ':' + String(s).padStart(2,'0');
    return m + ':' + String(s).padStart(2,'0');
  }
  function debounce(fn, ms) { let t; return (...a) => { clearTimeout(t); t = setTimeout(() => fn(...a), ms); }; }
  function throttle(fn, ms) { let last=0, t=null, lastArgs=null; return (...a) => { const now=Date.now(); lastArgs=a; const rem=ms-(now-last); if (rem<=0){ if(t){clearTimeout(t);t=null;} last=now; fn(...a);} else if(!t){ t=setTimeout(()=>{last=Date.now(); t=null; fn(...lastArgs);}, rem); } }; }

  async function api(path, opts={}) {
    const res = await fetch(path, {headers:{'Content-Type':'application/json'}, ...opts});
    const ct = res.headers.get('content-type') || '';
    if (ct.includes('application/json')) return await res.json();
    return {ok: res.ok, status: res.status, text: await res.text()};
  }

  const sendProp = throttle(async (name, value) => {
    try {
      state.sending.add(name);
      _recentlySent[name] = Date.now();
      // optimistic local update
      state.props[name] = value;
      const r = await api('/api/mpv/set', {method:'POST', body: JSON.stringify({name, value})});
      if (r && !r.ok && r.result && r.result.error && r.result.error !== 'mpv_not_connected') {
        showToast(`mpv rejected ${name}: ${r.result.error}`, true);
      }
      markChanged(name, value);
      render();
    } catch(e) { console.warn('set failed', name, e); }
    finally {
      setTimeout(() => state.sending.delete(name), 150);
      setTimeout(() => { if (Date.now() - (_recentlySent[name] || 0) >= 1800) delete _recentlySent[name]; }, 2000);
    }
  }, 30);

  async function sendCommand(command) {
    return api('/api/mpv/command', {method:'POST', body: JSON.stringify({command})});
  }


  function markChanged(name, value) {
    const entry = {name, value, at: Date.now()};
    state.changed = [entry, ...state.changed.filter(x => x.name !== name)].slice(0, 8);
    saveChanged();
    }
  function saveChanged() { /* session only */ }

  // --- navigation ---
  $$('#main-tabs button').forEach(btn => btn.addEventListener('click', () => {
    const tabs = document.getElementById('main-tabs');
    const tabsTop = tabs ? tabs.getBoundingClientRect().top + window.scrollY : 0;
    const scrollY = window.scrollY;
    $$('#main-tabs button').forEach(b => b.classList.toggle('on', b===btn));
    const page = btn.dataset.page;
    $$('.page').forEach(p => p.classList.toggle('active', p.id === 'page-' + page));
    // Keep viewport from jumping when switching between tabs of different heights.
    if (tabs) {
      const newTabsTop = tabs.getBoundingClientRect().top + window.scrollY;
      const delta = newTabsTop - tabsTop;
      if (Math.abs(delta) > 1) {
        window.scrollTo(0, Math.max(0, scrollY + delta));
      }
    }
  }));

  // --- accent ---
  function applyAccent(accent) {
    state.accent = accent;
    document.documentElement.dataset.accent = accent === 'amber' ? '' : accent;
    if (accent === 'amber') delete document.documentElement.dataset.accent;
    localStorage.setItem('mpvui.accent', accent);
    $$('.swatch').forEach(s => s.classList.toggle('on', s.dataset.accent === accent));
  }
  $$('.swatch').forEach(s => s.addEventListener('click', () => applyAccent(s.dataset.accent)));
  applyAccent(state.accent);

  // search removed


  // --- tone subtabs ---
  $$('#tone-subtabs .pill').forEach(btn => btn.addEventListener('click', () => {
    $$('#tone-subtabs .pill').forEach(b => b.classList.toggle('on', b===btn));
    const name = btn.dataset.subtab;
    $$('.tone-subtab').forEach(el => el.classList.toggle('hidden', el.id !== 'tone-subtab-' + name));
    ['tone-curve-card', 'tone-gamut-card', 'tone-params-card'].forEach(id => {
      const card = document.getElementById(id);
      if (card) card.classList.toggle('hidden', name !== 'picture');
    });
  }));

  function getPanelDims() {
    const p = state.props || {};
    const dw = Number(p['display-width'] || p['osd-width'] || 0);
    const dh = Number(p['display-height'] || p['osd-height'] || 0);
    return {
      w: dw > 10 ? Math.round(dw) : 3840,
      h: dh > 10 ? Math.round(dh) : 2160,
    };
  }

  // --- control wiring ---
  function bindControlEvents(root=document) {
    // pixel mask sliders (convert whole pixels <-> normalized margin ratio)
    $$('input[type=range][data-px-edge]', root).forEach(inp => {
      if (inp.dataset.bound) return; inp.dataset.bound = '1';
      const prop = inp.id.replace(/^inp-/, '');
      const isVertical = (inp.dataset.pxEdge === 'top' || inp.dataset.pxEdge === 'bottom');
      const handler = () => {
        const {w, h} = getPanelDims();
        const dim = isVertical ? h : w;
        const px = Math.max(0, Math.min(Number(inp.max), Math.round(Number(inp.value) || 0)));
        const ratio = +(px / dim).toFixed(6);
        _recentlySent[prop] = Date.now();
        state.props[prop] = ratio;
        setValLabel(prop, ratio);
        sendProp(prop, ratio);
        updateDerivedUI();
        renderAspectDiagram();
      };
      inp.addEventListener('pointerdown', () => { state.sending.add(prop); _recentlySent[prop] = Date.now(); });
      inp.addEventListener('pointerup', () => { _recentlySent[prop] = Date.now(); setTimeout(() => state.sending.delete(prop), 500); });
      inp.addEventListener('input', handler);
      inp.addEventListener('change', handler);
    });
    // pixel mask nudge buttons (±1 px)
    $$('[data-px-nudge]', root).forEach(btn => {
      if (btn.dataset.bound) return; btn.dataset.bound = '1';
      btn.addEventListener('click', () => {
        const [prop, deltaStr] = btn.dataset.pxNudge.split(':');
        const inp = document.getElementById('inp-' + prop);
        if (!inp) return;
        const min = Number(inp.min), max = Number(inp.max);
        const v = Math.min(max, Math.max(min, Math.round(Number(inp.value) || 0) + parseInt(deltaStr, 10)));
        inp.value = String(v);
        inp.dispatchEvent(new Event('input', {bubbles:true}));
        updateSliderFill(inp);
      });
    });

    // sliders
    $$('input[type=range][id^="inp-"], input[type=range][id^="pinned-inp-"]', root).forEach(inp => {
      if (inp.dataset.bound) return; inp.dataset.bound = '1';
      const prop = inp.id.replace(/^pinned-inp-/, '').replace(/^inp-/, '');
      const handler = () => {
        const v = parseSliderValue(inp);
        _recentlySent[prop] = Date.now();
        state.props[prop] = v;
        setValLabel(prop, v);
        sendProp(prop, v);
        updateDerivedUI();
        renderToneCurve();
      };
      inp.addEventListener('pointerdown', () => { state.sending.add(prop); _recentlySent[prop] = Date.now(); });
      inp.addEventListener('pointerup', () => { _recentlySent[prop] = Date.now(); setTimeout(() => state.sending.delete(prop), 500); });
      inp.addEventListener('input', handler);
      inp.addEventListener('change', handler);
    });
    // toggles
    $$('input[type=checkbox][id^="inp-"], input[type=checkbox][id^="pinned-inp-"]', root).forEach(inp => {
      if (inp.dataset.bound) return; inp.dataset.bound = '1';
      const prop = inp.id.replace(/^pinned-inp-/, '').replace(/^inp-/, '');
      if (prop === 'ui_hdr_output') return;
      inp.addEventListener('change', () => {
        const v = inp.checked ? 'yes' : 'no';
        state.props[prop] = v;
        setValLabel(prop, v);
        sendProp(prop, v);
        updateDerivedUI();
        renderToneCurve();
        if (prop === 'ui_stretch_fill') { renderAspectDiagram(); render(); }
      });
    });
    // nudge buttons
    $$('[data-nudge]', root).forEach(btn => {
      if (btn.dataset.bound) return; btn.dataset.bound='1';
      btn.addEventListener('click', () => {
        const [prop, deltaStr] = btn.dataset.nudge.split(':');
        const delta = Number(deltaStr);
        const inp = root.querySelector('#inp-' + CSS.escape(prop)) || root.querySelector('#pinned-inp-' + CSS.escape(prop)) || document.getElementById('inp-' + prop);
        if (!inp) return;
        const min = Number(inp.min), max = Number(inp.max), step = Number(inp.step || '1');
        let v = Number(inp.value);
        if (!Number.isFinite(v)) v = min;
        v = Math.min(max, Math.max(min, +(v + delta).toFixed(6)));
        // snap to step
        const decimals = (String(step).split('.')[1] || '').length;
        v = +v.toFixed(decimals);
        inp.value = String(v);
        inp.dispatchEvent(new Event('input', {bubbles:true}));
        updateSliderFill(inp);
      });
    });
    // pills
    $$('.pillrow[id^="pills-"], .pillrow[id^="pinned-pills-"]', root).forEach(row => {
      if (row.dataset.bound) return; row.dataset.bound='1';
      const prop = row.id.replace(/^pinned-pills-/, '').replace(/^pills-/, '');
      row.addEventListener('click', async (e) => {
        const b = e.target.closest('.pill[data-value]'); if (!b) return;
        // update both original and pinned rows for same prop
        $$(`[id="pills-${CSS.escape(prop)}"] .pill, [id="pinned-pills-${CSS.escape(prop)}"] .pill`).forEach(p => p.classList.toggle('on', p.dataset.value === b.dataset.value));
        const raw = b.dataset.value;
        const v = coerceValue(prop, raw);
        state.props[prop] = v;
        setValLabel(prop, raw);

        if (prop === 'ui_screen_ar') {
          // Presets prefill total mask sliders (top/bottom) and reset left/right to 0.0
          let top = 0, bottom = 0;
          if (raw === '2.35') { top = 0.1217; bottom = 0.1217; }
          else if (raw === '2.39') { top = 0.1281; bottom = 0.1281; }
          else { top = 0; bottom = 0; } // 16:9 / 1.7778
          const batch = {
            'ui_screen_ar': raw,
            'video-margin-ratio-top': top,
            'video-margin-ratio-bottom': bottom,
            'video-margin-ratio-left': 0,
            'video-margin-ratio-right': 0,
          };
          Object.assign(state.props, batch);
          await api('/api/mpv/set_batch', {method:'POST', body: JSON.stringify({settings: batch})});
          // update slider UI
          for (const [name, value] of [['video-margin-ratio-top',top],['video-margin-ratio-bottom',bottom],['video-margin-ratio-left',0],['video-margin-ratio-right',0]]) {
            const inp = document.getElementById('inp-' + name);
            if (inp) { inp.value = String(value); updateSliderFill(inp); }
            setValLabel(name, value);
          }
          // ensure visible selected state/label is correct even before next poll
          document.querySelectorAll('#pills-ui_screen_ar .pill').forEach(p => p.classList.toggle('on', p.dataset.value === raw));
          state.props['ui_screen_ar'] = raw;
          setValLabel('ui_screen_ar', raw);
          markChanged('screen preset', raw === '1.7778' ? '16:9' : raw + ':1');
          updateDerivedUI();
          renderAspectDiagram();
          render();
          return;
        }

        if (prop === 'target-trc') {
          const label = (raw === 'gamma2.2') ? 'Gamma 2.2' : 'Gamma 2.4 (BT.1886)';
          state.props['ui_target_trc'] = raw;
          state.props['target-trc'] = raw;
          _recentlySent['ui_target_trc'] = Date.now();
          _recentlySent['target-trc'] = Date.now();
          setValLabel('target-trc', label);
          const r = await api('/api/mpv/set_batch', {method:'POST', body: JSON.stringify({settings: {'ui_target_trc': raw, 'target-trc': raw}})});
          if (r && Array.isArray(r.applied)) {
            const bad = r.applied.find(x => x.name === 'target-trc' && x.result && x.result.error !== 'success' && x.result.error !== 'mpv_not_connected');
            if (bad) showToast(`mpv rejected target-trc: ${bad.result.error}`, true);
          }
          markChanged('target-trc', label);
          updateDerivedUI();
          renderToneCurve();
          return;
        }

        sendProp(prop, v);
        updateDerivedUI();
        renderToneCurve();
      });
    });
  }

  function coerceValue(prop, raw) {
    if (prop === 'target-contrast') {
      const s = String(raw).trim().toLowerCase();
      if (s === '' || s === 'auto' || s === 'inf') return s || 'auto';
      const n = Number(s);
      return Number.isFinite(n) ? n : s;
    }
    if (['video-aspect-override','ui_screen_ar','ui_stretch_fill','tone-mapping','gamut-mapping-mode','scale','cscale','dscale','lut','target-trc','target-prim','dither-depth','dither','error-diffusion'].includes(prop)) return String(raw);
    if (raw === 'yes' || raw === 'no') return raw;
    if (raw === '' || raw === null || raw === undefined) return '';
    const n = Number(raw);
    return Number.isFinite(n) ? n : raw;
  }
  const TARGET_CONTRAST_STEPS = ['auto', 100, 500, 800, 1000, 1500, 2500, 3500, 5000, 10000, 50000, 100000, 'inf'];
  function targetContrastToIndex(v) {
    const s = String(v ?? 'auto').trim().toLowerCase();
    if (s === '' || s === 'auto' || s === '0') return 0;
    if (s === 'inf' || s === 'infinity') return 12;
    const n = Number(s);
    if (!Number.isFinite(n)) return 0;
    let best = 0, bestD = Infinity;
    for (let i = 0; i < TARGET_CONTRAST_STEPS.length; i++) {
      const step = TARGET_CONTRAST_STEPS[i];
      if (typeof step !== 'number') continue;
      const d = Math.abs(step - n);
      if (d < bestD) { bestD = d; best = i; }
    }
    return best;
  }
  function targetContrastFromIndex(i) {
    const idx = Math.max(0, Math.min(12, Math.round(Number(i) || 0)));
    return TARGET_CONTRAST_STEPS[idx];
  }
  function parseSliderValue(inp) {
    const prop = inp.id.replace(/^pinned-inp-/, '').replace(/^inp-/, '');
    const v = Number(inp.value);
    if (prop === 'target-contrast') return targetContrastFromIndex(v);
    if (['target-peak','deband-iterations','deband-threshold','brightness','contrast','saturation','gamma','hue'].includes(prop)) return Math.round(v);
    return +v.toFixed(6);
  }
  function setValLabel(prop, value) {
    const el = document.getElementById('val-' + prop);
    if (!el) return;
    if (prop === 'ui_screen_ar') {
      const s = String(value);
      el.textContent = s === '2.35' ? '2.35:1' : (s === '2.39' ? '2.39:1' : '16:9');
      return;
    }
    if (prop === 'target-contrast') {
      const s = String(value ?? 'auto').trim().toLowerCase();
      if (s === '' || s === 'auto') { el.textContent = 'auto'; return; }
      if (s === 'inf' || s === 'infinity') { el.textContent = 'inf'; return; }
      const n = Number(s);
      el.textContent = Number.isFinite(n) ? String(n) : s;
      return;
    }
    if (prop === 'video-aspect-override') {
      const norm = normAspect(value);
      if (state.props) state.props[prop] = norm;
      el.textContent = norm;
      return;
    }
    let text = String(value);
    if (typeof value === 'number') {
      if (prop.startsWith('video-margin-ratio')) {
        const {w, h} = getPanelDims();
        const dim = (prop.endsWith('top') || prop.endsWith('bottom')) ? h : w;
        text = Math.round(value * dim) + ' px';
      }
      else if (prop === 'tone-mapping-knee-offset' || prop === 'scale-antiring' || prop === 'cscale-antiring' || prop === 'tone-mapping-slope-tuning' || prop === 'tone-mapping-slope-offset' || prop === 'tone-mapping-spline-contrast') text = fmtTrim(value, 2);
      else if (prop === 'hdr-peak-decay-rate') text = fmtTrim(value, 1);
      else if (prop === 'hdr-peak-percentile') text = fmtTrim(value, 3);
      else if (prop === 'hdr-scene-threshold-low' || prop === 'hdr-scene-threshold-high' || prop === 'hdr-contrast-smoothness') text = fmtTrim(value, 1);
      else if (prop === 'hdr-contrast-recovery') text = fmtTrim(value, 2);
      else if (prop === 'gamma-factor') text = fmtTrim(value, 2);
      else if (prop === 'gamma') text = String(Math.round(Number(value)));
      else if (prop === 'target-trc') text = String(value);
      else text = fmtTrim(value, 3);
    }
    if (prop === 'target-peak') text = String(value);
    el.textContent = text;
    // special mirror labels
    if (prop === 'target-peak') { const cal = document.getElementById('cal-target'); if (cal) cal.textContent = String(value); }
    if (prop === 'video-crop') { const cr = document.getElementById('crop-readout'); if (cr) cr.textContent = value ? String(value) : 'none'; }
  }
  function updateSliderFill(inp) {
    const min = Number(inp.min||0), max = Number(inp.max||100), val = Number(inp.value||0);
    const pct = ((val - min) / (max - min || 1)) * 100;
    inp.style.setProperty('--pct', pct + '%');
  }
  function updateAllSliderFills(root=document) { $$('input[type=range]', root).forEach(updateSliderFill); }

  // --- sync UI from state.props ---
  function syncControls(root=document) {
    const p = state.props || {};
    const get = (name, fallback) => (p[name] !== undefined && p[name] !== null) ? p[name] : fallback;

    // sliders
    const {w: panelW, h: panelH} = getPanelDims();
    const resEl = document.getElementById('mask-panel-res');
    if (resEl) resEl.textContent = `${panelW} × ${panelH}`;

    const sliderProps = ['target-peak','tone-mapping-knee-offset','tone-mapping-slope-tuning','tone-mapping-slope-offset','tone-mapping-spline-contrast','hdr-peak-percentile','hdr-peak-decay-rate','hdr-scene-threshold-low','hdr-scene-threshold-high','hdr-contrast-recovery','hdr-contrast-smoothness','deband-iterations','deband-threshold','target-contrast','video-margin-ratio-top','video-margin-ratio-bottom','video-margin-ratio-left','video-margin-ratio-right','scale-antiring','brightness','contrast','saturation','gamma','gamma-factor'];
    sliderProps.forEach(name => {
      const inp = root.querySelector('#inp-' + CSS.escape(name)) || document.getElementById('inp-' + name);
      if (!inp) return;
      if (state.sending.has(name)) return; // avoid fighting user drag
      if (_recentlySent[name] && (Date.now() - _recentlySent[name]) < 2500) return; // don't snap back before mpv reports new value
      if ((name === 'hdr-contrast-recovery' || name === 'hdr-contrast-smoothness') && _contrastPresetOverride && Date.now() < _contrastPresetOverride.until) return;
      const v = get(name, null);
      if (v !== undefined && v !== null && v !== '') {
        if (name === 'target-contrast') {
          const idx = targetContrastToIndex(v);
          inp.value = String(idx);
          updateSliderFill(inp);
          setValLabel(name, targetContrastFromIndex(idx));
        } else if (name.startsWith('video-margin-ratio')) {
          const isVert = name.endsWith('top') || name.endsWith('bottom');
          const dim = isVert ? panelH : panelW;
          inp.max = String(Math.round(dim * 0.25));
          const ratio = Number(v) || 0;
          inp.value = String(Math.round(ratio * dim));
          updateSliderFill(inp);
          setValLabel(name, ratio);
        } else {
          inp.value = String(v);
          updateSliderFill(inp);
          setValLabel(name, typeof v === 'number' ? v : Number(v));
        }
      }
    });

    // toggles
    syncToggle(root, 'hdr-compute-peak', get('hdr-compute-peak', 'yes'));
    syncToggle(root, 'deband', get('deband', 'no'));
    syncToggle(root, 'sub-use-margins', get('sub-use-margins', 'yes'));
    syncToggle(root, 'ui_stretch_fill', get('ui_stretch_fill', 'no'));
    syncToggle(root, 'ui_refresh_auto', get('ui_refresh_auto', 'no'));
    syncToggle(root, 'ui_refresh_restore', get('ui_refresh_restore', 'yes'));
    syncRefreshRatePills(root);

    // pills
    syncPills(root, 'tone-mapping', get('tone-mapping', 'spline'));
    syncPills(root, 'gamut-mapping-mode', get('gamut-mapping-mode', 'perceptual'));
    syncPills(root, 'scale', get('scale', 'ewa_lanczossharp'));
    syncPills(root, 'cscale', get('cscale', 'ewa_lanczos'));
    syncPills(root, 'dscale', get('dscale', 'hermite'));
    const rawHdrMode = String(get('ui_hdr_mode', 'tonemap')).toLowerCase();
    const isPassthrough = (rawHdrMode === 'passthrough' || rawHdrMode === 'hdr');
    const isHdrOutToggle = String(get('ui_hdr_output', 'no')).toLowerCase() === 'yes';

    const btnPass = document.getElementById('btn-hdr-passthrough');
    const btnTone = document.getElementById('btn-hdr-tonemap');
    if (btnPass) btnPass.classList.toggle('on', isPassthrough);
    if (btnTone) btnTone.classList.toggle('on', !isPassthrough);

    const outWrap = document.getElementById('hdr-output-format-wrap');
    if (outWrap) {
      outWrap.style.opacity = isPassthrough ? '0.45' : '1';
      outWrap.style.pointerEvents = isPassthrough ? 'none' : 'auto';
    }
    syncToggle(root, 'ui_hdr_output', isHdrOutToggle ? 'yes' : 'no');

    const hdrValEl = document.getElementById('val-ui_hdr_mode');
    if (hdrValEl) {
      hdrValEl.textContent = isPassthrough
        ? 'Passthrough HDR'
        : (isHdrOutToggle ? 'Tone map (HDR out)' : 'Tone map (SDR out)');
    }

    const hdrStatusEl = document.getElementById('hdr-display-status');
    if (hdrStatusEl) {
      const hdrTxt = (state.snapshot && state.snapshot.perf && state.snapshot.perf.hdr_status)
        || ((isPassthrough || isHdrOutToggle) ? 'Windows HDR ON' : 'Windows HDR OFF');
      hdrStatusEl.textContent = hdrTxt;
    }

    const trcRow = document.getElementById('pills-target-trc');
    if (trcRow) {
      trcRow.style.opacity = isPassthrough ? '0.45' : '1';
      trcRow.style.pointerEvents = isPassthrough ? 'none' : 'auto';
    }

    if (isPassthrough) {
      setValLabel('target-trc', 'pq (Passthrough)');
    } else if (!_recentlySent['target-trc'] || (Date.now() - _recentlySent['target-trc']) >= 3000) {
      const curTrc = String(get('target-trc', '')).toLowerCase();
      const savedTrc = String(get('ui_target_trc', 'bt.1886')).toLowerCase();
      const activeTrc = (curTrc === 'gamma2.2' || curTrc === 'bt.1886') ? curTrc : savedTrc;
      const is22 = activeTrc === 'gamma2.2';
      syncPills(root, 'target-trc', is22 ? 'gamma2.2' : 'bt.1886');
      setValLabel('target-trc', is22 ? 'Gamma 2.2' : 'Gamma 2.4 (BT.1886)');
    }
    syncPills(root, 'dither-depth', get('dither-depth', 'auto'));
    syncPills(root, 'dither', get('dither', 'fruit'));
    syncPills(root, 'error-diffusion', get('error-diffusion', 'sierra-lite'));
    syncGamutButtons(root);

    // text
    const crop = get('video-crop', '');
    setValLabel('video-crop', crop || '');
    const lut = get('lut', '') || '';
    const lutInp = $('#inp-lut');
    if (lutInp && document.activeElement !== lutInp) lutInp.value = lut;
    setValLabel('lut', lut || 'none');
  }

  function syncToggle(root, name, val) {
    if (_recentlySent[name] && (Date.now() - _recentlySent[name]) < 3000) return;
    const inp = root.querySelector('#inp-' + CSS.escape(name)) || root.querySelector('#pinned-inp-' + CSS.escape(name)) || document.getElementById('inp-' + name);
    if (!inp) return;
    const on = (val === true || val === 'yes' || val === 1 || val === '1');
    inp.checked = on;
    setValLabel(name, on ? 'yes' : 'no');
  }
  function syncPills(root, name, val) {
    if (_recentlySent[name] && (Date.now() - _recentlySent[name]) < 3000) return;
    const row = root.querySelector('#pills-' + CSS.escape(name)) || root.querySelector('#pinned-pills-' + CSS.escape(name)) || document.getElementById('pills-' + name);
    if (!row) return;
    const v = String(val);
    let matched = false;
    row.querySelectorAll('.pill[data-value]').forEach(p => {
      const on = p.dataset.value === v || (name==='video-aspect-override' && normAspect(p.dataset.value)===normAspect(v));
      p.classList.toggle('on', on);
      if (on) matched = true;
    });
    if (!matched) {
      // add no selection; keep value display
    }
    setValLabel(name, name === 'video-aspect-override' ? normAspect(v) : v);
  }
  function normAspect(v) {
    const s = String(v).trim().toLowerCase();
    if (s === '' || s === 'no' || s === 'false' || s === '-1' || s === '-2') return 'no';
    const n = Number(s);
    if (!Number.isFinite(n)) return s || 'no';
    // mpv may report negative sentinel values for "no override" (e.g. -1/-2)
    if (n <= 0) return 'no';
    if (Math.abs(n - 2.35) < 0.02) return '2.35';
    if (Math.abs(n - 1.7778) < 0.02) return '1.7778';
    return String(n);
  }
  function getNum(name, fallback) {
    const inp = document.getElementById('inp-' + name);
    if (inp && inp.type === 'range') {
      const n = Number(inp.value);
      if (Number.isFinite(n)) {
        if (inp.dataset.pxEdge) {
          const {w, h} = getPanelDims();
          const dim = (inp.dataset.pxEdge === 'top' || inp.dataset.pxEdge === 'bottom') ? h : w;
          return n / dim;
        }
        return n;
      }
    }
    const v = state.props ? state.props[name] : undefined;
    if (v === undefined || v === null || v === '') return fallback;
    const n = Number(v);
    return Number.isFinite(n) ? n : fallback;
  }
  function getStr(name, fallback) {
    const v = state.props ? state.props[name] : undefined;
    if (v === undefined || v === null || v === '') return fallback;
    return String(v);
  }
  function isHDR() {
    const g = getStr('video-params/gamma', '').toLowerCase();
    return g.includes('pq') || g.includes('st2084') || g.includes('hlg') || g.includes('arib');
  }
  function getSignalSummary() {
    const p = state.props || {};
    const w = Number(p['video-params/w'] || p['width'] || 0);
    const h = Number(p['video-params/h'] || p['height'] || 0);
    const fps = Number(p['container-fps'] || p['estimated-vf-fps'] || 0);
    const gamma = getStr('video-params/gamma', '');
    const sig = state.snapshot?.signal || 'Unknown';
    let res = '';
    if (w && h) {
      if (h >= 2160 || w >= 3800) res = '4K';
      else if (h >= 1440 || w >= 2500) res = '1440p';
      else if (h >= 1080 || w >= 1900) res = '1080p';
      else if (h >= 720 || w >= 1200) res = '720p';
      else res = h + 'p';
    }
    let fpsStr = '';
    if (fps > 0) {
      const rounded = Math.round(fps * 1000) / 1000;
      // common display
      const common = [23.976,24,25,29.97,30,50,59.94,60];
      let best = rounded.toFixed(3).replace(/\.?0+$/,'');
      for (const c of common) { if (Math.abs(rounded - c) < 0.02) { best = String(c); break; } }
      fpsStr = best + 'p';
    }
    const left = [res, fpsStr].filter(Boolean).join(' ');
    return {left: left || 'No video', sig, gamma};
  }

  function updateDerivedUI() {
    const p = state.props || {};
    const connected = !!state.connected;
    // header
    {const _el=document.getElementById('conn-dot'); if(_el) _el.className= 'dot ' + (connected ? 'ok' : 'bad');}
    {const _el=document.getElementById('conn-text'); if(_el) _el.textContent= connected ? 'Connected to mpv' : 'Disconnected (preview mode)';}
    const sum = getSignalSummary();
    {const el=document.getElementById('signal-text'); if(el) el.textContent=(sum.left!=='No video'?sum.left+' | ':'')+sum.sig;}
    {const _el=document.getElementById('meter-signal'); if(_el) _el.textContent= sum.sig;}
    const w = p['video-params/w'] || p['width'] || 0;
    const h = p['video-params/h'] || p['height'] || 0;
    {const _el=document.getElementById('meter-format'); if(_el) _el.textContent= (w&&h) ? (w+'x'+h) : '-';}

    // peaks (max-luma & max-cll are in nits; sig-peak is a 203-nit SDR multiplier)
    const sigMult = getNum('video-params/sig-peak', NaN);
    const srcPeak = getNum('video-params/max-luma', NaN)
      || getNum('video-params/max-cll', NaN)
      || (Number.isFinite(sigMult) && sigMult > 0 ? sigMult * 203 : NaN);
    const target = getNum('target-peak', 140);
    {const _el=document.getElementById('meter-src'); if(_el) _el.textContent= Number.isFinite(srcPeak) && srcPeak > 0 ? String(Math.round(srcPeak)) : '-';}
    {const _el=document.getElementById('meter-dst'); if(_el) _el.textContent= String(Math.round(target));}

    const chipCurve = $('#chip-curve');
    if (chipCurve) chipCurve.textContent = getStr('tone-mapping', 'spline');

    const rrEl = document.getElementById('refresh-status-text');
    if (rrEl) {
      const rrTxt = (state.snapshot && state.snapshot.perf && state.snapshot.perf.refresh_status) || 'Idle';
      rrEl.textContent = rrTxt;
    }

    // Auto gamut mode sync (HDR / BT.2020 -> BT.2020, SDR -> BT.709)
    if (String(p['ui_gamut_auto'] ?? 'no') === 'yes' && connected) {
      const t = getAutoGamutTargets();
      if (String(p['target-prim'] || '').toLowerCase() !== t.prim) {
        if (!_recentlySent['target-prim'] || (Date.now() - _recentlySent['target-prim']) > 2000) {
          _recentlySent['target-prim'] = Date.now();
          state.props['target-prim'] = t.prim;
          api('/api/mpv/set', {method:'POST', body: JSON.stringify({name:'target-prim', value:t.prim})});
        }
      }
    }

    // SDR banner

    const hdr = isHDR();
    const showBanner = connected && !hdr && (p['width'] || p['height']);
    {const _el=document.getElementById('sdr-banner'); if(_el) _el.classList.toggle('hidden', !showBanner || state.showHdrControls);}
    {const _el=document.getElementById('btn-show-hdr-controls'); if(_el) _el.textContent= state.showHdrControls ? 'Hide HDR controls' : 'Show HDR controls';}

    // aspect readouts
    {const _el=document.getElementById('crop-readout'); if(_el) _el.textContent= getStr('video-crop', '') || 'none';}
    {const _el=document.getElementById('val-video-crop'); if(_el) _el.textContent= getStr('video-crop', '') || '-';}

    // info tab mirrors
    const iTarget = document.getElementById('i-target-peak'); if (iTarget) iTarget.textContent = Math.round(target) + ' nits';
    const iTm = document.getElementById('i-tone-mapping'); if (iTm) iTm.textContent = getStr('tone-mapping', 'spline') + (getNum('tone-mapping-param',0) ? ' (param ' + fmtTrim(getNum('tone-mapping-param',0),2) + ')' : '');
    const iGm = document.getElementById('i-gamut-mapping'); if (iGm) iGm.textContent = getStr('gamut-mapping-mode', 'perceptual');

    // info tab
    {const _el=document.getElementById('i-file'); if(_el) _el.textContent= getStr('media-title', getStr('filename', '-'));}
    {const _el=document.getElementById('i-codec'); if(_el) _el.textContent= getStr('video-codec', '-');}
    {const _el=document.getElementById('i-res'); if(_el) _el.textContent= (w&&h) ? (w + ' x ' + h + (p['video-params/dw'] ? ' (display ' + p['video-params/dw'] + 'x' + p['video-params/dh'] + ')' : '')) : '-';}
    const fps = Number(p['container-fps'] || 0);
    {const _el=document.getElementById('i-fps'); if(_el) _el.textContent= fps > 0 ? (fps.toFixed(3).replace(/\.?0+$/,'') + ' fps') : '-';}
    {const _el=document.getElementById('i-matrix'); if(_el) _el.textContent= getStr('video-params/colormatrix', '-');}
    {const _el=document.getElementById('i-primaries'); if(_el) _el.textContent= getStr('video-params/primaries', '-');}
    {const _el=document.getElementById('i-gamma'); if(_el) _el.textContent= getStr('video-params/gamma', '-');}
    {const _el=document.getElementById('i-pixfmt'); if(_el) _el.textContent= getStr('video-params/pixelformat', '-');}
    {const _el=document.getElementById('i-sigpeak'); if(_el) _el.textContent= Number.isFinite(srcPeak) && srcPeak>0 ? (Math.round(srcPeak) + ' nits') : '-';}
    const elMax = document.getElementById('i-maxluma'); if (elMax) elMax.textContent = (getNum('video-params/max-luma',0) > 0) ? (Math.round(getNum('video-params/max-luma',0)) + ' nits') : '-';
    // playback
    const dur = Number(p['duration'] || 0);
    const pos = Number(p['time-pos'] || 0);
    if (!state.seekDragging) {
      {const _el=document.getElementById('inp-seek'); if(_el){ _el.max = String(Math.max(1, Math.floor(dur))); _el.value = String(Math.floor(pos)); updateSliderFill(_el);} }
    }
    {const _el=document.getElementById('pos-time'); if(_el) _el.textContent= fmtTime(pos);}
    {const _el=document.getElementById('dur-time'); if(_el) _el.textContent= fmtTime(dur);}

    renderToneCurve();
    renderAspectDiagram();
    updateAllSliderFills();
    syncContrastRecoveryPreset();
  }
  // --- tone curve SVG ---

  function renderInfoState() {
    const io = document.getElementById('io-inspector');
    if (io) {
      const p = state.props || {};
      const sig = (state.snapshot && state.snapshot.signal) || 'Unknown';
      const isSdr = !state.connected || sig === 'Unknown';
      const badgeLabel = sig === 'HDR10 / PQ' ? 'HDR10' : sig;
      const w = Number(p['video-params/w'] || p['width'] || 0);
      const h = Number(p['video-params/h'] || p['height'] || 0);
      const resLabel = w >= 3800 ? '2160p' : (w >= 2500 ? '1440p' : (w >= 1900 ? '1080p' : (h ? `${h}p` : '')));
      const fps = Number(p['container-fps'] || 0);
      const fpsShort = fps > 0 ? (Math.abs(fps - 23.976) < 0.02 ? '23.976' : (Math.abs(fps - 59.94) < 0.02 ? '59.94' : fps.toFixed(3).replace(/\.?0+$/, ''))) : '';
      const prim = (getStr('video-params/primaries', '') || '').toUpperCase();
      const rawGamma = getStr('video-params/gamma', '').toLowerCase();
      const transferShort = rawGamma.includes('pq') || rawGamma.includes('st2084') ? 'PQ'
        : (rawGamma.includes('hlg') || rawGamma.includes('arib') ? 'HLG'
        : (rawGamma ? rawGamma.toUpperCase() : ''));
      const transferFull = rawGamma.includes('pq') || rawGamma.includes('st2084') ? 'PQ (SMPTE ST 2084)'
        : (rawGamma.includes('hlg') || rawGamma.includes('arib') ? 'HLG (ARIB STD-B67)'
        : (rawGamma === 'bt.1886' ? 'SDR (BT.1886)'
        : (rawGamma ? rawGamma.toUpperCase() : '-')));
      const pix = getStr('video-params/pixelformat', '');
      const bitMatch = pix.match(/10|12|8/);
      const bitNum = bitMatch ? bitMatch[0] : '';
      const bitStr = bitNum ? `${bitNum}-bit` : '';
      const subSample = pix.includes('422') ? '4:2:2' : (pix.includes('444') ? '4:4:4' : (pix.includes('420') ? '4:2:0' : ''));
      const rawCodec = getStr('video-codec', '');
      const shortCodec = rawCodec.includes('265') || rawCodec.toLowerCase().includes('hevc') ? 'HEVC'
        : (rawCodec.includes('264') || rawCodec.toLowerCase().includes('avc') ? 'AVC'
        : (rawCodec.toLowerCase().includes('av1') ? 'AV1'
        : (rawCodec.toLowerCase().includes('vc1') ? 'VC-1' : rawCodec.split(' ')[0])));
      const encParts = [subSample ? `YCbCr ${subSample}` : pix, bitStr].filter(Boolean).join(', ');
      const encStr = encParts ? `${encParts}${shortCodec ? ` (${shortCodec})` : ''}` : (shortCodec || '-');

      const heroParts = [
        resLabel ? `${resLabel}${fpsShort ? ` @ ${fpsShort}` : ''}` : '',
        sig !== 'Unknown' ? badgeLabel : '',
        transferShort,
        prim,
        bitStr
      ].filter(Boolean);
      const heroLine = heroParts.length ? heroParts.join(' · ') : 'No active video stream';

      const maxCll = p['video-params/max-cll'];
      const maxFall = p['video-params/max-fall'];
      const cllStr = (maxCll != null || maxFall != null) ? `${maxCll ?? 0} / ${maxFall ?? 0} nits` : '-';
      const minLuma = p['video-params/min-luma'];
      const maxLuma = p['video-params/max-luma'];
      const masterStr = (minLuma != null || maxLuma != null) ? `${fmtTrim(minLuma ?? 0, 4)}–${Math.round(Number(maxLuma ?? 0))} nits` : '-';

      const dw = Number(p['video-params/dw'] || w);
      const dh = Number(p['video-params/dh'] || h);
      const arCalc = (dw > 0 && dh > 0) ? `${(dw / dh).toFixed(2)}:1` : '-';
      const stretch = getStr('ui_stretch_fill', 'no') === 'yes';
      const picNote = stretch ? 'stretched to screen' : (dw && dh && (dw / dh) > 1.85 ? 'letterboxed' : 'native');

      // OUTPUT calculations mirroring INPUT (live from mpv target-* & video-out-params)
      const targetPeak = Math.round(getNum('target-peak', 170));
      const isHdrOutActive = ['passthrough', 'hdr'].includes(getStr('ui_hdr_mode', 'tonemap').toLowerCase()) || getStr('ui_hdr_output', 'no').toLowerCase() === 'yes';
      const outBadge = !state.connected ? 'OFFLINE' : (isHdrOutActive ? 'HDR10' : 'SDR');
      const {w: pW, h: pH} = getPanelDims();
      const openW = Math.max(100, pW - Math.round(getNum('video-margin-ratio-left', 0) * pW) - Math.round(getNum('video-margin-ratio-right', 0) * pW));
      const openH = Math.max(100, pH - Math.round(getNum('video-margin-ratio-top', 0) * pH) - Math.round(getNum('video-margin-ratio-bottom', 0) * pH));
      const screenArLabel = `${(openW / openH).toFixed(2)}:1 (${openW}×${openH})`;

      // 1. Dynamic Transfer (PQ on Passthrough; selected Target TRC on Tone map)
      const isPassMode = ['passthrough', 'hdr'].includes(getStr('ui_hdr_mode', 'tonemap').toLowerCase());
      const dispGamma = getStr('display-params/gamma', '').toLowerCase();
      const cfgTrc = getStr('target-trc', 'auto').toLowerCase();
      const savedTrc = getStr('ui_target_trc', 'bt.1886').toLowerCase();
      let rawOutTrc = isPassMode
        ? 'pq'
        : ((cfgTrc === 'gamma2.2' || cfgTrc === 'bt.1886')
          ? cfgTrc
          : ((dispGamma && dispGamma !== 'pq') ? dispGamma : savedTrc));
      const outTrcShort = rawOutTrc === 'gamma2.4' ? '2.4'
        : (rawOutTrc === 'gamma2.2' ? '2.2'
        : (rawOutTrc === 'gamma2.6' ? '2.6'
        : (rawOutTrc === 'bt.1886' ? 'BT.1886'
        : (rawOutTrc === 'pq' ? 'PQ'
        : (rawOutTrc === 'hlg' ? 'HLG' : rawOutTrc.toUpperCase())))));
      const outTrcFull = rawOutTrc === 'gamma2.4' ? 'GAMMA 2.4'
        : (rawOutTrc === 'gamma2.2' ? 'GAMMA 2.2'
        : (rawOutTrc === 'gamma2.6' ? 'GAMMA 2.6'
        : (rawOutTrc === 'bt.1886' ? 'BT.1886 (GAMMA 2.4)'
        : (rawOutTrc === 'pq' ? 'PQ (SMPTE ST 2084)'
        : (rawOutTrc === 'hlg' ? 'HLG (ARIB STD-B67)' : rawOutTrc.toUpperCase())))));

      // 2. Dynamic Target Primaries (display-params/primaries matches mpv stats OSD, fallback to target-prim)
      const dispPrim = getStr('display-params/primaries', '');
      const cfgPrim = getStr('target-prim', 'auto');
      const outPrimLabel = (dispPrim || (cfgPrim !== 'auto' ? cfgPrim : 'bt.709')).toUpperCase();

      // 3. Dynamic GPU Output Encoding (prefer Windows DisplayConfig wire format, fallback to mpv display-params)
      const dispInfo = (state.snapshot && state.snapshot.perf) || {};
      const dispPix = getStr('display-params/pixelformat', '').toLowerCase();
      const dispMatrix = getStr('display-params/colormatrix', '').toLowerCase();
      const dispLevels = getStr('display-params/colorlevels', '').toLowerCase();
      const d3dFmt = dispPix || getStr('d3d11-output-format', 'auto').toLowerCase();
      const outLevels = dispLevels || getStr('video-output-levels', 'auto').toLowerCase();

      const outColorModel = dispInfo.disp_enc
        ? dispInfo.disp_enc
        : ((dispMatrix.includes('bt.') || dispMatrix.includes('yuv') || d3dFmt.includes('yuv') || d3dFmt.includes('nv12') || d3dFmt.includes('p010'))
          ? (d3dFmt.includes('444') ? 'YCbCr 4:4:4' : (d3dFmt.includes('422') ? 'YCbCr 4:2:2' : 'YCbCr 4:2:0'))
          : 'RGB');

      const outRangeStr = outLevels === 'limited'
        ? '16-235'
        : (outLevels === 'full' ? '0-255' : (outColorModel.startsWith('YCbCr') ? '16-235' : '0-255'));

      const outBitStr = (typeof dispInfo.disp_bpc === 'number' && dispInfo.disp_bpc > 0)
        ? `${dispInfo.disp_bpc}-bit`
        : ((d3dFmt.includes('16') || d3dFmt.includes('f16')) ? '12-bit'
          : (d3dFmt.includes('12') ? '12-bit'
          : (d3dFmt.includes('10') || d3dFmt.includes('p010') ? '10-bit'
          : (d3dFmt.includes('8') ? '8-bit' : '8-bit'))));

      const outEncStr = `${outColorModel}, ${outRangeStr}, ${outBitStr}`;

      const outW = Number(p['osd-width'] || w || 0);
      const outH = Number(p['osd-height'] || h || 0);
      const outResLabel = outW >= 3800 ? '2160p' : (outW >= 2500 ? '1440p' : (outW >= 1900 ? '1080p' : (outH ? `${outH}p` : '')));

      const dispFps = Number(p['display-fps'] || 0);
      const dispFpsShort = dispFps > 0
        ? (Math.abs(dispFps - 23.976) < 0.02 ? '23.976'
          : (Math.abs(dispFps - 59.94) < 0.02 ? '59.94'
          : dispFps.toFixed(2).replace(/\.?0+$/, '')))
        : fpsShort;
      const outFpsDisplay = dispFps > 0
        ? `${dispFpsShort} Hz`
        : (fpsShort ? `${fpsShort} fps` : '-');

      const outHeroParts = [
        outResLabel ? `${outResLabel}${dispFpsShort ? ` @ ${dispFpsShort}` : ''}` : '',
        state.connected ? outBadge : '',
        outTrcShort,
        outPrimLabel,
        outBitStr
      ].filter(Boolean);
      const outHeroLine = outHeroParts.length ? outHeroParts.join(' · ') : 'Output disconnected';

      io.innerHTML = `
        <div class="io-box">
          <div class="io-top">
            <div style="display:flex;align-items:center;gap:8px;">
              <span class="io-title">INPUT</span>
              <span class="io-badge ${isSdr ? 'sdr' : ''}">${escapeHtml(badgeLabel)}</span>
            </div>
          </div>
          <div class="io-hero">${escapeHtml(heroLine)}</div>
          <div class="io-kv">
            <div class="k">Format</div><div class="v">${w && h ? `${w}×${h} progressive` : '-'}</div>
            <div class="k">Frame rate</div><div class="v">${fpsShort ? `${fpsShort} fps` : '-'}</div>
            <div class="k">Transfer</div><div class="v">${escapeHtml(transferFull)}</div>
            <div class="k">Encoding</div><div class="v">${escapeHtml(encStr)}</div>
            <div class="k">MaxCLL / FALL</div><div class="v">${escapeHtml(cllStr)}</div>
            <div class="k">Mastering</div><div class="v">${escapeHtml(masterStr)}</div>
            <div class="k">Aspect ratio</div><div class="v">${escapeHtml(arCalc)}</div>
          </div>
        </div>
        <div class="io-box">
          <div class="io-top">
            <div style="display:flex;align-items:center;gap:8px;">
              <span class="io-title">OUTPUT</span>
              <span class="io-badge ${!state.connected ? 'sdr' : ''}">${escapeHtml(outBadge)}</span>
            </div>
          </div>
          <div class="io-hero">${escapeHtml(outHeroLine)}</div>
          <div class="io-kv">
            <div class="k">Format</div><div class="v">${outW && outH ? `${outW}×${outH} progressive` : '-'}</div>
            <div class="k">Frame rate</div><div class="v">${escapeHtml(outFpsDisplay)}</div>
            <div class="k">Transfer</div><div class="v">${escapeHtml(outTrcFull)}</div>
            <div class="k">Encoding</div><div class="v">${escapeHtml(outEncStr)}</div>
            <div class="k">Target</div><div class="v">${escapeHtml(`${outPrimLabel} · ${targetPeak} nits`)}</div>
            <div class="k">Aspect ratio</div><div class="v">${escapeHtml(screenArLabel)}</div>
          </div>
        </div>
      `;
    }

    const perfEl = document.getElementById('perf-panel');
    if (!perfEl) return;
    const p = state.props || {};
    const perf = (state.snapshot && state.snapshot.perf) || {};

    // 1. Live FPS
    const fps = Number(p['estimated-vf-fps'] || p['container-fps'] || 0);
    const fpsStr = (state.connected && fps > 0) ? fps.toFixed(2) : '-';

    // 2. GPU / frame (latest shader pass), CPU / frame & Total rendering time (full pipeline avg/peak)
    let gpuMs = null;
    let cpuMs = null;
    let totalRenderStr = '-';
    const voPasses = p['vo-passes'];
    if (voPasses && typeof voPasses === 'object') {
      const groups = Array.isArray(voPasses.fresh) ? voPasses.fresh
        : (Array.isArray(voPasses) ? voPasses
        : Object.values(voPasses).flat());
      let gpuLastNs = 0, gpuAvgNs = 0, totalAvgNs = 0, totalPeakNs = 0, cpuNs = 0, count = 0;
      for (const item of groups) {
        if (!item || typeof item !== 'object') continue;
        if (typeof item.avg === 'number' || typeof item.last === 'number') {
          const lastVal = Number(item.last ?? item.avg ?? 0);
          const avgVal = Number(item.avg ?? item.last ?? 0);
          const peakVal = Number(item.peak ?? avgVal);
          totalAvgNs += avgVal;
          totalPeakNs += peakVal;
          const desc = String(item.desc || '').toLowerCase();
          if (!desc.includes('present') && !desc.includes('swap')) {
            gpuLastNs += lastVal;
            gpuAvgNs += avgVal;
          }
          if (typeof item.cpu === 'number') cpuNs += Number(item.cpu);
          count++;
        }
      }
      if (count > 0 && (totalAvgNs > 0 || totalPeakNs > 0)) {
        gpuMs = (gpuLastNs || gpuAvgNs) / 1e6;
        const totalAvgMs = totalAvgNs / 1e6;
        const totalPeakMs = totalPeakNs / 1e6;
        if (cpuNs > 0) {
          cpuMs = cpuNs / 1e6;
        } else if (fps > 0 && typeof perf.cpu_pct === 'number') {
          cpuMs = Math.max(0.05, (1000 / fps) * (perf.cpu_pct / 100) * 0.25);
        } else {
          cpuMs = 0.10;
        }
        if (state.connected) {
          totalRenderStr = `${totalAvgMs.toFixed(2)} ms avg / ${totalPeakMs.toFixed(2)} ms peak`;
        }
      }
    }

    const cpuFrameStr = (state.connected && cpuMs !== null) ? `${cpuMs.toFixed(2)} ms` : '-';
    const gpuFrameStr = (state.connected && gpuMs !== null) ? `${gpuMs.toFixed(2)} ms` : '-';

    // 3. Max FPS & bottleneck
    let maxFpsStr = '-';
    if (state.connected && gpuMs !== null && gpuMs > 0) {
      const cMs = cpuMs || 0;
      const bottleneckMs = Math.max(gpuMs, cMs);
      const maxFps = Math.round(1000 / bottleneckMs);
      const bound = gpuMs >= cMs ? 'GPU-bound' : 'CPU-bound';
      maxFpsStr = `${maxFps} (${bound})`;
    }

    // 4. CPU & GPU load / temperature
    const cpuPct = perf.cpu_pct;
    const cpuTemp = perf.cpu_temp;
    const cpuStr = (cpuPct !== null && cpuPct !== undefined)
      ? `${cpuPct}%${cpuTemp != null ? ` / ${cpuTemp}°C` : ''}`
      : '-';

    const gpuPct = perf.gpu_pct;
    const gpuTemp = perf.gpu_temp;
    const gpuStr = (gpuPct !== null && gpuPct !== undefined)
      ? `${gpuPct}%${gpuTemp != null ? ` / ${gpuTemp}°C` : ''}`
      : '-';

    // 5. Frame drops & Source hiccups (10 min rolling + total)
    const vo10 = perf.vo_drops_10m ?? 0;
    const voTot = perf.vo_drops_total ?? (p['frame-drop-count'] ?? 0);
    const src10 = perf.src_hiccups_10m ?? 0;
    const srcTot = perf.src_hiccups_total ?? ((Number(p['decoder-frame-drop-count'] || 0)) + (Number(p['mistimed-frame-count'] || 0)));

    const dropsStr = state.connected ? `${vo10} (10 min) · ${voTot} total` : '-';
    const hiccupsStr = state.connected ? `${src10} (10 min) · ${srcTot} total` : '-';

    const rows = [
      ['FPS', fpsStr],
      ['CPU / frame', cpuFrameStr],
      ['GPU / frame', gpuFrameStr],
      ['Total rendering time', totalRenderStr],
      ['Max FPS', maxFpsStr],
      ['CPU', cpuStr],
      ['GPU', gpuStr],
      ['Frame drops', dropsStr],
      ['Source hiccups', hiccupsStr],
    ];
    perfEl.innerHTML = rows.map(([k, v]) => `<div class="k">${escapeHtml(k)}</div><div class="v">${escapeHtml(v)}</div>`).join('');
  }
function renderToneCurve() {
    const svg = $('#tone-curve');
    const W = 620, H = 340, pad = {l:56,r:20,t:16,b:56};
    const iw = W - pad.l - pad.r, ih = H - pad.t - pad.b;
    const target = Math.max(50, getNum('target-peak', 140));
    const sigMult = getNum('video-params/sig-peak', NaN);
    let srcPeak = getNum('video-params/max-luma', NaN);
    if (!Number.isFinite(srcPeak) || srcPeak <= 0) srcPeak = getNum('video-params/max-cll', NaN);
    if (!Number.isFinite(srcPeak) || srcPeak <= 0) srcPeak = (Number.isFinite(sigMult) && sigMult > 0) ? sigMult * 203 : NaN;
    const hasSrc = Number.isFinite(srcPeak) && srcPeak > 0;
    const src = hasSrc ? srcPeak : 1000;
    const masterPeak = getNum('video-params/max-luma', NaN) || getNum('video-params/max-cll', NaN) || 1000;
    const curvePeak = Math.max(src, masterPeak, target * 2, 1000);
    const maxX = Math.max(1000, Math.ceil(Math.max(curvePeak, target*4) / 500) * 500);
    const dispMaxX = Math.min(maxX, 10000);
    const maxY = Math.max(300, Math.ceil(target * 1.6 / 50) * 50);
    const rawMode = getStr('tone-mapping', 'spline');
    const mode = (rawMode === 'auto' || !rawMode) ? 'spline' : rawMode;
    const kneeOffset = getNum('tone-mapping-knee-offset', 1.0);
    const slopeTuning = getNum('tone-mapping-slope-tuning', 1.5);
    const slopeOffset = getNum('tone-mapping-slope-offset', 0.2);
    const splineContrast = getNum('tone-mapping-spline-contrast', 0.5);

    const clamp = (v,a,b) => Math.max(a, Math.min(b,v));
    const xFor = (nits) => pad.l + (clamp(nits, 0, dispMaxX) / dispMaxX) * iw;
    const yFor = (nits) => pad.t + ih - (clamp(nits, 0, maxY) / maxY) * ih;

  function tm(x) {
    if (x <= 0) return 0;
    const Lw = target;
    const Lmax = Math.max(curvePeak, Lw + 1);
    if (mode === 'clip') return Math.min(x, Lw);
    if (mode === 'reinhard') {
      const k = (Lmax / Lw) - 1;
      const denom = 1 + (k * x / Lmax);
      return clamp(x / Math.max(1e-6, denom), 0, Lw);
    }
    if (mode === 'bt.2390') {
      // Real ITU-R BT.2390 EETF in PQ domain (matches mpv/libplacebo)
      const toPQ = (n) => {
        const y = clamp(n / 10000, 0, 1);
        const m1 = 0.1593017578125, m2 = 78.84375;
        const c1 = 0.8359375, c2 = 18.8515625, c3 = 18.6875;
        const ym1 = Math.pow(y, m1);
        return Math.pow((c1 + c2 * ym1) / (1 + c3 * ym1), m2);
      };
      const fromPQ = (e) => {
        const ep = clamp(e, 0, 1);
        const m1 = 0.1593017578125, m2 = 78.84375;
        const c1 = 0.8359375, c2 = 18.8515625, c3 = 18.6875;
        const ep1 = Math.pow(ep, 1 / m2);
        const num = Math.max(ep1 - c1, 0);
        const den = Math.max(c2 - c3 * ep1, 1e-6);
        return 10000 * Math.pow(num / den, 1 / m1);
      };
      const pqMax = Math.max(toPQ(Lmax), 1e-6);
      const maxLum = clamp(toPQ(Lw) / pqMax, 0.01, 0.999);
      const e1 = clamp(toPQ(x) / pqMax, 0, 1);
      const autoKs = clamp(1.5 * maxLum - 0.5, 0.05, maxLum * 0.95);
      const ks = clamp(autoKs * kneeOffset, 0.02, maxLum * 0.98);
        if (e1 <= ks) return clamp(fromPQ(e1 * pqMax), 0, Lw);
        const t = (e1 - ks) / Math.max(1e-6, 1 - ks);
        const t2 = t * t, t3 = t2 * t;
        const e2 = (2*t3 - 3*t2 + 1) * ks + (t3 - 2*t2 + t) * (1 - ks) + (-2*t3 + 3*t2) * maxLum;
        return clamp(fromPQ(e2 * pqMax), 0, Lw);
      }
      if (mode === 'spline') {
        // Monotonic smooth shoulder influenced only by splineContrast, slopeTuning & slopeOffset
        const kneeRatio = clamp(0.60 - (splineContrast * 0.22) + (slopeOffset * 0.08), 0.10, 0.85);
        const knee = Lw * kneeRatio;
        if (x <= knee) return x;
        const headroom = Math.max(1e-6, Lw - knee);
        const u = Math.max(0, x - knee);
        const norm = u / Math.max(1e-6, Lmax - knee);
        const power = clamp(0.85 + (slopeTuning * 0.25), 0.6, 3.0);
        const curve = 1 - Math.pow(1 + Math.pow(u / headroom, power), -1 / power);
        const endVal = 1 - Math.pow(1 + Math.pow((Lmax - knee) / headroom, power), -1 / power);
        const scaled = endVal > 1e-6 ? (curve / endVal) : norm;
        return clamp(knee + headroom * scaled, 0, Lw);
      }
      if (mode === 'st2094-40') {
        const ks = clamp(1.2 * (Lw / Lmax) - 0.2, 0, 1);
        const xn = x / Lmax;
        if (xn <= ks) return xn * Lmax;
        const t = (xn - ks) / Math.max(1e-6, 1 - ks);
        const yn = ks + (Lw/Lmax - ks) * (2*t - t*t);
        return clamp(yn,0,1) * Lmax;
      }
      return Math.min(x, Lw);
    }

    // build paths
    const pts = [];
    const ref = [];
    const N = 240;
    for (let i=0;i<=N;i++) {
      const x = (i/N) * dispMaxX;
      pts.push([xFor(x), yFor(clamp(tm(x), 0, maxY))]);
      ref.push([xFor(x), yFor(clamp(Math.min(x, target), 0, maxY))]);
    }
    const pathD = pts.map((p,i)=> (i?'L':'M') + p[0].toFixed(1)+','+p[1].toFixed(1)).join(' ');
    const refD  = ref.map((p,i)=> (i?'L':'M') + p[0].toFixed(1)+','+p[1].toFixed(1)).join(' ');

    // grid
    const yTicks = niceTicks(maxY, 5);
    const xTicks = niceTicks(dispMaxX, 5);
    let grid = '';
    yTicks.forEach(v => { const y=yFor(v); grid += `<line x1="${pad.l}" y1="${y.toFixed(1)}" x2="${W-pad.r}" y2="${y.toFixed(1)}" stroke="rgba(255,255,255,.06)" stroke-width="1"/>`;
      grid += `<text x="${pad.l-8}" y="${(y+4).toFixed(1)}" text-anchor="end" font-size="10" fill="#6f767f" font-family="ui-monospace,Consolas,monospace">${formatNits(v)}</text>`; });
    xTicks.forEach(v => { const x=xFor(v); grid += `<line x1="${x.toFixed(1)}" y1="${pad.t}" x2="${x.toFixed(1)}" y2="${H-pad.b}" stroke="rgba(255,255,255,.04)" stroke-width="1"/>`;
      grid += `<text x="${x.toFixed(1)}" y="${H-8}" text-anchor="middle" font-size="10" fill="#6f767f" font-family="ui-monospace,Consolas,monospace">${formatNits(v)}</text>`; });

    // markers
    const srcX = xFor(clamp(src,0,dispMaxX));
    const tgtY = yFor(clamp(target,0,maxY));
    const srcY = yFor(clamp(tm(src),0,maxY));
    const markers = `
      <line x1="${pad.l}" y1="${tgtY.toFixed(1)}" x2="${W-pad.r}" y2="${tgtY.toFixed(1)}" stroke="rgba(56,189,248,.60)" stroke-dasharray="5 4" stroke-width="1.2"/>
      <text x="${W-pad.r-4}" y="${(tgtY-6).toFixed(1)}" text-anchor="end" font-size="10" fill="#7dd3fc" font-family="ui-monospace,Consolas,monospace">target ${Math.round(target)} nits</text>
      <line x1="${srcX.toFixed(1)}" y1="${pad.t}" x2="${srcX.toFixed(1)}" y2="${H-pad.b}" stroke="rgba(245,158,11,.55)" stroke-dasharray="5 4" stroke-width="1.2"/>
      <text x="${Math.min(W-pad.r-85, srcX+6).toFixed(1)}" y="${(pad.t+13).toFixed(1)}" font-size="10" fill="#fbbf24" font-family="ui-monospace,Consolas,monospace">${hasSrc?'source':'assumed'} ${Math.round(src)} nits</text>
      <circle cx="${srcX.toFixed(1)}" cy="${srcY.toFixed(1)}" r="4.5" fill="#fbbf24" />
      <circle cx="${srcX.toFixed(1)}" cy="${srcY.toFixed(1)}" r="9" fill="none" stroke="rgba(251,191,36,.35)" stroke-width="1.5" />
    `;

    svg.innerHTML = `
      <defs>
        <linearGradient id="curveStroke" x1="0" x2="1" y1="0" y2="0">
          <stop offset="0%" stop-color="#f59e0b"/>
          <stop offset="35%" stop-color="#38bdf8"/>
          <stop offset="100%" stop-color="#7dd3fc"/>
        </linearGradient>
        <linearGradient id="curveFill" x1="0" x2="0" y1="0" y2="1">
          <stop offset="0%" stop-color="#38bdf8" stop-opacity="0.24"/>
          <stop offset="100%" stop-color="#38bdf8" stop-opacity="0.0"/>
        </linearGradient>
      </defs>
      <rect x="0" y="0" width="${W}" height="${H}" rx="12" fill="transparent"/>
      ${grid}
      <path d="${refD}" fill="none" stroke="rgba(255,255,255,.22)" stroke-width="1.2" stroke-dasharray="4 4"/>
      <path d="${pathD} L ${xFor(dispMaxX).toFixed(1)},${yFor(0).toFixed(1)} L ${xFor(0).toFixed(1)},${yFor(0).toFixed(1)} Z" fill="url(#curveFill)" opacity="0.85"/>
      <path d="${pathD}" fill="none" stroke="url(#curveStroke)" stroke-width="2.6" stroke-linejoin="round" stroke-linecap="round"/>
      ${markers}
      <text x="${pad.l + iw/2}" y="${H-30}" text-anchor="middle" font-size="10" fill="#6f767f">Source luminance (nits)</text>
      <text transform="translate(12 ${(pad.t+ih/2).toFixed(1)}) rotate(-90)" text-anchor="middle" font-size="10" fill="#6f767f">Output (nits)</text>
    `;
    $('#curve-note').textContent = hasSrc
      ? `Visual approximation of ${mode} mapping ${Math.round(src)} \u2192 ${Math.round(target)} nits. mpv/libplacebo applies the actual mapping on-GPU.`
      : `No source peak metadata detected; showing an assumed 1000-nit source for the ${mode} curve preview. Actual mapping uses mpv/libplacebo at runtime.`;
  }

  function niceTicks(max, count) {
    if (max <= 0) return [0];
    const raw = max / count;
    const pow = Math.pow(10, Math.floor(Math.log10(raw)));
    const frac = raw / pow;
    let nice = 1;
    if (frac <= 1) nice = 1; else if (frac <= 2) nice = 2; else if (frac <= 5) nice = 5; else nice = 10;
    const step = nice * pow;
    const out = [];
    for (let v=0; v <= max + step*0.5; v += step) out.push(Math.round(v*1000)/1000);
    return out;
  }
  function formatNits(v) {
    if (v >= 1000) { const k = v/1000; return (Math.round(k*10)/10).toString().replace(/\.0$/,'') + 'k'; }
    return String(Math.round(v));
  }
  // --- aspect diagram ---
  function renderAspectDiagram() {
    const svg = $('#aspect-diagram');
    const W=720,H=500,pad=24;
    const panelW = W - pad*2;
    const panelH = panelW * 9/16;
    const panelX = pad, panelY = 34;
    const mt = clamp(getNum('video-margin-ratio-top',0),0,0.45);
    const mb = clamp(getNum('video-margin-ratio-bottom',0),0,0.45);
    const ml = clamp(getNum('video-margin-ratio-left',0),0,0.45);
    const mr = clamp(getNum('video-margin-ratio-right',0),0,0.45);
    const maskX = panelX + panelW*ml;
    const maskY = panelY + panelH*mt;
    const maskW = panelW * Math.max(0.05, 1-ml-mr);
    const maskH = panelH * Math.max(0.05, 1-mt-mb);

    // picture area: panel is 16:9. Show the unmasked opening and the image inside it.
    const dw = Number(state.props?.['video-params/dw'] || state.props?.['width'] || 1920);
    const dh = Number(state.props?.['video-params/dh'] || state.props?.['height'] || 1080);
    const srcAspect = (dw>0 && dh>0) ? (dw/dh) : (16/9);
    const override = normAspect(getStr('video-aspect-override', 'no'));
    const stretch = (state.props?.['ui_stretch_fill'] === 'yes');
    const openingW = maskW;
    const openingH = maskH;
    const openingX = maskX;
    const openingY = maskY;
    let picW = openingW, picH = openingH;
    if (!stretch) {
      // Native aspect inside unmasked opening
      const openAspect = openingW / Math.max(1, openingH);
      if (srcAspect > openAspect) { picW = openingW; picH = openingW / srcAspect; }
      else { picH = openingH; picW = openingH * srcAspect; }
    } else {
      // Stretch to fill unmasked opening
      picW = openingW; picH = openingH;
    }
    const picX = openingX + (openingW - picW)/2;
    const picY = openingY + (openingH - picH)/2;

    // crop indicator (if any)
    const crop = getStr('video-crop', '');
    // mask overlays (top/bottom/left/right)
    function rect(x,y,w,h,fill,stroke='',sw=1,op=1,rx=0){ return `<rect x="${x}" y="${y}" width="${Math.max(0,w)}" height="${Math.max(0,h)}" rx="${rx}" fill="${fill}" ${stroke?`stroke="${stroke}" stroke-width="${sw}"`:''} opacity="${op}"/>`; }
    function line(x1,y1,x2,y2,stroke,sw=1,da=''){ return `<line x1="${x1}" y1="${y1}" x2="${x2}" y2="${y2}" stroke="${stroke}" stroke-width="${sw}" ${da?`stroke-dasharray="${da}"`:''}/>`; }
    function text(x,y,t,fill='#a4aab3',size=11,anchor='middle',weight=500){ return `<text x="${x}" y="${y}" fill="${fill}" font-size="${size}" text-anchor="${anchor}" font-family="Segoe UI, sans-serif" font-weight="${weight}">${escapeHtml(t)}</text>`; }

    // masked regions
    const topMaskH = maskY - panelY;
    const botMaskH = (panelY+panelH) - (maskY+maskH);
    const leftMaskW = maskX - panelX;
    const rightMaskW = (panelX+panelW) - (maskX+maskW);

    const {w: resW, h: resH} = getPanelDims();
    const pxTop = Math.round(mt * resH);
    const pxBot = Math.round(mb * resH);
    const pxLeft = Math.round(ml * resW);
    const pxRight = Math.round(mr * resW);
    const openPxW = Math.max(100, resW - pxLeft - pxRight);
    const openPxH = Math.max(100, resH - pxTop - pxBot);
    const openAr = openPxW / openPxH;

    const hasMasks = pxTop > 0 || pxBot > 0 || pxLeft > 0 || pxRight > 0;
    const aspectLabel = stretch
      ? `Stretch to fill (${openPxW} × ${openPxH} · ${openAr.toFixed(2)}:1)`
      : `Native aspect (${fmtTrim(srcAspect,2)}:1)`;

    svg.innerHTML = `
      <defs>
        <pattern id="gridP" x="0" y="0" width="24" height="24" patternUnits="userSpaceOnUse">
          <path d="M24 0H0V24" fill="none" stroke="rgba(255,255,255,.035)" stroke-width="1"/>
        </pattern>
      </defs>
      ${rect(0,0,W,H,'transparent','',1,1,12)}
      ${text(W/2, panelY-12, `Projector panel (16:9 · ${resW} × ${resH})`, '#94a3b8', 11, 'middle', 500)}

      <!-- panel -->
      ${rect(panelX,panelY,panelW,panelH,'#1a1d22','rgba(255,255,255,.18)',1.5,1,6)}
      ${rect(panelX,panelY,panelW,panelH,'url(#gridP)','',1,1,6)}

      <!-- picture -->
      ${rect(picX,picY,picW,picH,'rgba(56,189,248,.10)','rgba(56,189,248,.85)',1.5,1,2)}
      ${rect(picX+8,picY+8,picW-16,picH-16,'rgba(56,189,248,.05)','rgba(56,189,248,.25)',1,1,1)}
      ${line(picX,picY,picX+picW,picY+picH,'rgba(56,189,248,.22)',1,'4 4')}
      ${line(picX+picW,picY,picX,picY+picH,'rgba(56,189,248,.22)',1,'4 4')}
      ${text(picX+picW/2, picY+picH/2 - 4, 'Active picture', '#7dd3fc', 13, 'middle', 700)}
      ${text(picX+picW/2, picY+picH/2 + 14, aspectLabel, '#bae6fd', 10, 'middle', 500)}

      <!-- letterbox/pillarbox areas inside panel but outside picture -->
      ${picY > panelY+1 ? rect(panelX,panelY,panelW,picY-panelY,'rgba(91,154,230,.12)','rgba(91,154,230,.25)',1,1,0) : ''}
      ${picY+picH < panelY+panelH-1 ? rect(panelX,picY+picH,panelW,(panelY+panelH)-(picY+picH),'rgba(91,154,230,.12)','rgba(91,154,230,.25)',1,1,0) : ''}
      ${picX > panelX+1 ? rect(panelX,picY,picX-panelX,picH,'rgba(91,154,230,.12)','rgba(91,154,230,.25)',1,1,0) : ''}
      ${picX+picW < panelX+panelW-1 ? rect(picX+picW,picY,(panelX+panelW)-(picX+picW),picH,'rgba(91,154,230,.12)','rgba(91,154,230,.25)',1,1,0) : ''}
      ${(picY - maskY) > 14 ? text(panelX+panelW/2, maskY + (picY-maskY)/2 + 4, 'Black bar / unused', '#8eb8f2', 10, 'middle', 500) : ''}
      ${((maskY+maskH) - (picY+picH)) > 14 ? text(panelX+panelW/2, picY+picH + ((maskY+maskH)-(picY+picH))/2 + 4, 'Black bar / unused', '#8eb8f2', 10, 'middle', 500) : ''}

      <!-- masks -->
      ${topMaskH>1 ? rect(panelX,panelY,panelW,topMaskH,'rgba(0,0,0,.92)','rgba(255,255,255,.12)',1,1,0) : ''}
      ${botMaskH>1 ? rect(panelX,panelY+panelH-botMaskH,panelW,botMaskH,'rgba(0,0,0,.92)','rgba(255,255,255,.12)',1,1,0) : ''}
      ${leftMaskW>1 ? rect(panelX,panelY,leftMaskW,panelH,'rgba(0,0,0,.92)','rgba(255,255,255,.12)',1,1,0) : ''}
      ${rightMaskW>1 ? rect(panelX+panelW-rightMaskW,panelY,rightMaskW,panelH,'rgba(0,0,0,.92)','rgba(255,255,255,.12)',1,1,0) : ''}

      <!-- unmasked screen opening guide -->
      ${hasMasks ? rect(openingX, openingY, openingW, openingH, 'none', 'rgba(56,189,248,.65)', 1.2, 1, 0) : ''}

      <!-- mask labels -->
      ${topMaskH>12 ? text(panelX+panelW/2, panelY+topMaskH/2+4, `Top mask: ${pxTop} px`, '#cbd5e1', 10, 'middle', 500) : ''}
      ${botMaskH>12 ? text(panelX+panelW/2, panelY+panelH-botMaskH/2+4, `Bottom mask: ${pxBot} px`, '#cbd5e1', 10, 'middle', 500) : ''}

      <!-- dimension labels -->
      ${text(W/2, panelY+panelH + 22, hasMasks ? `Masks active (T/B/L/R: ${pxTop} px / ${pxBot} px / ${pxLeft} px / ${pxRight} px)` : 'No masks applied', hasMasks ? '#e2e8f0' : '#8a9098', 11, 'middle', 500)}
      ${crop ? text(W/2, panelY+panelH + 38, 'Crop active: ' + crop, '#8eb8f2', 10, 'middle', 500) : text(W/2, panelY+panelH + 38, 'Crop: none (autocrop off)', '#64748b', 10, 'middle', 500)}
    `;  }
  function clamp(v,a,b){ return Math.max(a, Math.min(b,v)); }
  // --- aspect/calibration actions ---

  function setAutocropHighlight(active) {
    const bNone = document.getElementById('btn-autocrop-none');
    const bCrop = document.getElementById('btn-autocrop');
    if (bNone) bNone.classList.toggle('primary', !active);
    if (bCrop) bCrop.classList.toggle('primary', !!active);
  }

  const btnAutocropNone = document.getElementById('btn-autocrop-none');
  if (btnAutocropNone) btnAutocropNone.addEventListener('click', async () => {
    try { await sendCommand(['vf', 'remove', '@autocrop-crop']); } catch(e) {}
    try { await sendCommand(['vf', 'remove', '@autocrop']); } catch(e) {}
    try { await sendCommand(['set_property', 'video-crop', '']); } catch(e) {}
    setAutocropHighlight(false);
    state.props['video-crop'] = '';
    markChanged('video-crop', 'none');
    updateDerivedUI();
    renderAspectDiagram();
    render();
    setTimeout(refresh, 300);
  });

  const btnAutocrop = document.getElementById('btn-autocrop');
  if (btnAutocrop) btnAutocrop.addEventListener('click', async () => {
    const r = await sendCommand(['script-binding', 'autocrop/toggle_crop']);
    if (r && r.error === 'mpv_not_connected') {
      alert('mpv is not connected.');
      return;
    }
    setAutocropHighlight(true);
    setTimeout(refresh, 300);
  });

  $('#btn-mask-clear').addEventListener('click', async () => {
    const changes = [
      ['video-margin-ratio-top', 0],
      ['video-margin-ratio-bottom', 0],
      ['video-margin-ratio-left', 0],
      ['video-margin-ratio-right', 0],
    ];
    for (const [name, value] of changes) {
      await api('/api/mpv/set', {method:'POST', body: JSON.stringify({name, value})});
      state.props[name] = value;
    }
    markChanged('video-margin-ratio-*', 0);
    render();
  });

  // --- contrast recovery presets ---
  
  function syncContrastRecoveryPreset() {
    const row = document.getElementById('contrast-recovery-presets');
    if (!row) return;
    const now = Date.now();
    const useOverride = _contrastPresetOverride && now < _contrastPresetOverride.until;
    const r = useOverride ? _contrastPresetOverride.r : getNum('hdr-contrast-recovery', 0);
    const s = useOverride ? _contrastPresetOverride.s : getNum('hdr-contrast-smoothness', 3.5);
    let matched = false;
    row.querySelectorAll('.pill').forEach(btn => {
      const br = Number(btn.dataset.recovery);
      const bs = Number(btn.dataset.smoothness);
      const on = Math.abs(br - r) < 0.011 && Math.abs(bs - s) < 0.051;
      btn.classList.toggle('on', on);
      if (on) matched = true;
    });
    // If recovery is 0 but smoothness doesn't match the Disabled preset exactly, still mark Disabled.
    if (!matched && Math.abs(r) < 0.011) {
      row.querySelectorAll('.pill').forEach(btn => {
        btn.classList.toggle('on', Math.abs(Number(btn.dataset.recovery)) < 0.011);
      });
    }
  }
  document.querySelectorAll('#contrast-recovery-presets .pill').forEach(btn => {
    btn.addEventListener('click', async () => {
      const recovery = Number(btn.dataset.recovery);
      const smoothness = Number(btn.dataset.smoothness);
      _contrastPresetOverride = { r: recovery, s: smoothness, until: Date.now() + 2000 };

      // Immediate UI feedback
      const row = document.getElementById('contrast-recovery-presets');
      if (row) row.querySelectorAll('.pill').forEach(b => b.classList.toggle('on', b === btn));
      const rInp = document.getElementById('inp-hdr-contrast-recovery');
      const sInp = document.getElementById('inp-hdr-contrast-smoothness');
      if (rInp) { rInp.value = String(recovery); updateSliderFill(rInp); setValLabel('hdr-contrast-recovery', recovery); }
      if (sInp) { sInp.value = String(smoothness); updateSliderFill(sInp); setValLabel('hdr-contrast-smoothness', smoothness); }

      state.props['hdr-contrast-recovery'] = recovery;
      state.props['hdr-contrast-smoothness'] = smoothness;
      markChanged('hdr-contrast-recovery', recovery);
      markChanged('hdr-contrast-smoothness', smoothness);

      state.sending.add('hdr-contrast-recovery');
      state.sending.add('hdr-contrast-smoothness');
      try {
        await Promise.all([
          api('/api/mpv/set', {method:'POST', body: JSON.stringify({name:'hdr-contrast-recovery', value:recovery})}),
          api('/api/mpv/set', {method:'POST', body: JSON.stringify({name:'hdr-contrast-smoothness', value:smoothness})}),
        ]);
      } finally {
        state.sending.delete('hdr-contrast-recovery');
        state.sending.delete('hdr-contrast-smoothness');
      }
      // Keep selection stable while polls settle.
      syncContrastRecoveryPreset();
      setTimeout(() => { _contrastPresetOverride = null; syncContrastRecoveryPreset(); }, 2200);
    });
  });

  function getAutoGamutTargets() {
    const sig = (state.snapshot && state.snapshot.signal) || 'Unknown';
    const srcPrim = getStr('video-params/primaries', '').toLowerCase();
    const hdrOr2020 = isHDR() || sig === 'HDR10 / PQ' || sig === 'Dolby Vision' || sig === 'HLG' || srcPrim === 'bt.2020';
    return hdrOr2020
      ? { prim: 'bt.2020', label: 'Auto (BT.2020)' }
      : { prim: 'bt.709', label: 'Auto (BT.709)' };
  }

  function syncGamutButtons(root=document) {
    const wrap = root.querySelector('#gamut-mode-buttons') || document.getElementById('gamut-mode-buttons');
    if (!wrap) return;
    const isAuto = String((state.props && state.props['ui_gamut_auto']) ?? 'no') === 'yes';
    const prim = String((state.props && state.props['target-prim']) ?? 'auto').toLowerCase();
    const mode = isAuto ? 'auto'
      : (prim === 'bt.709') ? 'bt709'
      : (prim === 'bt.2020') ? 'bt2020'
      : (prim === 'auto' ? 'auto' : '');
    const setOn = (id, on) => { const b = document.getElementById(id); if (b) b.classList.toggle('on', !!on); };
    setOn('btn-gamut-auto', mode === 'auto');
    setOn('btn-gamut-bt709', mode === 'bt709');
    setOn('btn-gamut-bt2020', mode === 'bt2020');

    const dispLabel = isAuto
      ? `auto (${prim === 'bt.2020' ? 'BT.2020' : 'BT.709'})`
      : (prim === 'bt.709' ? 'BT.709' : (prim === 'bt.2020' ? 'BT.2020' : prim));
    setValLabel('target-prim', dispLabel);
  }

  async function setGamutMode(mode) {
    _recentlySent['target-prim'] = Date.now();
    _recentlySent['ui_gamut_auto'] = Date.now();

    let batch = {};
    if (mode === 'bt709') {
      batch = { 'ui_gamut_auto': 'no', 'target-prim': 'bt.709' };
      markChanged('target-prim', 'bt.709');
    } else if (mode === 'bt2020') {
      batch = { 'ui_gamut_auto': 'no', 'target-prim': 'bt.2020' };
      markChanged('target-prim', 'bt.2020');
    } else {
      const t = getAutoGamutTargets();
      batch = { 'ui_gamut_auto': 'yes', 'target-prim': t.prim };
      markChanged('target-prim', t.label);
    }

    Object.assign(state.props, batch);
    render();
    await api('/api/mpv/set_batch', {
      method: 'POST',
      body: JSON.stringify({ settings: batch })
    });
  }

  const btnGamutAuto = document.getElementById('btn-gamut-auto');
  if (btnGamutAuto) btnGamutAuto.addEventListener('click', () => { void setGamutMode('auto'); });
  const btnGamutBt709 = document.getElementById('btn-gamut-bt709');
  if (btnGamutBt709) btnGamutBt709.addEventListener('click', () => { void setGamutMode('bt709'); });
  const btnGamutBt2020 = document.getElementById('btn-gamut-bt2020');
  if (btnGamutBt2020) btnGamutBt2020.addEventListener('click', () => { void setGamutMode('bt2020'); });

  async function setHdrHandlingMode(mode, hdrOutputOverride=null) {
    const isPassthrough = (mode === 'passthrough');
    const hdrOutputYes = hdrOutputOverride !== null
      ? hdrOutputOverride
      : !!document.getElementById('inp-ui_hdr_output')?.checked;

    _recentlySent['ui_hdr_mode'] = Date.now();
    _recentlySent['ui_hdr_output'] = Date.now();
    _recentlySent['target-trc'] = Date.now();

    let batch;
    if (isPassthrough) {
      batch = {
        'ui_hdr_mode': 'passthrough',
        'ui_hdr_output': hdrOutputYes ? 'yes' : 'no',
        'target-colorspace-hint': 'yes',
        'target-colorspace-hint-mode': 'source',
        'target-trc': 'pq',
      };
    } else {
      const is22 = document.querySelector('#pills-target-trc .pill[data-value="gamma2.2"]')?.classList.contains('on');
      const wantedTrc = is22 ? 'gamma2.2' : 'bt.1886';
      batch = {
        'ui_hdr_mode': 'tonemap',
        'ui_hdr_output': hdrOutputYes ? 'yes' : 'no',
        'target-colorspace-hint': 'yes',
        'target-colorspace-hint-mode': 'target',
        'ui_target_trc': wantedTrc,
        'target-trc': wantedTrc,
      };
    }

    Object.assign(state.props, batch);
    markChanged('hdr handling', isPassthrough ? 'Passthrough HDR to display' : 'Tone map HDR');
    render();
    await api('/api/mpv/set_batch', {
      method: 'POST',
      body: JSON.stringify({ settings: batch })
    });
  }

  const btnHdrPass = document.getElementById('btn-hdr-passthrough');
  if (btnHdrPass) btnHdrPass.addEventListener('click', () => { void setHdrHandlingMode('passthrough'); });
  const btnHdrTone = document.getElementById('btn-hdr-tonemap');
  if (btnHdrTone) btnHdrTone.addEventListener('click', () => { void setHdrHandlingMode('tonemap'); });

  const inpHdrOut = document.getElementById('inp-ui_hdr_output');
  if (inpHdrOut) {
    inpHdrOut.addEventListener('change', () => {
      const isPass = document.getElementById('btn-hdr-passthrough')?.classList.contains('on');
      void setHdrHandlingMode(isPass ? 'passthrough' : 'tonemap', inpHdrOut.checked);
    });
  }

  function syncRefreshRatePills(root=document) {
    const wrap = root.querySelector('#refresh-rate-pills') || document.getElementById('refresh-rate-pills');
    if (!wrap) return;
    if (_recentlySent['ui_refresh_rates'] && (Date.now() - _recentlySent['ui_refresh_rates']) < 2500) return;
    const raw = getStr('ui_refresh_rates', '23,24,50,59,60');
    const active = new Set(raw.split(',').map(s => s.trim()).filter(Boolean));
    wrap.querySelectorAll('.pill[data-rate]').forEach(btn => {
      btn.classList.toggle('on', active.has(btn.dataset.rate));
    });
    const valEl = document.getElementById('val-ui_refresh_rates');
    if (valEl) {
      const list = Array.from(active);
      valEl.textContent = list.length ? (list.join(', ') + ' Hz') : 'none';
    }
  }

  const rrPills = document.getElementById('refresh-rate-pills');
  if (rrPills) {
    rrPills.addEventListener('click', async (e) => {
      const b = e.target.closest('.pill[data-rate]');
      if (!b) return;
      b.classList.toggle('on');
      const selected = Array.from(rrPills.querySelectorAll('.pill.on[data-rate]')).map(x => x.dataset.rate);
      const valStr = selected.join(',');
      _recentlySent['ui_refresh_rates'] = Date.now();
      state.props['ui_refresh_rates'] = valStr;
      syncRefreshRatePills();
      markChanged('ui_refresh_rates', valStr || 'none');
      await api('/api/mpv/set', {method:'POST', body: JSON.stringify({name:'ui_refresh_rates', value:valStr})});
    });
  }

  // --- calibration helpers ---
  const applyLutBtn = document.getElementById('btn-apply-lut');
  if (applyLutBtn) applyLutBtn.addEventListener('click', async () => {
    const v = document.getElementById('inp-lut').value.trim();
    await api('/api/mpv/set', {method:'POST', body: JSON.stringify({name:'lut', value:v})});
    state.props['lut'] = v; markChanged('lut', v || '(cleared)'); render();
  });
  const clearLutBtn = document.getElementById('btn-clear-lut');
  if (clearLutBtn) clearLutBtn.addEventListener('click', async () => {
    const inp = document.getElementById('inp-lut');
    if (inp) inp.value = '';
    await api('/api/mpv/set', {method:'POST', body: JSON.stringify({name:'lut', value:''})});
    state.props['lut'] = ''; markChanged('lut','(cleared)'); render();
  });
  document.querySelectorAll('#page-calibration [data-set-target]').forEach(btn => btn.addEventListener('click', async () => {
    const v = Number(btn.dataset.setTarget);
    await api('/api/mpv/set', {method:'POST', body: JSON.stringify({name:'target-peak', value:v})});
    state.props['target-peak'] = v; markChanged('target-peak', v); render();
  }));

  // --- playback / info controls ---
  $('#btn-playpause').addEventListener('click', () => sendCommand(['cycle', 'pause']));
  $('#btn-seek-back').addEventListener('click', () => sendCommand(['seek', -30, 'relative']));
  $('#btn-seek-forward').addEventListener('click', () => sendCommand(['seek', 30, 'relative']));
  $('#btn-ch-prev').addEventListener('click', () => sendCommand(['add', 'chapter', -1]));
  $('#btn-ch-next').addEventListener('click', () => sendCommand(['add', 'chapter', 1]));

  const seek = $('#inp-seek');
  seek.addEventListener('pointerdown', () => { state.seekDragging = true; });
  seek.addEventListener('pointerup', () => { state.seekDragging = false; });
  seek.addEventListener('change', () => {
    const v = Number(seek.value || 0);
    state.seekDragging = false;
    sendCommand(['set_property', 'time-pos', v]);
  });
  seek.addEventListener('input', () => { const el=document.getElementById('pos-time'); if(el) el.textContent = fmtTime(Number(seek.value||0)); updateSliderFill(seek); });

  $('#sel-aid').addEventListener('change', async (e) => {
    const v = e.target.value;
    await api('/api/mpv/set', {method:'POST', body: JSON.stringify({name:'aid', value: coerceTrackValue(v)})});
  });
  $('#sel-sid').addEventListener('change', async (e) => {
    const v = e.target.value;
    await api('/api/mpv/set', {method:'POST', body: JSON.stringify({name:'sid', value: coerceTrackValue(v)})});
  });
  function coerceTrackValue(v) {
    if (v === 'no' || v === 'auto') return v;
    const n = Number(v); return Number.isFinite(n) ? n : v;
  }
  function renderTracks() {
    const tracks = Array.isArray(state.props?.['track-list']) ? state.props['track-list'] : [];
    const audio = tracks.filter(t => t && t.type === 'audio');
    const subs = tracks.filter(t => t && t.type === 'sub');
    const aid = state.props?.aid;
    const sid = state.props?.sid;
    const mk = (t, kind) => {
      const id = t.id;
      const label = [t.id, t.lang ? `[${t.lang}]` : null, t.title || null, t.codec ? `(${t.codec})` : null, t.default ? '- default' : null].filter(Boolean).join(' ');
      return `<option value="${escapeHtml(String(id))}">${escapeHtml(label)}</option>`;
    };
    const selAid = $('#sel-aid');
    const selSid = $('#sel-sid');
    const aidVal = String(aid ?? 'auto');
    const sidVal = String(sid ?? 'no');
    selAid.innerHTML = '<option value="auto">auto</option><option value="no">no</option>' + audio.map(mk).join('');
    selSid.innerHTML = '<option value="no">no</option><option value="auto">auto</option>' + subs.map(mk).join('');
    if ([...selAid.options].some(o=>o.value===aidVal)) selAid.value = aidVal;
    if ([...selSid.options].some(o=>o.value===sidVal)) selSid.value = sidVal;
  }

  // --- SDR banner toggle ---
  $('#btn-show-hdr-controls').addEventListener('click', () => {
    state.showHdrControls = !state.showHdrControls;
    updateDerivedUI();
  });

  // --- misc ---
  document.getElementById('btn-save-settings').addEventListener('click', async () => {
    const btn = document.getElementById('btn-save-settings');
    const old = btn.textContent;
    btn.disabled = true;
    btn.textContent = 'Saving...';
    try {
      const r = await api('/api/settings/save', {method:'POST', body: JSON.stringify({settings: state.props || {}})});
      btn.textContent = (r && r.ok) ? 'Saved' : 'Save failed';
      if (r && r.ok) showToast('Saved settings to webui_settings.json');
      else showToast((r && r.error) ? r.error : 'Save failed', true);
    } catch (e) {
      btn.textContent = 'Save failed';
      showToast('Save failed', true);
    } finally {
      setTimeout(() => { btn.textContent = old; btn.disabled = false; }, 1200);
    }
  });

  // --- polling / refresh ---
  async function refresh() {
    try {
      const snap = await api('/api/status');
      if (snap && typeof snap === 'object') {
        state.snapshot = snap;
        state.connected = !!snap.connected;
        state.props = snap.props || {};
        state.profilesData = snap.profiles || state.profilesData;
        render();
      }
    } catch (e) {
      // server unreachable? keep UI as-is
      console.warn('refresh failed', e);
    }
  }

  function render() {
    syncControls(document);
    updateDerivedUI();
    renderTracks();
    renderInfoState();
    renderToneCurve();
    renderAspectDiagram();
    updateAllSliderFills();
    syncContrastRecoveryPreset();
  }
  // --- init ---
  console.log('MPV WebUI layout build 2026-05-06s');
  bindControlEvents(document);
  updateAllSliderFills(document);
  // restore last-used UI screen/stretch defaults from saved settings (first startup defaults: 16:9 / stretch off)
  (async () => {
    try {
      const snap = await api('/api/status');
      const p = (snap && snap.props) ? snap.props : {};
      if (p['ui_screen_ar'] !== undefined) state.props['ui_screen_ar'] = String(p['ui_screen_ar']);
      if (p['ui_stretch_fill'] !== undefined) state.props['ui_stretch_fill'] = String(p['ui_stretch_fill']);
      if (snap && snap.connected === false) {
        // show saved mask/setting values when disconnected
        for (const k of ['video-margin-ratio-top','video-margin-ratio-bottom','video-margin-ratio-left','video-margin-ratio-right']) {
          if (p[k] !== undefined) state.props[k] = p[k];
        }
      }
      syncControls(document);
      renderAspectDiagram();
    } catch (e) { /* ignore */ }
  })();
  // initial render
  renderToneCurve();
  renderAspectDiagram();
  refresh();
  setInterval(refresh, 1500);
  // when tab regains visibility, refresh immediately
  document.addEventListener('visibilitychange', () => { if (!document.hidden) refresh(); });
})();
</script>
</body>
</html>
''' 

class Handler(BaseHTTPRequestHandler):
    server_version = "Holocron/1.0"

    def log_message(self, fmt, *args):
        # quieter console; uncomment for debugging
        # sys.stderr.write("%s - %s\n" % (self.address_string(), fmt % args))
        return

    def _send_json(self, status, obj):
        json_response(self, status, obj)

    def _read_json(self):
        raw = read_body(self)
        if not raw:
            return {}
        try:
            return json.loads(raw.decode("utf-8"))
        except Exception:
            return None

    def do_GET(self):
        parsed = urlparse(self.path)
        path = parsed.path
        if path == "/" or path == "/index.html":
            return text_response(self, 200, HTML_PAGE, "text/html; charset=utf-8")
        if path == "/favicon.ico":
            if ICON_ICO_PATH.exists():
                data = ICON_ICO_PATH.read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", "image/x-icon")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
                return
            return self._send_json(404, {"error": "not_found"})
        if path == "/assets/holocron-icon.svg":
            if ICON_SVG_PATH.exists():
                return text_response(self, 200, ICON_SVG_PATH.read_text(encoding="utf-8"), "image/svg+xml; charset=utf-8")
            return self._send_json(404, {"error": "not_found"})
        if path == "/assets/holocron-logo.svg":
            if LOGO_SVG_PATH.exists():
                return text_response(self, 200, LOGO_SVG_PATH.read_text(encoding="utf-8"), "image/svg+xml; charset=utf-8")
            return self._send_json(404, {"error": "not_found"})
        if path == "/api/status":
            return self._send_json(200, STATE.snapshot())
        if path == "/api/profiles":
            with STATE.lock:
                return self._send_json(200, STATE.profiles)
        if path == "/api/settings":
            with STATE.lock:
                return self._send_json(200, {"ok": True, "settings": STATE.saved_settings, "path": str(SETTINGS_PATH)})
        if path == "/api/config":
            with STATE.lock:
                return self._send_json(200, STATE.config)
        if path == "/api/backup/download":
            with STATE.lock:
                payload = {
                    "format": "mpv-webui-backup-v1",
                    "exported_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                    "config": STATE.config,
                    "profiles": STATE.profiles,
                }
            data = json.dumps(payload, indent=2, ensure_ascii=False).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Disposition", 'attachment; filename="mpv-webui-backup.json"')
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return
        if path == "/health":
            return self._send_json(200, {"ok": True})
        return self._send_json(404, {"error": "not_found"})

    def do_POST(self):
        parsed = urlparse(self.path)
        path = parsed.path
        body = self._read_json()
        if body is None:
            return self._send_json(400, {"ok": False, "error": "invalid_json"})

        if path == "/api/mpv/set":
            name = body.get("name")
            value = body.get("value")
            if not isinstance(name, str) or not name:
                return self._send_json(400, {"ok": False, "error": "missing_name"})
            value = normalize_setting_value(name, value)

            mask_keys = {"video-margin-ratio-top","video-margin-ratio-bottom","video-margin-ratio-left","video-margin-ratio-right"}
            if name in mask_keys or name in ("ui_stretch_fill", "ui_screen_ar"):
                with STATE.lock:
                    STATE.props[name] = value
                    STATE.saved_settings[name] = value
                    merged = {}
                    merged.update(STATE.saved_settings or {})
                    merged.update(STATE.props or {})
                merged[name] = value
                results = STATE.apply_mask_settings(merged)
                ok = all((r.get("result") or {}).get("error") == "success" for r in results)
                return self._send_json(200, {"ok": ok, "result": {"error": "success" if ok else "mask_apply_failed"}, "applied": results})

            if name in UI_SETTINGS:
                with STATE.lock:
                    STATE.props[name] = value
                    STATE.saved_settings[name] = value
                    cur_mode = normalize_setting_value("ui_hdr_mode", STATE.props.get("ui_hdr_mode", "tonemap"))
                    cur_out = normalize_setting_value("ui_hdr_output", STATE.props.get("ui_hdr_output", "no"))
                if name in ("ui_hdr_mode", "ui_hdr_output"):
                    STATE.hdr_ctrl.set_mode((cur_mode == "passthrough") or (cur_out == "yes"))
                return self._send_json(200, {"ok": True, "result": {"error": "stored_ui_setting"}})

            res = STATE.ipc.set_option(name, value)
            ok = res.get("error") == "success"
            with STATE.lock:
                if name == "tone-mapping-mode":
                    STATE._wanted_tmm = value
                    STATE.props[name] = value
                    if isinstance(STATE.saved_settings, dict):
                        STATE.saved_settings[name] = value
                elif name == "dither":
                    STATE._wanted_dither = value
                    STATE.props[name] = value
                    if isinstance(STATE.saved_settings, dict):
                        STATE.saved_settings[name] = value
                elif name in ("target-trc", "target-colorspace-hint-mode"):
                    if name == "target-trc":
                        STATE._wanted_trc = value
                    STATE.props[name] = value
                    if isinstance(STATE.saved_settings, dict):
                        STATE.saved_settings[name] = value
                    cur_peak = STATE.props.get("target-peak") or (STATE.saved_settings or {}).get("target-peak")
                    if cur_peak is not None:
                        STATE.ipc.set_option("target-peak", cur_peak)
                elif ok:
                    STATE.props[name] = value
                    if name in MANAGED_PROPS and isinstance(STATE.saved_settings, dict):
                        STATE.saved_settings[name] = value
            return self._send_json(200, {"ok": ok, "result": res})

        if path == "/api/mpv/set_batch":
            settings = body.get("settings")
            if not isinstance(settings, dict):
                return self._send_json(400, {"ok": False, "error": "missing_settings"})
            results = STATE.apply_settings(settings)
            with STATE.lock:
                for k, v in normalize_settings(settings).items():
                    if k in ALL_SETTINGS:
                        STATE.saved_settings[k] = v
            ok = any((r.get("result") or {}).get("error") == "success" for r in results) or not results
            return self._send_json(200, {"ok": ok, "applied": results})

        if path == "/api/mpv/command":
            cmd = body.get("command")
            if not isinstance(cmd, list) or not cmd:
                return self._send_json(400, {"ok": False, "error": "missing_command"})
            res = STATE.ipc.command(cmd)
            ok = res.get("error") == "success"
            return self._send_json(200, {"ok": ok, "result": res})

        if path == "/api/settings/save":
            settings = body.get("settings") if isinstance(body, dict) else None
            if not isinstance(settings, dict):
                settings = {}
            clean = normalize_settings(settings)
            # Fall back to current live/last-known mpv props if client payload is empty
            if not clean:
                with STATE.lock:
                    source = {}
                    source.update(STATE.saved_settings or {})
                    source.update(STATE.props or {})
                    source.update(STATE.last_good_props or {})
                    clean = normalize_settings({k: source.get(k) for k in ALL_SETTINGS if k in source})
            saved_path = save_saved_settings(clean)
            with STATE.lock:
                STATE.saved_settings = clean
                STATE._saved_settings_applied = True
            return self._send_json(200, {"ok": True, "path": saved_path, "count": len(clean)})

        if path == "/api/config":
            with STATE.lock:
                if "mpv_conf_path" in body:
                    STATE.config["mpv_conf_path"] = str(body["mpv_conf_path"])
                if "auto_apply_profiles" in body:
                    STATE.config["auto_apply_profiles"] = bool(body["auto_apply_profiles"])
                if "pipe" in body and isinstance(body["pipe"], str) and body["pipe"].strip():
                    new_pipe = body["pipe"].strip()
                    if new_pipe != STATE.config.get("pipe"):
                        STATE.config["pipe"] = new_pipe
                        STATE.ipc.close()
                        STATE.ipc = MPVIPC(new_pipe)
                save_json(CONFIG_PATH, STATE.config)
                return self._send_json(200, {"ok": True, "config": STATE.config})

        if path == "/api/profiles/save_current":
            name = (body.get("name") or "").strip()
            if not name:
                return self._send_json(400, {"ok": False, "error": "missing_name"})
            with STATE.lock:
                settings = {}
                for k in MANAGED_PROPS:
                    v = STATE.props.get(k)
                    if v is not None:
                        settings[k] = v
                # if disconnected, fall back to last_good_props
                if not settings:
                    for k in MANAGED_PROPS:
                        v = STATE.last_good_props.get(k)
                        if v is not None:
                            settings[k] = v
                pid = "p-" + re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:40] + "-" + str(int(time.time()) % 100000)
                prof = {"id": pid, "name": name, "settings": settings}
                STATE.profiles.setdefault("profiles", []).append(prof)
                save_json(PROFILES_PATH, STATE.profiles)
                return self._send_json(200, {"ok": True, "data": STATE.profiles, "profile": prof})

        if path == "/api/profiles/apply":
            pid = body.get("id")
            with STATE.lock:
                prof = next((p for p in STATE.profiles.get("profiles", []) if p.get("id") == pid), None)
            if not prof:
                return self._send_json(404, {"ok": False, "error": "profile_not_found"})
            settings = prof.get("settings") or {}
            results = STATE.apply_settings(settings)
            ok = any(r.get("result", {}).get("error") == "success" for r in results) or not results
            return self._send_json(200, {"ok": ok, "applied": prof.get("name"), "results": results})

        if path == "/api/profiles/rename":
            pid = body.get("id")
            name = (body.get("name") or "").strip()
            if not name:
                return self._send_json(400, {"ok": False, "error": "missing_name"})
            with STATE.lock:
                prof = next((p for p in STATE.profiles.get("profiles", []) if p.get("id") == pid), None)
                if not prof:
                    return self._send_json(404, {"ok": False, "error": "profile_not_found"})
                prof["name"] = name
                save_json(PROFILES_PATH, STATE.profiles)
                return self._send_json(200, {"ok": True, "data": STATE.profiles})

        if path == "/api/profiles/delete":
            pid = body.get("id")
            with STATE.lock:
                before = len(STATE.profiles.get("profiles", []))
                STATE.profiles["profiles"] = [p for p in STATE.profiles.get("profiles", []) if p.get("id") != pid]
                # also remove from rules
                rules = STATE.profiles.get("auto_rules") or {}
                for k, v in list(rules.items()):
                    if v == pid:
                        rules[k] = ""
                STATE.profiles["auto_rules"] = rules
                save_json(PROFILES_PATH, STATE.profiles)
                return self._send_json(200, {"ok": True, "data": STATE.profiles, "deleted": before - len(STATE.profiles["profiles"])})

        if path == "/api/profiles/rules":
            rules = body.get("auto_rules")
            if not isinstance(rules, dict):
                return self._send_json(400, {"ok": False, "error": "missing_rules"})
            with STATE.lock:
                clean = {}
                for k in ("HDR10 / PQ", "Dolby Vision", "HLG", "SDR"):
                    v = rules.get(k, "")
                    clean[k] = v if isinstance(v, str) else ""
                STATE.profiles["auto_rules"] = clean
                save_json(PROFILES_PATH, STATE.profiles)
                return self._send_json(200, {"ok": True, "data": STATE.profiles})

        if path == "/api/mpvconf/write":
            with STATE.lock:
                conf_path = STATE.config.get("mpv_conf_path") or detect_default_mpv_conf()
                settings = {}
                for k in MANAGED_PROPS:
                    v = STATE.props.get(k)
                    if v is None:
                        v = STATE.last_good_props.get(k)
                    if v is not None:
                        settings[k] = v
            try:
                result = mpv_conf_update(conf_path, settings)
                return self._send_json(200, {"ok": True, **result})
            except Exception as e:
                return self._send_json(500, {"ok": False, "error": str(e)})

        if path == "/api/backup/restore":
            # body may be full backup or just profiles
            data = body
            if "profiles" in data and isinstance(data["profiles"], dict):
                profiles = data["profiles"]
            elif "profiles" in data and isinstance(data["profiles"], list):
                profiles = {"profiles": data["profiles"], "auto_rules": data.get("auto_rules", {})}
            else:
                return self._send_json(400, {"ok": False, "error": "invalid_backup"})
            profiles.setdefault("profiles", [])
            profiles.setdefault("auto_rules", {})
            with STATE.lock:
                STATE.profiles = profiles
                save_json(PROFILES_PATH, STATE.profiles)
                if isinstance(data.get("config"), dict):
                    # keep pipe/mpv_conf_path if provided
                    for k in ("pipe","mpv_conf_path","auto_apply_profiles"):
                        if k in data["config"]:
                            STATE.config[k] = data["config"][k]
                    save_json(CONFIG_PATH, STATE.config)
                return self._send_json(200, {"ok": True, "data": STATE.profiles})

        return self._send_json(404, {"ok": False, "error": "not_found"})

def open_settings_url() -> None:
    webbrowser.open(f"http://127.0.0.1:{PORT}")

def start_server() -> ThreadingHTTPServer:
    """Start Holocron server and background poller; return the server object."""
    cfg = load_config()
    save_json(CONFIG_PATH, cfg)
    prof = load_profiles()
    save_json(PROFILES_PATH, prof)

    # Re-read config for this process run (safe if server.py is relaunched).
    with STATE.lock:
        STATE.config = cfg
        STATE.profiles = prof
        STATE.ipc.pipe_path = cfg.get("pipe", DEFAULT_PIPE)
        STATE.stop.clear()

    if not (STATE.poll_thread and STATE.poll_thread.is_alive()):
        STATE.poll_thread = threading.Thread(target=STATE.poll_loop, daemon=True, name="holocron-poll")
        STATE.poll_thread.start()

    server = ThreadingHTTPServer((HOST, PORT), Handler)
    t = threading.Thread(target=server.serve_forever, daemon=True, name="holocron-http")
    t.start()
    return server

def stop_server(server: ThreadingHTTPServer | None) -> None:
    STATE.stop.set()
    try:
        STATE.refresh_ctrl.restore()
    except Exception:
        pass
    try:
        STATE.hdr_ctrl.restore()
    except Exception:
        pass
    if server is not None:
        try:
            server.shutdown()
        except Exception:
            pass
        try:
            server.server_close()
        except Exception:
            pass

def run_console() -> None:
    """Run Holocron in console/debug mode."""
    server = start_server()
    print(f"Holocron running on http://127.0.0.1:{PORT}")
    print(f"IPC pipe: {STATE.config.get('pipe')}")
    print(f"mpv.conf: {STATE.config.get('mpv_conf_path')}")
    print("Press Ctrl+C to stop.")
    try:
        while True:
            time.sleep(0.5)
    except KeyboardInterrupt:
        pass
    finally:
        stop_server(server)

def _notify_error(title: str, message: str) -> None:
    if os.name != "nt":
        print(f"{title}: {message}", file=sys.stderr)
        return
    try:
        import ctypes
        ctypes.windll.user32.MessageBoxW(None, str(message), str(title), 0x10)
    except Exception:
        print(f"{title}: {message}", file=sys.stderr)

_TRAY_OPEN_BROWSER_ON_START = True

def run_tray() -> None:
    """Run Holocron with a Windows tray icon (madVR-style)."""
    if os.name != "nt":
        _notify_error("Holocron", "Tray mode is currently supported on Windows only.\nUse console mode instead.")
        return

    import ctypes
    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    shell32 = ctypes.WinDLL("shell32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

    # --- single instance guard ---
    mutex = kernel32.CreateMutexW(None, False, "Local\\HolocronWebUITrayMutex")
    ERROR_ALREADY_EXISTS = 183
    if mutex and kernel32.GetLastError() == ERROR_ALREADY_EXISTS:
        # Already running; just open settings page for convenience.
        open_settings_url()
        try:
            kernel32.CloseHandle(mutex)
        except Exception:
            pass
        return

    server = None
    try:
        server = start_server()
    except OSError as e:
        _notify_error("Holocron", f"Could not start Holocron server on port {PORT}.\n\n{e}\n\nIs another Holocron instance already running?")
        try:
            if mutex:
                kernel32.CloseHandle(mutex)
        except Exception:
            pass
        return
    except Exception as e:
        _notify_error("Holocron", f"Could not start Holocron server.\n\n{e}")
        try:
            if mutex:
                kernel32.CloseHandle(mutex)
        except Exception:
            pass
        return

    # Win32 constants/types
    WM_DESTROY = 0x0002
    WM_COMMAND = 0x0111
    WM_USER = 0x0400
    WM_TRAYICON = WM_USER + 20
    WM_LBUTTONDBLCLK = 0x0203
    WM_RBUTTONUP = 0x0205
    WM_CONTEXTMENU = 0x007B

    NIM_ADD = 0x00000000
    NIM_DELETE = 0x00000002
    NIF_MESSAGE = 0x00000001
    NIF_ICON = 0x00000002
    NIF_TIP = 0x00000004

    IMAGE_ICON = 1
    LR_LOADFROMFILE = 0x0010
    LR_DEFAULTSIZE = 0x0040

    TPM_RIGHTBUTTON = 0x0002
    TPM_RETURNCMD = 0x0100
    TPM_NONOTIFY = 0x0080

    MF_STRING = 0x0000
    MF_SEPARATOR = 0x0800
    MF_DEFAULT = 0x1000

    ID_TRAY_OPEN = 1001
    ID_TRAY_EXIT = 1002

    # Ensure GetLastError is preserved where needed.
    kernel32.GetLastError.restype = wintypes.DWORD
    kernel32.CreateMutexW.argtypes = [wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR]
    kernel32.CreateMutexW.restype = wintypes.HANDLE

    WNDPROCTYPE = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)

    class WNDCLASSEXW(ctypes.Structure):
        _fields_ = [
            ("cbSize", wintypes.UINT),
            ("style", wintypes.UINT),
            ("lpfnWndProc", WNDPROCTYPE),
            ("cbClsExtra", ctypes.c_int),
            ("cbWndExtra", ctypes.c_int),
            ("hInstance", wintypes.HINSTANCE),
            ("hIcon", wintypes.HICON),
            ("hCursor", wintypes.HANDLE),
            ("hbrBackground", wintypes.HANDLE),
            ("lpszMenuName", wintypes.LPCWSTR),
            ("lpszClassName", wintypes.LPCWSTR),
            ("hIconSm", wintypes.HICON),
        ]

    class NOTIFYICONDATAW(ctypes.Structure):
        _fields_ = [
            ("cbSize", wintypes.DWORD),
            ("hWnd", wintypes.HWND),
            ("uID", wintypes.UINT),
            ("uFlags", wintypes.UINT),
            ("uCallbackMessage", wintypes.UINT),
            ("hIcon", wintypes.HICON),
            ("szTip", wintypes.WCHAR * 128),
        ]

    class POINT(ctypes.Structure):
        _fields_ = [("x", wintypes.LONG), ("y", wintypes.LONG)]

    user32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    user32.DefWindowProcW.restype = ctypes.c_ssize_t
    user32.CreateWindowExW.argtypes = [
        wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
        ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
        wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID,
    ]
    user32.CreateWindowExW.restype = wintypes.HWND
    shell32.Shell_NotifyIconW.argtypes = [wintypes.DWORD, ctypes.POINTER(NOTIFYICONDATAW)]
    shell32.Shell_NotifyIconW.restype = wintypes.BOOL
    user32.LoadImageW.argtypes = [wintypes.HINSTANCE, wintypes.LPCWSTR, wintypes.UINT, ctypes.c_int, ctypes.c_int, wintypes.UINT]
    user32.LoadImageW.restype = wintypes.HANDLE
    user32.LoadIconW.argtypes = [wintypes.HINSTANCE, wintypes.LPCWSTR]
    user32.LoadIconW.restype = wintypes.HICON
    user32.CreatePopupMenu.argtypes = []
    user32.CreatePopupMenu.restype = wintypes.HMENU
    user32.AppendMenuW.argtypes = [wintypes.HMENU, wintypes.UINT, ctypes.c_size_t, wintypes.LPCWSTR]
    user32.AppendMenuW.restype = wintypes.BOOL
    user32.GetCursorPos.argtypes = [ctypes.POINTER(POINT)]
    user32.GetCursorPos.restype = wintypes.BOOL
    user32.SetForegroundWindow.argtypes = [wintypes.HWND]
    user32.SetForegroundWindow.restype = wintypes.BOOL
    user32.TrackPopupMenu.argtypes = [wintypes.HMENU, wintypes.UINT, ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.HWND, ctypes.c_void_p]
    user32.TrackPopupMenu.restype = ctypes.c_int
    user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    user32.PostMessageW.restype = wintypes.BOOL
    user32.DestroyMenu.argtypes = [wintypes.HMENU]
    user32.DestroyMenu.restype = wintypes.BOOL
    user32.DestroyWindow.argtypes = [wintypes.HWND]
    user32.DestroyWindow.restype = wintypes.BOOL
    user32.PostQuitMessage.argtypes = [ctypes.c_int]
    user32.PostQuitMessage.restype = None
    user32.RegisterClassExW.argtypes = [ctypes.POINTER(WNDCLASSEXW)]
    user32.RegisterClassExW.restype = wintypes.ATOM
    user32.TranslateMessage.argtypes = [ctypes.POINTER(wintypes.MSG)]
    user32.TranslateMessage.restype = wintypes.BOOL
    user32.DispatchMessageW.argtypes = [ctypes.POINTER(wintypes.MSG)]
    user32.DispatchMessageW.restype = ctypes.c_ssize_t
    user32.GetMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT]
    user32.GetMessageW.restype = wintypes.BOOL

    hinstance = kernel32.GetModuleHandleW(None)
    class_name = "HolocronTrayWindow"

    # Load icon (.ico) if present; fall back to a stock app icon.
    hicon = None
    if ICON_ICO_PATH.exists():
        hicon = user32.LoadImageW(None, str(ICON_ICO_PATH), IMAGE_ICON, 0, 0, LR_LOADFROMFILE | LR_DEFAULTSIZE)
    if not hicon:
        # IDI_APPLICATION = 32512
        hicon = user32.LoadIconW(None, wintypes.LPCWSTR(32512))

    nid = NOTIFYICONDATAW()
    hwnd = None

    def _remove_tray_icon() -> None:
        try:
            if nid.hWnd:
                shell32.Shell_NotifyIconW(NIM_DELETE, ctypes.byref(nid))
        except Exception:
            pass

    def _show_menu() -> None:
        menu = user32.CreatePopupMenu()
        if not menu:
            return
        try:
            user32.AppendMenuW(menu, MF_STRING | MF_DEFAULT, ID_TRAY_OPEN, "Open settings")
            user32.AppendMenuW(menu, MF_SEPARATOR, 0, None)
            user32.AppendMenuW(menu, MF_STRING, ID_TRAY_EXIT, "Exit")

            pt = POINT()
            user32.GetCursorPos(ctypes.byref(pt))
            # Required so menu dismisses correctly when clicking outside.
            user32.SetForegroundWindow(hwnd)
            cmd = user32.TrackPopupMenu(
                menu,
                TPM_RIGHTBUTTON | TPM_RETURNCMD | TPM_NONOTIFY,
                pt.x,
                pt.y,
                0,
                hwnd,
                None,
            )
            # Required per Win32 menu docs.
            user32.PostMessageW(hwnd, 0x0000, 0, 0)  # WM_NULL
            if cmd == ID_TRAY_OPEN:
                open_settings_url()
            elif cmd == ID_TRAY_EXIT:
                user32.DestroyWindow(hwnd)
        finally:
            user32.DestroyMenu(menu)

    @WNDPROCTYPE
    def wnd_proc(hWnd, msg, wParam, lParam):
        if msg == WM_TRAYICON:
            if lParam in (WM_RBUTTONUP, WM_CONTEXTMENU):
                _show_menu()
                return 0
            if lParam == WM_LBUTTONDBLCLK:
                open_settings_url()
                return 0
            return 0
        if msg == WM_COMMAND:
            cmd_id = int(wParam) & 0xFFFF
            if cmd_id == ID_TRAY_OPEN:
                open_settings_url()
                return 0
            if cmd_id == ID_TRAY_EXIT:
                user32.DestroyWindow(hWnd)
                return 0
        if msg == WM_DESTROY:
            _remove_tray_icon()
            user32.PostQuitMessage(0)
            return 0
        return user32.DefWindowProcW(hWnd, msg, wParam, lParam)

    wndclass = WNDCLASSEXW()
    wndclass.cbSize = ctypes.sizeof(WNDCLASSEXW)
    wndclass.lpfnWndProc = wnd_proc
    wndclass.hInstance = hinstance
    wndclass.lpszClassName = class_name
    wndclass.hIcon = hicon
    wndclass.hIconSm = hicon
    atom = user32.RegisterClassExW(ctypes.byref(wndclass))
    if not atom:
        err = ctypes.get_last_error()
        # 1410 = class already exists; can happen on reload-like scenarios.
        if err != 1410:
            stop_server(server)
            _notify_error("Holocron", f"Could not create tray window class (Win32 error {err}).")
            try:
                if mutex:
                    kernel32.CloseHandle(mutex)
            except Exception:
                pass
            return

    hwnd = user32.CreateWindowExW(
        0, class_name, APP_NAME, 0,
        0, 0, 0, 0,
        0, 0, hinstance, None,
    )
    if not hwnd:
        err = ctypes.get_last_error()
        stop_server(server)
        _notify_error("Holocron", f"Could not create tray window (Win32 error {err}).")
        try:
            if mutex:
                kernel32.CloseHandle(mutex)
        except Exception:
            pass
        return

    nid.cbSize = ctypes.sizeof(NOTIFYICONDATAW)
    nid.hWnd = hwnd
    nid.uID = 1
    nid.uFlags = NIF_MESSAGE | NIF_ICON | NIF_TIP
    nid.uCallbackMessage = WM_TRAYICON
    nid.hIcon = hicon
    tip = f"{APP_NAME} (mpv WebUI)"
    nid.szTip = tip[:127]

    if not shell32.Shell_NotifyIconW(NIM_ADD, ctypes.byref(nid)):
        stop_server(server)
        _notify_error("Holocron", "Could not add Holocron tray icon.")
        try:
            user32.DestroyWindow(hwnd)
        except Exception:
            pass
        try:
            if mutex:
                kernel32.CloseHandle(mutex)
        except Exception:
            pass
        return

    # Open settings on startup for convenience (like a launcher).
    if _TRAY_OPEN_BROWSER_ON_START:
        open_settings_url()

    msg = wintypes.MSG()
    try:
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))
    finally:
        _remove_tray_icon()
        stop_server(server)
        try:
            if mutex:
                kernel32.CloseHandle(mutex)
        except Exception:
            pass


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Holocron - mpv WebUI server / tray launcher")
    parser.add_argument("--tray", action="store_true", help="Run with a Windows tray icon (no console UI).")
    parser.add_argument("--no-browser", action="store_true", help="(tray mode) Do not open the browser on startup.")
    args = parser.parse_args(argv)

    global _TRAY_OPEN_BROWSER_ON_START
    if args.tray:
        _TRAY_OPEN_BROWSER_ON_START = not args.no_browser
        run_tray()
        return

    run_console()


if __name__ == "__main__":
    main()
