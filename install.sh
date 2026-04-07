#!/bin/bash
# ──────────────────────────────────────────────────────────────────────────
# TuxMax — All-in-one installer
#
# This script:
#   1. Checks / installs system dependencies
#   2. Builds the GUI binary via PyInstaller
#   3. Installs the daemon and GUI into /usr/local/bin
#   4. Creates a systemd service with the correct TUXMAX_USER env var
#   5. Creates a Polkit rule so the GUI can start/stop the daemon
#      without a password prompt
#   6. Adds udev rule for HID device access
#   7. Creates a .desktop launcher
#
# Usage:
#   sudo ./install.sh          — install for the user who called sudo
#   sudo ./install.sh --remove — uninstall everything
# ──────────────────────────────────────────────────────────────────────────

set -euo pipefail

# ── Colours ───────────────────────────────────────────────────────────────
RED='\033[0;31m'; GREEN='\033[0;32m'; YELLOW='\033[1;33m'
CYAN='\033[0;36m'; NC='\033[0m'

info()  { echo -e "${CYAN}[INFO]${NC}  $*"; }
ok()    { echo -e "${GREEN}[ OK ]${NC}  $*"; }
warn()  { echo -e "${YELLOW}[WARN]${NC}  $*"; }
err()   { echo -e "${RED}[ERR ]${NC}  $*"; }

# ── Root check ────────────────────────────────────────────────────────────
if [[ $EUID -ne 0 ]]; then
    err "This script must be run as root:  sudo ./install.sh"
    exit 1
fi

# ── Detect the real (non-root) user ──────────────────────────────────────
REAL_USER="${SUDO_USER:-$(logname 2>/dev/null || true)}"
if [[ -z "$REAL_USER" || "$REAL_USER" == "root" ]]; then
    err "Cannot determine the real user. Run with:  sudo ./install.sh"
    exit 1
fi
REAL_HOME=$(eval echo "~$REAL_USER")

# ── HID identifiers ─────────────────────────────────────────────────────
VENDOR_ID="2e3c"
PRODUCT_ID="0a12"

# ── Paths ────────────────────────────────────────────────────────────────
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DAEMON_SRC="$SCRIPT_DIR/tuxmax_daemon.py"
GUI_SRC="$SCRIPT_DIR/tuxmax_gui.py"
DAEMON_DST="/usr/local/bin/tuxmax-daemon"
GUI_DST="/usr/local/bin/tuxmax-gui"
SERVICE_FILE="/etc/systemd/system/tuxmax.service"
POLKIT_RULE="/etc/polkit-1/rules.d/10-tuxmax.rules"
UDEV_RULE="/etc/udev/rules.d/99-tuxmax.rules"
DESKTOP_FILE="/usr/share/applications/tuxmax.desktop"

# ══════════════════════════════════════════════════════════════════════════
# Uninstall
# ══════════════════════════════════════════════════════════════════════════
if [[ "${1:-}" == "--remove" ]]; then
    info "Uninstalling TuxMax…"
    systemctl disable --now tuxmax.service 2>/dev/null || true
    rm -f "$DAEMON_DST" "$GUI_DST"
    rm -f "$SERVICE_FILE" "$POLKIT_RULE" "$UDEV_RULE" "$DESKTOP_FILE"
    systemctl daemon-reload
    udevadm control --reload-rules && udevadm trigger
    ok "TuxMax has been removed."
    exit 0
fi

# ══════════════════════════════════════════════════════════════════════════
# Install
# ══════════════════════════════════════════════════════════════════════════
info "Installing TuxMax for user: $REAL_USER"

# ── 0. Remove legacy service (from early development) ────────────────────
if systemctl is-enabled enermax.service &>/dev/null; then
    info "Removing legacy enermax.service…"
    systemctl disable --now enermax.service 2>/dev/null || true
    rm -f /etc/systemd/system/enermax.service
fi

# ── 1. Check / install dependencies ─────────────────────────────────────
info "Checking dependencies…"

MISSING_PKGS=()

# Detect package manager
if command -v pacman &>/dev/null; then
    PKG_MGR="pacman"
    PKG_INSTALL=(pacman -S --noconfirm --needed)
    # Map of generic names → Arch package names
    declare -A PKG_MAP=(
        [python3]="python"
        [pip]="python-pip"
        [sensors]="lm_sensors"
        [pyinstaller]=""          # installed via pip
        [hidapi]="hidapi"
        [customtkinter]=""        # installed via pip
    )
elif command -v apt-get &>/dev/null; then
    PKG_MGR="apt"
    PKG_INSTALL=(apt-get install -y)
    declare -A PKG_MAP=(
        [python3]="python3"
        [pip]="python3-pip"
        [sensors]="lm-sensors"
        [pyinstaller]=""
        [hidapi]="libhidapi-dev"
        [customtkinter]=""
    )
elif command -v dnf &>/dev/null; then
    PKG_MGR="dnf"
    PKG_INSTALL=(dnf install -y)
    declare -A PKG_MAP=(
        [python3]="python3"
        [pip]="python3-pip"
        [sensors]="lm_sensors"
        [pyinstaller]=""
        [hidapi]="hidapi-devel"
        [customtkinter]=""
    )
else
    warn "Unknown package manager — skipping automatic dependency install."
    PKG_MGR="none"
fi

# Check system packages
command -v python3  &>/dev/null || MISSING_PKGS+=("${PKG_MAP[python3]}")
command -v pip      &>/dev/null || python3 -m pip --version &>/dev/null || MISSING_PKGS+=("${PKG_MAP[pip]}")
command -v sensors  &>/dev/null || MISSING_PKGS+=("${PKG_MAP[sensors]}")

if [[ ${#MISSING_PKGS[@]} -gt 0 && "$PKG_MGR" != "none" ]]; then
    info "Installing system packages: ${MISSING_PKGS[*]}"
    "${PKG_INSTALL[@]}" "${MISSING_PKGS[@]}"
fi

# Check Python packages (install as the real user)
PIP_PKGS=()
python3 -c "import hid"             2>/dev/null || PIP_PKGS+=("hidapi")
python3 -c "import customtkinter"   2>/dev/null || PIP_PKGS+=("customtkinter")
python3 -c "import PyInstaller"     2>/dev/null || PIP_PKGS+=("pyinstaller")

if [[ ${#PIP_PKGS[@]} -gt 0 ]]; then
    info "Installing Python packages: ${PIP_PKGS[*]}"
    sudo -u "$REAL_USER" python3 -m pip install --user --break-system-packages "${PIP_PKGS[@]}" 2>/dev/null \
        || sudo -u "$REAL_USER" python3 -m pip install --user "${PIP_PKGS[@]}"
fi
ok "All dependencies satisfied."

# ── 2. Build the GUI binary ──────────────────────────────────────────────
info "Building GUI binary with PyInstaller…"
cd "$SCRIPT_DIR"

# Run PyInstaller as the real user (it needs their pip packages)
sudo -u "$REAL_USER" python3 -m PyInstaller \
    --onefile --windowed --name tuxmax-gui \
    --distpath "$SCRIPT_DIR/dist" \
    --workpath "$SCRIPT_DIR/build" \
    --specpath "$SCRIPT_DIR" \
    "$GUI_SRC" --noconfirm

if [[ ! -f "$SCRIPT_DIR/dist/tuxmax-gui" ]]; then
    err "PyInstaller build failed — dist/tuxmax-gui not found."
    exit 1
fi
ok "GUI built: dist/tuxmax-gui"

# ── 3. Install binaries ─────────────────────────────────────────────────
info "Installing daemon and GUI to /usr/local/bin…"
install -m 755 "$DAEMON_SRC" "$DAEMON_DST"
install -m 755 "$SCRIPT_DIR/dist/tuxmax-gui" "$GUI_DST"
ok "Binaries installed."

# ── 4. systemd service ──────────────────────────────────────────────────
info "Creating systemd service…"
cat > "$SERVICE_FILE" <<EOF
[Unit]
Description=TuxMax Cooler Display Daemon
After=multi-user.target lm_sensors.service

[Service]
Type=simple
ExecStart=/usr/bin/python3 $DAEMON_DST
Restart=on-failure
RestartSec=5
User=root
Environment=TUXMAX_USER=$REAL_USER

[Install]
WantedBy=multi-user.target
EOF

systemctl daemon-reload
systemctl enable --now tuxmax.service
ok "Service tuxmax.service enabled and started."

# ── 5. Polkit rule (passwordless start/stop for the GUI) ─────────────────
info "Creating Polkit rule for passwordless daemon control…"
mkdir -p /etc/polkit-1/rules.d
cat > "$POLKIT_RULE" <<EOF
polkit.addRule(function(action, subject) {
    if (action.id == "org.freedesktop.systemd1.manage-units" &&
        action.lookup("unit") == "tuxmax.service" &&
        subject.user == "$REAL_USER") {
        return polkit.Result.YES;
    }
});
EOF
ok "Polkit rule installed."

# ── 6. udev rule (allow user access to HID device) ──────────────────────
info "Creating udev rule for HID access…"
cat > "$UDEV_RULE" <<EOF
# TuxMax — allow access to the cooler LCD HID device
SUBSYSTEM=="hidraw", ATTRS{idVendor}=="$VENDOR_ID", ATTRS{idProduct}=="$PRODUCT_ID", MODE="0666"
SUBSYSTEM=="usb", ATTR{idVendor}=="$VENDOR_ID", ATTR{idProduct}=="$PRODUCT_ID", MODE="0666"
EOF
udevadm control --reload-rules && udevadm trigger
ok "udev rule installed."

# ── 7. Desktop launcher ─────────────────────────────────────────────────
info "Creating desktop launcher…"
cat > "$DESKTOP_FILE" <<EOF
[Desktop Entry]
Name=TuxMax Control
Comment=Configure your AIO cooler LCD display
Exec=$GUI_DST
Icon=preferences-system-hardware
Terminal=false
Type=Application
Categories=Settings;HardwareSettings;
EOF
ok "Desktop launcher created."

# ── 8. Create default config if it doesn't exist ────────────────────────
CONFIG_DIR="$REAL_HOME/.config/tuxmax"
CONFIG_FILE="$CONFIG_DIR/config.json"
if [[ ! -f "$CONFIG_FILE" ]]; then
    info "Creating default config at $CONFIG_FILE…"
    sudo -u "$REAL_USER" mkdir -p "$CONFIG_DIR"
    sudo -u "$REAL_USER" tee "$CONFIG_FILE" > /dev/null <<'EOCFG'
{
    "unit": "C",
    "interval": 5,
    "show_cpu": true,
    "show_gpu": true,
    "show_rpm": true,
    "fan_index": 0
}
EOCFG
    ok "Default config created."
fi

# ── Done ─────────────────────────────────────────────────────────────────
echo ""
echo -e "${GREEN}╔══════════════════════════════════════════════════════════════╗${NC}"
echo -e "${GREEN}║          TuxMax installed successfully!                     ║${NC}"
echo -e "${GREEN}╠══════════════════════════════════════════════════════════════╣${NC}"
echo -e "${GREEN}║${NC}  Daemon  : running (systemctl status tuxmax.service)       ${GREEN}║${NC}"
echo -e "${GREEN}║${NC}  GUI     : launch from app menu or run: tuxmax-gui         ${GREEN}║${NC}"
echo -e "${GREEN}║${NC}  Config  : $CONFIG_FILE   ${GREEN}║${NC}"
echo -e "${GREEN}╠══════════════════════════════════════════════════════════════╣${NC}"
echo -e "${GREEN}║${NC}  To uninstall:  sudo ./install.sh --remove                 ${GREEN}║${NC}"
echo -e "${GREEN}╚══════════════════════════════════════════════════════════════╝${NC}"