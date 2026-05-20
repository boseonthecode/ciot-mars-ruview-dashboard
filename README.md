# RuView Dashboard

Real-time heart rate, breathing rate, and presence visualization using an **ESP32-S3** with WiFi Channel State Information (CSI) and an optional **MR60BHA2 60 GHz mmWave radar**.

Reads fused vitals packets streamed over UDP from the ESP32, detects person presence, and renders three live Chart.js graphs in a browser.

## How It Works

```
┌─────────────┐  Wi-Fi (2.4 GHz)   ┌──────────────┐
│             │◄──────────────────►│   ESP32-S3   │
│Hotspot/Wi-Fi│   CSI + vitals     │  MR60BHA2    │
└─────────────┘                    │  (mmWave)    │
                                   └──────┬───────┘
                                          │ UDP :5005
                                   ┌──────▼───────┐
                                   │   Laptop      │
                                   │  dashboard.py │
                                   │  :5050        │
                                   └──────────────┘
```

The ESP32 captures WiFi CSI packets from the phone hotspot and estimates heart rate (HR) and breathing rate (BR) using phase analysis. If an MR60BHA2 mmWave radar is attached, the firmware sends 48-byte fused packets containing both CSI-derived and radar-derived vitals plus distance and target count.

The laptop receives these UDP packets, detects person presence (via motion energy + stale timeout), and serves a browser dashboard on port 5050.

## Files

| File | Purpose |
|------|---------|
| `install.sh` | Detects ESP32 port, downloads pre-built firmware, flashes, provisions WiFi, saves config |
| `dashboard.py` | Flask web dashboard with live Chart.js graphs (recommended) |
| `live_vitals.py` | Alternate matplotlib-based viewer (requires Tkinter) |
| `provision.py` | NVS provisioning utility (called by install.sh; can also be used standalone) |
| `.env.example` | Config template — copy to `.env` and fill in your WiFi credentials |

## Quick Start

### Prerequisites

- Python 3.11+
- ESP32-S3 board (8 MB flash recommended) with pre-built firmware
- Phone hotspot or 2.4 GHz WiFi access point
- Linux machine with the ESP32 connected via USB

### 1. Clone and set up

```bash
git clone https://github.com/boseonthecode/ciot-mars-ruview-dashboard.git
cd ruview-dashboard
cp .env.example .env          # Edit with your WiFi credentials
```

### 2. Run the installer

```bash
./install.sh
```

The script will:
1. Install `esptool` and `flask` if missing
2. **Download pre-built firmware** from the [RuView v0.4.3.1 release](https://github.com/ruvnet/RuView/releases/tag/v0.4.3.1-esp32) (no ESP-IDF build needed)
3. Detect your ESP32 serial port (`/dev/ttyACM0` or similar)
4. Detect your laptop IP on the hotspot network
5. Prompt for WiFi SSID and password (or read from `.env`)
6. Flash the 8 MB firmware to the ESP32 (4 binaries at correct offsets)
7. Provision NVS with WiFi credentials, target IP, and edge processing tier
8. Save all values to `.env` for future use

### 3. Start the dashboard

```bash
python3 dashboard.py
```

Open **http://localhost:5050** in your browser.

## Dashboard Features

### Graphs

| Graph | Lines | Description |
|-------|-------|-------------|
| **Vitals** | Heart Rate (red), Breathing Rate (green) | BPM over time |
| **Signal** | RSSI (blue), Distance (cyan) | Signal strength and mmWave distance |
| **Motion** | Motion Energy (yellow) | Raw CSI motion indicator |

### Controls

| Button | Function |
|--------|----------|
| **Calibrate Empty Room** | 10s countdown + 20s baseline measurement — sets motion threshold to `max(mean × 1.5, mean + std, 1.0)` capped at 3.0 |
| **Reset** | Restores default motion threshold of 3.0 |

### Person Detection

- **Green dot + YES** = person detected (motion energy above threshold, or mmWave target, or presence flag)
- **Gray dot + NO** = no person for 8+ seconds (stale timeout zeros out HR/BR)

## Calibration Tips

1. Click **Calibrate Empty Room**
2. **Leave the room** during the 10-second countdown
3. Wait for the 20-second measurement to finish
4. The threshold adapts to your room's noise floor
5. If you accidentally stay in the room during calibration, the threshold caps at 3.0 (use **Reset** to restore default)

## Troubleshooting

| Problem | Likely Cause | Fix |
|---------|-------------|-----|
| HR/BR stuck at 0 | Presence threshold too high | Click **Reset**, then **Calibrate** while out of the room |
| HR/BR stays non-zero after leaving | Stale timeout not triggered | Wait 8+ seconds; check `STALE_TIMEOUT` in dashboard.py |
| "UDP error: timed out" in logs | Normal — socket timeout between packets | No action needed (suppressed in output) |
| No packets at all | ESP32 not connected to WiFi | Check ESP32 is on same network as laptop; re-provision with `install.sh` |
| mmWave distance always 0 cm | MR60BHA2 needs calibration or person out of range | Stand 0.35–3 m from the sensor; wait 30+ seconds |
| Calibration button freezes | Socket variable collision (fixed in this version) | Re-download latest dashboard.py |
| Flash fails at 460800 baud | USB/serial instability | Script auto-retries at 115200 |

## Technical Details

### Packet Format

The ESP32 sends 48-byte fused vitals packets (magic `0xC5110004`) when an MR60BHA2 is detected, or 32-byte standard vitals (magic `0xC5110002`) otherwise.

Fused packet layout:

| Offset | Size | Field |
|--------|------|-------|
| 0 | 4 | Magic number |
| 4 | 1 | Node ID |
| 5 | 1 | Flags (bit0=presence, bit2=motion, bit3=mmwave_presence) |
| 6 | 2 | Breathing rate (÷100) |
| 8 | 4 | Heart rate (÷10000) |
| 12 | 1 | RSSI (signed) |
| 16 | 4 | Motion energy (float) |
| 20 | 4 | Presence score (float) |
| 28 | 4 | mmWave HR (float) |
| 32 | 4 | mmWave BR (float) |
| 36 | 4 | mmWave distance (float) |
| 40 | 1 | mmWave targets |
| 41 | 1 | mmWave confidence |

