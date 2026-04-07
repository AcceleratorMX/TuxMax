#!/usr/bin/env python3
"""
TuxMax Daemon — background service for AIO cooler LCD displays.

Reads system sensor data (CPU/GPU temperatures, fan RPM) via lm-sensors
and sends it to a USB HID LCD device for real-time display.

Supported devices:
    - Enermax ETS-T41 Digital ARGB (ETS-T41D-ARGB), VID 0x2E3C / PID 0x0A12

Configuration is loaded from ~/.config/tuxmax/config.json and is
hot-reloaded whenever the file changes on disk.
"""

import hid
import time
import subprocess
import re
import signal
import sys
import json
import os
import pwd
from pathlib import Path

# ---------------------------------------------------------------------------
# HID device identifiers
# ---------------------------------------------------------------------------
VID = 0x2E3C
PID = 0x0A12

# ---------------------------------------------------------------------------
# Display mode constants (sent as byte in HID packet)
# ---------------------------------------------------------------------------
MODE_CPU_C = 0x01
MODE_CPU_F = 0x02
MODE_GPU_C = 0x04
MODE_GPU_F = 0x08
MODE_RPM   = 0x10

# ---------------------------------------------------------------------------
# Configuration path resolution
# ---------------------------------------------------------------------------

def _resolve_config_path() -> Path:
    """Return the path to the user's config file.

    When running as root via systemd, ``Path.home()`` resolves to ``/root/``.
    To find the *real* user's config we check:
      1. ``TUXMAX_USER`` environment variable (injected by the systemd unit)
      2. ``SUDO_USER`` (set automatically by sudo)
      3. Fall back to ``Path.home()``
    """
    for env_var in ("TUXMAX_USER", "SUDO_USER"):
        username = os.environ.get(env_var)
        if username:
            try:
                home = Path(pwd.getpwnam(username).pw_dir)
                return home / ".config" / "tuxmax" / "config.json"
            except KeyError:
                continue
    return Path.home() / ".config" / "tuxmax" / "config.json"


CONFIG_PATH = _resolve_config_path()

# ---------------------------------------------------------------------------
# HID packet builder
# ---------------------------------------------------------------------------

def build_packet(mode: int, cpu_c: int = 0, cpu_f: int = 0,
                 gpu_c: int = 0, gpu_f: int = 0, rpm: int = 0) -> bytes:
    """Build the 64-byte HID payload expected by the microcontroller.

    Byte layout (1-indexed, byte 0 is the HID report ID):
        [1] = 0x20  (command header)
        [2] = mode  (which screen to display)
        [7] = CPU °C   [8] = CPU °F
       [10] = GPU °C  [11] = GPU °F
       [12] = RPM high byte  [13] = RPM low byte
    """
    pkt = [0x00] * 65
    pkt[1], pkt[2] = 0x20, mode
    pkt[7], pkt[8] = cpu_c & 0xFF, cpu_f & 0xFF
    pkt[10], pkt[11] = gpu_c & 0xFF, gpu_f & 0xFF
    pkt[12], pkt[13] = (rpm >> 8) & 0xFF, rpm & 0xFF
    return bytes(pkt)

# ---------------------------------------------------------------------------
# Sensor readers
# ---------------------------------------------------------------------------

def get_cpu_temp() -> float:
    """Read CPU temperature via ``sensors -u`` (lm-sensors).

    Tries common label patterns for AMD (Tctl) and Intel (Package id 0,
    Core 0) processors.
    """
    try:
        out = subprocess.check_output(["sensors", "-u"], text=True, timeout=2)
        for pattern in [
            r'Tctl:\s+temp\d+_input:\s+([\d.]+)',
            r'Package id 0:\s+temp\d+_input:\s+([\d.]+)',
            r'Core 0:\s+temp\d+_input:\s+([\d.]+)',
        ]:
            m = re.search(pattern, out)
            if m:
                return float(m.group(1))
    except Exception:
        pass
    return 0.0


def get_gpu_temp() -> float:
    """Read GPU temperature.

    Tries ``nvidia-smi`` first (NVIDIA GPUs), then falls back to the
    ``edge`` sensor from lm-sensors (AMD GPUs).
    """
    # NVIDIA
    try:
        out = subprocess.check_output(
            ["nvidia-smi", "--query-gpu=temperature.gpu",
             "--format=csv,noheader,nounits"],
            text=True, timeout=2,
        )
        return float(out.strip().split("\n")[0])
    except Exception:
        pass
    # AMD / integrated
    try:
        out = subprocess.check_output(["sensors", "-u"], text=True, timeout=2)
        m = re.search(r'edge:\s+temp\d+_input:\s+([\d.]+)', out)
        if m:
            return float(m.group(1))
    except Exception:
        pass
    return 0.0


def get_fan_rpm(fan_index: int = 0) -> int:
    """Read fan RPM from lm-sensors.

    *fan_index* selects which fan to report when multiple fans are detected.
    """
    try:
        out = subprocess.check_output(["sensors", "-u"], text=True, timeout=2)
        fans = re.findall(r'fan\d+_input:\s*([\d.]+)', out)
        if fans and fan_index < len(fans):
            return int(float(fans[fan_index]))
    except Exception:
        pass
    return 0

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

DEFAULT_CONFIG: dict = {
    "unit": "C",
    "interval": 2.0,
    "show_cpu": True,
    "show_gpu": True,
    "show_rpm": True,
    "fan_index": 0,
}


def load_config() -> dict:
    """Load user configuration, falling back to defaults for missing keys."""
    try:
        if CONFIG_PATH.exists():
            with open(CONFIG_PATH, "r") as f:
                return {**DEFAULT_CONFIG, **json.load(f)}
    except Exception:
        pass
    return dict(DEFAULT_CONFIG)


def get_active_modes(cfg: dict) -> list[int]:
    """Return a list of display modes enabled in *cfg*."""
    modes: list[int] = []
    if cfg["show_cpu"]:
        modes.append(MODE_CPU_C if cfg["unit"] == "C" else MODE_CPU_F)
    if cfg["show_gpu"]:
        modes.append(MODE_GPU_C if cfg["unit"] == "C" else MODE_GPU_F)
    if cfg["show_rpm"]:
        modes.append(MODE_RPM)
    return modes if modes else [MODE_CPU_C]

# ---------------------------------------------------------------------------
# Main loop
# ---------------------------------------------------------------------------

def run_daemon() -> None:
    """Entry-point: open the HID device and continuously push sensor data."""
    print(f"[TuxMax] Config path : {CONFIG_PATH}")
    print(f"[TuxMax] Config found: {CONFIG_PATH.exists()}")

    try:
        device = hid.device()
        device.open(VID, PID)
        device.set_nonblocking(True)
        print("[TuxMax] HID device opened successfully.")
    except Exception as e:
        print(f"[TuxMax] Error: cannot open HID device — {e}")
        sys.exit(1)

    # Graceful shutdown on SIGINT / SIGTERM
    def _shutdown(sig, frame):
        print("[TuxMax] Shutting down…")
        device.close()
        sys.exit(0)

    signal.signal(signal.SIGINT, _shutdown)
    signal.signal(signal.SIGTERM, _shutdown)

    # Timing
    heartbeat = 1.0          # seconds between HID writes
    time_since_rotation = 0.0
    mode_idx = 0

    cfg = load_config()
    active_modes = get_active_modes(cfg)
    last_config_mtime: float = 0

    print(f"[TuxMax] Active modes: {active_modes}, interval: {cfg['interval']}s")

    while True:
        # Hot-reload config when the file is modified
        if CONFIG_PATH.exists():
            mtime = CONFIG_PATH.stat().st_mtime
            if mtime > last_config_mtime:
                cfg = load_config()
                active_modes = get_active_modes(cfg)
                last_config_mtime = mtime
                mode_idx = 0
                time_since_rotation = cfg["interval"]  # trigger immediate switch
                print(f"[TuxMax] Config reloaded — modes: {active_modes}, "
                      f"interval: {cfg['interval']}s")

        # Read sensors
        cpu_c = round(get_cpu_temp())
        gpu_c = round(get_gpu_temp())
        rpm   = get_fan_rpm(cfg["fan_index"])
        cpu_f = round(cpu_c * 9 / 5 + 32)
        gpu_f = round(gpu_c * 9 / 5 + 32)

        # Rotate display mode
        if time_since_rotation >= cfg["interval"]:
            mode_idx = (mode_idx + 1) % len(active_modes)
            time_since_rotation = 0.0

        # Send packet
        current_mode = active_modes[mode_idx]
        pkt = build_packet(current_mode,
                           cpu_c=cpu_c, cpu_f=cpu_f,
                           gpu_c=gpu_c, gpu_f=gpu_f,
                           rpm=rpm)
        device.write(pkt)

        time.sleep(heartbeat)
        time_since_rotation += heartbeat


if __name__ == "__main__":
    run_daemon()