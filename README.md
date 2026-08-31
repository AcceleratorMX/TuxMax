# TuxMax

**Real-time system monitoring on your Enermax AIO cooler's LCD display.**

TuxMax is a lightweight Linux daemon + GUI that pushes live CPU/GPU temperatures and fan RPM data to the built-in LCD screen on compatible AIO liquid coolers.

![TuxMax GUI](screenshots/gui.png)

## Supported Hardware

| Cooler | VID:PID | Status |
|---|---|---|
| Enermax ETS-T41 Digital ARGB (ETS-T41D-ARGB) | `2E3C:0A12` | ✅ Tested |
| Enermax ETS-TD60 Digital ARGB (ETS-TD60D) | `2E3C:0A12` | ✅ Tested |

> **Note:** Other Enermax models sharing the same HID protocol will likely work.
> If you have a different AIO with an LCD screen, feel free to open an issue — PRs welcome!

## Features

- 🌡️ **CPU & GPU temperature** — reads via `lm-sensors` (AMD/Intel) and `nvidia-smi` (NVIDIA)
- 🌀 **Fan RPM** — any fan reported by `lm-sensors`
- 🔄 **Auto-rotation** — cycles through enabled display modes at a configurable interval
- 🎛️ **GUI configurator** — dark-themed control panel with instant apply (no restart needed)
- ⚙️ **Hot-reload** — the daemon watches the config file and picks up changes automatically
- 🔒 **Passwordless control** — Polkit rule lets the GUI start/stop the daemon without `sudo`

## Quick Start

### Prerequisites

- Linux (tested on CachyOS / Arch, also supports Debian/Ubuntu and Fedora)
- Python 3.10+
- `lm-sensors` installed and configured (`sudo sensors-detect`)

### Install

```bash
git clone https://github.com/AcceleratorMX/TuxMax.git
cd TuxMax
sudo ./install.sh
```

The installer will:
1. Check and install missing system & Python dependencies
2. Build the GUI binary with PyInstaller
3. Install the daemon and GUI to `/usr/local/bin/`
4. Create and start a systemd service
5. Add a Polkit rule for passwordless daemon control
6. Add a udev rule for HID device access
7. Create a desktop launcher

### Uninstall

```bash
sudo ./install.sh --remove
```

## Usage

### GUI

Launch **TuxMax Control** from your application menu, or run:

```bash
tuxmax-gui
```

The GUI allows you to:
- **Toggle the daemon** on/off with the switch in the top-right corner
- **Choose temperature unit** — Celsius or Fahrenheit
- **Set rotation interval** — how long each screen is displayed (1–30 seconds)
- **Enable/disable modes** — CPU Temp, GPU Temp, Fan Speed

All changes are saved instantly and applied without restarting the daemon.

### Daemon

The daemon runs as a systemd service:

```bash
# Check status
systemctl status tuxmax.service

# View logs
journalctl -u tuxmax.service -f

# Manual start/stop
sudo systemctl start tuxmax.service
sudo systemctl stop tuxmax.service
```

### Configuration

Config is stored at `~/.config/tuxmax/config.json`:

```json
{
    "unit": "C",
    "interval": 5,
    "show_cpu": true,
    "show_gpu": true,
    "show_rpm": true,
    "fan_index": 0
}
```

| Key | Type | Default | Description |
|---|---|---|---|
| `unit` | `"C"` / `"F"` | `"C"` | Temperature unit |
| `interval` | `int` | `5` | Seconds between display mode rotation |
| `show_cpu` | `bool` | `true` | Show CPU temperature screen |
| `show_gpu` | `bool` | `true` | Show GPU temperature screen |
| `show_rpm` | `bool` | `true` | Show fan RPM screen |
| `fan_index` | `int` | `0` | Which fan to read (0 = first fan from `sensors`) |

## Architecture

```
┌─────────────────┐          config.json          ┌──────────────────┐
│   tuxmax-gui    │ ──── writes to ──────────────▶ │                  │
│  (user space)   │                                │  ~/.config/      │
└─────────────────┘                                │  tuxmax/         │
                                                   │  config.json     │
┌─────────────────┐          watches file          │                  │
│  tuxmax-daemon  │ ◀─── reads from ────────────── │                  │
│  (systemd/root) │                                └──────────────────┘
│                 │
│  sensors ───▶ HID device (USB)
└─────────────────┘
```

The GUI and daemon communicate **only through the config file** — no IPC, no sockets.
The daemon polls the file's modification time every loop iteration and reloads on change.

## Troubleshooting

### Daemon can't find my config

Check that the systemd unit has the correct `TUXMAX_USER`:

```bash
systemctl show tuxmax.service | grep Environment
# Should show: Environment=TUXMAX_USER=your_username
```

Verify in the logs:

```bash
journalctl -u tuxmax.service | head -5
# Should show: [TuxMax] Config path: /home/your_username/.config/tuxmax/config.json
```

### HID device not found

1. Make sure the cooler is connected via USB
2. Check that the udev rule exists: `cat /etc/udev/rules.d/99-tuxmax.rules`
3. Verify the device is visible: `lsusb | grep 2E3C`
4. Try reloading udev: `sudo udevadm control --reload-rules && sudo udevadm trigger`

### GUI asks for password every time

The Polkit rule should prevent this. Verify it exists:

```bash
cat /etc/polkit-1/rules.d/10-tuxmax.rules
```

If missing, re-run `sudo ./install.sh`.

### No temperature readings

Make sure `lm-sensors` is configured:

```bash
sudo sensors-detect   # say YES to all prompts
sensors               # verify output
```

## Contributing

Contributions are welcome! If you have a different AIO cooler model:

1. Find its USB VID:PID with `lsusb`
2. Try running with those IDs and see if the HID protocol matches
3. Open an issue or PR with your findings

## License

This project is licensed under the [MIT License](LICENSE).
