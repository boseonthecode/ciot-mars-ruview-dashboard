#!/usr/bin/env python3
import socket
import struct
import time
from collections import deque

try:
    import matplotlib.pyplot as plt
    import matplotlib.animation as animation
except ImportError:
    import subprocess
    subprocess.check_call(["pip", "install", "matplotlib"])
    import matplotlib.pyplot as plt
    import matplotlib.animation as animation

UDP_PORT = 5005
WINDOW = 180
UPDATE_MS = 500

MAGIC_CSI = 0xC5110001
MAGIC_VITALS = 0xC5110002
MAGIC_FEATURE = 0xC5110003
MAGIC_FUSED = 0xC5110004

times = deque(maxlen=WINDOW)
breath = deque(maxlen=WINDOW)
heart = deque(maxlen=WINDOW)
rssi_vals = deque(maxlen=WINDOW)
presence_vals = deque(maxlen=WINDOW)
motion_vals = deque(maxlen=WINDOW)
distance_vals = deque(maxlen=WINDOW)

sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
sock.bind(('0.0.0.0', UDP_PORT))
sock.settimeout(0.05)

fig, (ax1, ax2, ax3) = plt.subplots(3, 1, figsize=(12, 8))
fig.canvas.manager.set_window_title("RuView Vital Signs + Distance")

line_br, = ax1.plot([], [], 'g-', label='Breathing (BPM)', linewidth=1.5)
line_hr, = ax1.plot([], [], 'r-', label='Heart Rate (BPM)', linewidth=1.5)
ax1.set_ylabel('BPM')
ax1.legend(loc='upper left')
ax1.grid(True, alpha=0.3)

line_rssi, = ax2.plot([], [], 'b-', label='RSSI (dBm)', linewidth=1.5)
line_dist, = ax2.plot([], [], 'c-', label='Distance (cm)', linewidth=1.5)
ax2.set_ylabel('RSSI / Distance')
ax2.legend(loc='upper left')
ax2.grid(True, alpha=0.3)

line_pres, = ax3.plot([], [], 'm-', label='Presence', linewidth=1.5)
line_mot, = ax3.plot([], [], 'y-', label='Motion', linewidth=1.5)
ax3.set_ylabel('Score')
ax3.set_xlabel('Time (s)')
ax3.legend(loc='upper left')
ax3.grid(True, alpha=0.3)

start_time = time.time()
esp_ip = "?"
csi_count = 0
vitals_count = 0

def parse_fused(data):
    if len(data) < 48:
        return None
    magic = struct.unpack_from('<I', data, 0)[0]
    if magic != MAGIC_FUSED:
        return None
    node_id = data[4]
    flags = data[5]
    br = struct.unpack_from('<H', data, 6)[0] / 100.0
    hr = struct.unpack_from('<I', data, 8)[0] / 10000.0
    rssi = struct.unpack_from('<b', data, 12)[0]
    n_persons = data[13]
    motion = struct.unpack_from('<f', data, 16)[0]
    presence = struct.unpack_from('<f', data, 20)[0]
    ts = struct.unpack_from('<I', data, 24)[0]
    mmwave_hr = struct.unpack_from('<f', data, 28)[0]
    mmwave_br = struct.unpack_from('<f', data, 32)[0]
    distance = struct.unpack_from('<f', data, 36)[0]
    targets = data[40]
    confidence = data[41]
    return {
        'node_id': node_id, 'flags': flags,
        'br': br, 'hr': hr, 'rssi': rssi,
        'n_persons': n_persons,
        'motion': motion, 'presence': presence,
        'ts': ts,
        'mmwave_hr': mmwave_hr, 'mmwave_br': mmwave_br,
        'distance': distance, 'targets': targets,
        'confidence': confidence,
    }

def parse_vitals(data):
    if len(data) < 32:
        return None
    magic = struct.unpack_from('<I', data, 0)[0]
    if magic != MAGIC_VITALS:
        return None
    node_id = data[4]
    flags = data[5]
    br = struct.unpack_from('<H', data, 6)[0] / 100.0
    hr = struct.unpack_from('<I', data, 8)[0] / 10000.0
    rssi = struct.unpack_from('<b', data, 12)[0]
    n_persons = data[13]
    motion = struct.unpack_from('<f', data, 16)[0]
    presence = struct.unpack_from('<f', data, 20)[0]
    ts = struct.unpack_from('<I', data, 24)[0]
    return {
        'br': br, 'hr': hr, 'rssi': rssi,
        'n_persons': n_persons,
        'motion': motion, 'presence': presence,
        'ts': ts, 'distance': -1,
    }

def update(frame):
    global csi_count, vitals_count, esp_ip
    for _ in range(200):
        try:
            data, addr = sock.recvfrom(2048)
            esp_ip = addr[0]
        except socket.timeout:
            break
        if len(data) < 4:
            continue
        magic = struct.unpack_from('<I', data, 0)[0]
        if magic == MAGIC_CSI:
            csi_count += 1
            continue
        elif magic == MAGIC_FUSED:
            v = parse_fused(data)
        elif magic == MAGIC_VITALS:
            v = parse_vitals(data)
        elif magic == MAGIC_FEATURE:
            continue
        else:
            continue
        vitals_count += 1
        if v:
            t = time.time() - start_time
            times.append(t)
            breath.append(v['br'] if v['br'] > 0 else 0)
            heart.append(v['hr'] if v['hr'] > 0 else 0)
            rssi_vals.append(v['rssi'])
            presence_vals.append(v['presence'])
            motion_vals.append(v['motion'])
            distance_vals.append(v.get('distance', -1))

    if len(times) < 2:
        return line_br, line_hr, line_rssi, line_dist, line_pres, line_mot

    line_br.set_data(times, breath)
    line_hr.set_data(times, heart)

    rssi_plot = [r if r != -128 else None for r in rssi_vals]
    line_rssi.set_data(times, rssi_vals)

    valid_dist = [(t, d) for t, d in zip(times, distance_vals) if d > 0]
    if valid_dist:
        dt, dd = zip(*valid_dist)
        line_dist.set_data(dt, dd)
    else:
        line_dist.set_data([], [])

    line_pres.set_data(times, presence_vals)
    line_mot.set_data(times, motion_vals)

    for ax in [ax1, ax2, ax3]:
        ax.set_xlim(max(0, times[-1] - 60), times[-1] + 2)

    br_min = max(0, min(breath) - 3) if breath else 0
    br_max = max(breath) + 5 if breath else 40
    ax1.set_ylim(max(0, br_min - 5), br_max + 5)

    r2 = max(rssi_vals) + 5 if rssi_vals else -20
    r1 = min(rssi_vals) - 5 if rssi_vals else -80
    has_dist = any(d > 0 for d in distance_vals)
    if has_dist:
        valid_d = [d for d in distance_vals if d > 0]
        d1 = max(0, min(valid_d) - 20)
        d2 = max(valid_d) + 20
        ax2.set_ylim(min(r1, -d2/10), max(r2, d2))
    else:
        ax2.set_ylim(r1, r2)

    ax1.set_title(f'Vital Signs — CSI: {csi_count} | Vitals: {vitals_count}')
    fig.suptitle(f'RuView — ESP32: {esp_ip} | RSSI: {rssi_vals[-1] if rssi_vals else 0:.0f} dBm',
                 fontsize=10)

    return line_br, line_hr, line_rssi, line_dist, line_pres, line_mot

ani = animation.FuncAnimation(fig, update, interval=UPDATE_MS, blit=True, cache_frame_data=False)
print(f"Listening on UDP port {UDP_PORT}...")
print("Receiving data from ESP32 — graph will update in real-time")
print("(First 60s is ambient calibration, wait for data to appear)")
plt.tight_layout()
plt.show()
