#!/usr/bin/env bash
set -euo pipefail

# ──────────────────────────────────────────────
# RuView ESP32-S3 installer — self-contained
# Downloads pre-built firmware, flashes, provisions
# ──────────────────────────────────────────────

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
RELEASE_BINS="$SCRIPT_DIR/release_bins"
PROVISION_PY="$SCRIPT_DIR/provision.py"
DASHBOARD_PY="$SCRIPT_DIR/dashboard.py"
ENV_FILE="$SCRIPT_DIR/.env"

RELEASE_TAG="v0.4.3.1-esp32"
RELEASE_URL="https://github.com/ruvnet/RuView/releases/download/$RELEASE_TAG"

RED='\033[0;31m'; GREEN='\033[0;32m'; YELLOW='\033[1;33m'; CYAN='\033[0;36m'; NC='\033[0m'
info()  { echo -e "${GREEN}[INFO]${NC}  $1"; }
warn()  { echo -e "${YELLOW}[WARN]${NC}  $1"; }
err()   { echo -e "${RED}[ERROR]${NC} $1"; }
prompt(){ echo -e "${CYAN}[?]${NC} $1"; }

cleanup() { stty echo 2>/dev/null || true; }
trap cleanup EXIT

# ─────────── 1. Prerequisites ───────────
info "Checking prerequisites..."
command -v python3 >/dev/null 2>&1 || { err "python3 not found."; exit 1; }
command -v pip3 >/dev/null 2>&1 && PIP=pip3 || command -v pip >/dev/null 2>&1 && PIP=pip || { err "pip not found."; exit 1; }
command -v curl >/dev/null 2>&1 || { err "curl not found."; exit 1; }

if python3 -m esptool version >/dev/null 2>&1; then
    info "esptool found"
else
    info "Installing esptool..."
    $PIP install esptool 2>&1 | tail -1
fi

$PIP install flask 2>&1 | tail -1

# ─────────── 2. Firmware binaries ───────────
if [ ! -f "$RELEASE_BINS/esp32-csi-node.bin" ]; then
    info "Downloading pre-built firmware $RELEASE_TAG..."
    mkdir -p "$RELEASE_BINS"
    for f in bootloader.bin partition-table.bin ota_data_initial.bin \
             esp32-csi-node.bin partition-table-4mb.bin esp32-csi-node-4mb.bin; do
        echo "  downloading $f ..."
        curl -sL "$RELEASE_URL/$f" -o "$RELEASE_BINS/$f"
    done
    info "Firmware downloaded to $RELEASE_BINS"
else
    info "Firmware binaries found at $RELEASE_BINS"
fi

# ─────────── 3. Detect ESP32 port ───────────
detect_port() {
    for p in /dev/ttyACM* /dev/ttyUSB*; do
        [ -e "$p" ] || continue
        if python3 -m esptool --port "$p" chip_id 2>/dev/null | grep -qi "chip type\|esp32"; then
            echo "$p"
            return 0
        fi
    done
    return 1
}

ESP_PORT=""
if [ -f "$ENV_FILE" ]; then
    source "$ENV_FILE"
fi

if [ -n "${ESP_PORT:-}" ] && [ -e "$ESP_PORT" ]; then
    info "Using ESP32 port from .env: $ESP_PORT"
elif DETECTED=$(detect_port); then
    ESP_PORT="$DETECTED"
    info "Detected ESP32 at $ESP_PORT"
else
    warn "No ESP32 found on /dev/ttyACM* or /dev/ttyUSB*"
    while :; do
        prompt "Enter ESP32 serial port (e.g. /dev/ttyACM0) or press Enter to retry:"
        read -r user_port
        if [ -z "$user_port" ]; then
            if DETECTED=$(detect_port); then
                ESP_PORT="$DETECTED"; info "Found: $ESP_PORT"; break
            fi
        elif [ -e "$user_port" ]; then
            ESP_PORT="$user_port"; break
        else
            err "Port $user_port not found"
        fi
    done
fi
info "ESP32 port: $ESP_PORT"

# ─────────── 4. Detect laptop IP ───────────
detect_ip() {
    local iface
    iface=$(ip route get 8.8.8.8 2>/dev/null | awk '{for(i=1;i<=NF;i++) if($i=="dev") print $(i+1)}' | head -1)
    if [ -n "$iface" ]; then
        ip -4 addr show "$iface" 2>/dev/null | awk '/inet /{print $2}' | cut -d/ -f1 | head -1
    fi
}

if [ -z "${LAPTOP_IP:-}" ]; then
    LAPTOP_IP=$(detect_ip)
fi

if [ -z "$LAPTOP_IP" ]; then
    warn "Could not auto-detect laptop IP"
    prompt "Enter laptop IP address on the WiFi network (e.g. 10.138.99.202):"
    read -r LAPTOP_IP
fi
info "Laptop target IP: $LAPTOP_IP"

# ─────────── 5. WiFi credentials ───────────
load_env() {
    if [ -f "$ENV_FILE" ]; then
        source "$ENV_FILE"
    fi
}
load_env

while [ -z "${WIFI_SSID:-}" ] || [ -z "${WIFI_PASSWORD:-}" ]; do
    echo ""
    if [ -z "${WIFI_SSID:-}" ]; then
        prompt "WiFi SSID:"
        read -r WIFI_SSID
    fi
    if [ -z "${WIFI_PASSWORD:-}" ]; then
        prompt "WiFi Password:"
        read -rs WIFI_PASSWORD
        echo ""
    fi
done

# ─────────── 6. Flash size ───────────
echo ""
if [ "${FLASH_SIZE:-}" != "4MB" ]; then
    FLASH_SIZE="8MB"
fi
prompt "Flash size [$FLASH_SIZE] (8MB or 4MB):"
read -r fs
if [ -n "$fs" ]; then
    FLASH_SIZE="$fs"
fi
info "Using $FLASH_SIZE binaries"

case "$FLASH_SIZE" in
    8MB)
        BIN_BOOTLOADER="$RELEASE_BINS/bootloader.bin"
        BIN_PTABLE="$RELEASE_BINS/partition-table.bin"
        BIN_OTADATA="$RELEASE_BINS/ota_data_initial.bin"
        BIN_APP="$RELEASE_BINS/esp32-csi-node.bin"
        FLASH_SIZE_ARG="--flash-size 8MB"
        ;;
    4MB)
        BIN_BOOTLOADER="$RELEASE_BINS/bootloader.bin"
        BIN_PTABLE="$RELEASE_BINS/partition-table-4mb.bin"
        BIN_OTADATA="$RELEASE_BINS/ota_data_initial.bin"
        BIN_APP="$RELEASE_BINS/esp32-csi-node-4mb.bin"
        FLASH_SIZE_ARG="--flash-size 4MB"
        ;;
    *)
        err "Invalid flash size: $FLASH_SIZE (use 8MB or 4MB)"; exit 1
        ;;
esac

for f in "$BIN_BOOTLOADER" "$BIN_PTABLE" "$BIN_OTADATA" "$BIN_APP"; do
    if [ ! -f "$f" ]; then
        err "Missing firmware binary: $f"
        exit 1
    fi
done

# ─────────── 7. Flash firmware ───────────
echo ""
info "Flashing firmware to $ESP_PORT ..."
python3 -m esptool --chip esp32s3 --port "$ESP_PORT" --baud 460800 \
    write_flash --flash-mode dio $FLASH_SIZE_ARG --flash-freq 80m \
    0x0      "$BIN_BOOTLOADER" \
    0x8000   "$BIN_PTABLE" \
    0xf000   "$BIN_OTADATA" \
    0x20000  "$BIN_APP" \
    || {
        warn "Flash failed at 460800 baud. Retrying at 115200..."
        python3 -m esptool --chip esp32s3 --port "$ESP_PORT" --baud 115200 \
            write_flash --flash-mode dio $FLASH_SIZE_ARG --flash-freq 80m \
            0x0      "$BIN_BOOTLOADER" \
            0x8000   "$BIN_PTABLE" \
            0xf000   "$BIN_OTADATA" \
            0x20000  "$BIN_APP"
    }
info "Firmware flashed successfully!"

# ─────────── 8. Provision NVS ───────────
echo ""
info "Provisioning WiFi credentials and edge config..."
python3 "$PROVISION_PY" \
    --port "$ESP_PORT" \
    --ssid "$WIFI_SSID" \
    --password "$WIFI_PASSWORD" \
    --target-ip "$LAPTOP_IP" \
    --target-port "${TARGET_PORT:-5005}" \
    --edge-tier 2 \
    --vital-int 1000
info "Provisioning complete!"

# ─────────── 9. Save .env ───────────
cat > "$ENV_FILE" <<EOF
# WiFi credentials
WIFI_SSID="$WIFI_SSID"
WIFI_PASSWORD="$WIFI_PASSWORD"

# ESP32 serial port (auto-detected if empty)
ESP_PORT="$ESP_PORT"
FLASH_SIZE="$FLASH_SIZE"

# Network
LAPTOP_IP="$LAPTOP_IP"
TARGET_PORT=${TARGET_PORT:-5005}

# Dashboard
DASHBOARD_PORT=${DASHBOARD_PORT:-5050}
EOF
info ".env file saved"

# ─────────── 10. Reboot ESP32 ───────────
echo ""
info "Resetting ESP32..."
python3 -m esptool --port "$ESP_PORT" run 2>/dev/null || true
sleep 3

# ─────────── 11. Done ───────────
echo ""
echo "══════════════════════════════════════════════════"
echo -e "  ${GREEN}Installation complete!${NC}"
echo ""
echo -e "  Start dashboard:  ${CYAN}python3 dashboard.py${NC}"
echo -e "  Open browser:     ${CYAN}http://localhost:${DASHBOARD_PORT:-5050}${NC}"
echo ""
echo -e "  ESP32 → ${YELLOW}$WIFI_SSID${NC} → vitals → ${YELLOW}$LAPTOP_IP:$TARGET_PORT${NC}"
echo ""
echo -e "  Re-run this script anytime to re-flash or re-provision."
echo "══════════════════════════════════════════════════"
