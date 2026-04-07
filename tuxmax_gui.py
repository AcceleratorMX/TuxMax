#!/usr/bin/env python3
"""
TuxMax GUI — desktop configurator for the TuxMax daemon.

Provides a dark-themed control panel (CustomTkinter) that lets the user:
  • Start / stop the systemd daemon
  • Choose temperature unit (Celsius / Fahrenheit)
  • Set the display rotation interval (1–30 s)
  • Enable / disable individual display modes (CPU, GPU, Fan RPM)

Settings are persisted to ``~/.config/tuxmax/config.json`` and picked up
by the daemon automatically via file-change detection.
"""

import customtkinter as ctk
import json
import subprocess
from pathlib import Path

# ---------------------------------------------------------------------------
# Appearance
# ---------------------------------------------------------------------------
ctk.set_appearance_mode("Dark")
ctk.set_default_color_theme("blue")

# ---------------------------------------------------------------------------
# Config location (always relative to the current user's home)
# ---------------------------------------------------------------------------
CONFIG_PATH = Path.home() / ".config" / "tuxmax" / "config.json"

DEFAULT_CONFIG: dict = {
    "unit": "C",
    "interval": 2.0,
    "show_cpu": True,
    "show_gpu": True,
    "show_rpm": True,
    "fan_index": 0,
}

# ---------------------------------------------------------------------------
# Main window
# ---------------------------------------------------------------------------

class TuxMaxGUI(ctk.CTk):
    """Top-level application window."""

    def __init__(self) -> None:
        super().__init__()

        self.title("TuxMax Control")
        self.geometry("450x380")
        self.resizable(False, False)

        self.cfg = self._load_config()
        self._build_ui()

    # ----- UI construction ------------------------------------------------

    def _build_ui(self) -> None:
        # -- Header & daemon toggle ----------------------------------------
        header = ctk.CTkFrame(self, fg_color="transparent")
        header.pack(fill="x", padx=20, pady=(20, 10))

        ctk.CTkLabel(
            header, text="TuxMax Control",
            font=ctk.CTkFont(size=20, weight="bold"),
        ).pack(side="left")

        self.daemon_switch = ctk.CTkSwitch(
            header, text="Daemon ON", command=self._toggle_daemon,
        )
        self.daemon_switch.pack(side="right")
        self._refresh_daemon_status()

        # -- General settings ----------------------------------------------
        ctk.CTkLabel(
            self, text="General Settings",
            text_color="#3B8ED0", font=ctk.CTkFont(weight="bold"),
        ).pack(anchor="w", padx=20, pady=(10, 0))

        gen_frame = ctk.CTkFrame(self)
        gen_frame.pack(fill="x", padx=20, pady=5)

        ctk.CTkLabel(gen_frame, text="Temperature Unit:").grid(
            row=0, column=0, padx=15, pady=10, sticky="w",
        )
        self.unit_seg = ctk.CTkSegmentedButton(
            gen_frame, values=["Celsius", "Fahrenheit"],
            command=self._save_config,
        )
        self.unit_seg.grid(row=0, column=1, padx=15, pady=10, sticky="e")
        self.unit_seg.set("Celsius" if self.cfg["unit"] == "C" else "Fahrenheit")

        self.interval_lbl = ctk.CTkLabel(
            gen_frame, text=f"Rotation Interval: {self.cfg['interval']}s",
        )
        self.interval_lbl.grid(row=1, column=0, padx=15, pady=10, sticky="w")

        self.interval_slider = ctk.CTkSlider(
            gen_frame, from_=1, to=30, number_of_steps=29,
            command=self._on_interval_slide,
        )
        self.interval_slider.grid(row=1, column=1, padx=15, pady=10, sticky="e")
        self.interval_slider.set(self.cfg["interval"])
        self.interval_slider.bind("<ButtonRelease-1>", lambda _: self._save_config())

        # -- Display modes -------------------------------------------------
        ctk.CTkLabel(
            self, text="Display Modes",
            text_color="#3B8ED0", font=ctk.CTkFont(weight="bold"),
        ).pack(anchor="w", padx=20, pady=(15, 0))

        disp_frame = ctk.CTkFrame(self)
        disp_frame.pack(fill="x", padx=20, pady=5)

        self.chk_cpu = ctk.CTkCheckBox(
            disp_frame, text="CPU Temp", command=self._save_config,
        )
        self.chk_cpu.grid(row=0, column=0, padx=15, pady=15, sticky="w")
        if self.cfg["show_cpu"]:
            self.chk_cpu.select()

        self.chk_gpu = ctk.CTkCheckBox(
            disp_frame, text="GPU Temp", command=self._save_config,
        )
        self.chk_gpu.grid(row=0, column=1, padx=15, pady=15, sticky="w")
        if self.cfg["show_gpu"]:
            self.chk_gpu.select()

        self.chk_rpm = ctk.CTkCheckBox(
            disp_frame, text="Fan Speed", command=self._save_config,
        )
        self.chk_rpm.grid(row=1, column=0, padx=15, pady=15, sticky="w")
        if self.cfg["show_rpm"]:
            self.chk_rpm.select()

    # ----- Callbacks ------------------------------------------------------

    def _on_interval_slide(self, value: float) -> None:
        self.interval_lbl.configure(text=f"Rotation Interval: {int(value)}s")

    # ----- Config persistence ---------------------------------------------

    def _load_config(self) -> dict:
        if CONFIG_PATH.exists():
            try:
                with open(CONFIG_PATH, "r") as f:
                    return {**DEFAULT_CONFIG, **json.load(f)}
            except Exception:
                pass
        return dict(DEFAULT_CONFIG)

    def _save_config(self, *_args) -> None:
        self.cfg.update({
            "unit": "C" if self.unit_seg.get() == "Celsius" else "F",
            "interval": int(self.interval_slider.get()),
            "show_cpu": bool(self.chk_cpu.get()),
            "show_gpu": bool(self.chk_gpu.get()),
            "show_rpm": bool(self.chk_rpm.get()),
        })
        CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
        with open(CONFIG_PATH, "w") as f:
            json.dump(self.cfg, f, indent=4)

    # ----- Daemon management ----------------------------------------------

    def _refresh_daemon_status(self) -> None:
        try:
            res = subprocess.run(
                ["systemctl", "is-active", "tuxmax.service"],
                capture_output=True, text=True,
            )
            if res.stdout.strip() == "active":
                self.daemon_switch.select()
                self.daemon_switch.configure(text="Daemon ON")
            else:
                self.daemon_switch.deselect()
                self.daemon_switch.configure(text="Daemon OFF")
        except Exception:
            pass

    def _toggle_daemon(self) -> None:
        action = "start" if self.daemon_switch.get() else "stop"
        try:
            subprocess.run(
                ["pkexec", "systemctl", action, "tuxmax.service"],
                check=True,
            )
            label = "Daemon ON" if self.daemon_switch.get() else "Daemon OFF"
            self.daemon_switch.configure(text=label)
        except subprocess.CalledProcessError:
            self._refresh_daemon_status()


# ---------------------------------------------------------------------------
# Entry-point
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    app = TuxMaxGUI()
    app.mainloop()