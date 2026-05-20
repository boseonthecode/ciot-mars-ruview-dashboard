#!/usr/bin/env python3
import socket, struct, threading, time, json, traceback
from collections import deque
from flask import Flask, jsonify, render_template_string, request

UDP_PORT = 5005
MAX_POINTS = 180

MAGIC_FUSED = 0xC5110004
MAGIC_VITALS = 0xC5110002
MAGIC_CSI = 0xC5110001

data = {
    'times': deque(maxlen=MAX_POINTS),
    'br': deque(maxlen=MAX_POINTS),
    'hr': deque(maxlen=MAX_POINTS),
    'rssi': deque(maxlen=MAX_POINTS),
    'presence': deque(maxlen=MAX_POINTS),
    'motion': deque(maxlen=MAX_POINTS),
    'distance': deque(maxlen=MAX_POINTS),
    'has_target': deque(maxlen=MAX_POINTS),
}
stats = {'csi': 0, 'vitals': 0, 'fused': 0, 'features': 0, 'esp_ip': '?', 'packets': 0}
lock = threading.Lock()
start_time = time.time()

LAST_PERSON_SEEN = time.time()
STALE_TIMEOUT = 8.0

cal = {
    'state': 'idle',
    'countdown_until': 0,
    'measure_until': 0,
    'samples': [],
    'motion_threshold': 3.0,
    'baseline_mean': 0.0,
    'baseline_std': 0.0,
    'baseline_max': 0.0,
}

HTML = '''<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>RuView Live Dashboard</title>
<script src="https://cdn.jsdelivr.net/npm/chart.js@4"></script>
<style>
* { margin: 0; padding: 0; box-sizing: border-box; }
body { font-family: system-ui, sans-serif; background: #0f0f1a; color: #e0e0e0; padding: 20px; }
h1 { font-size: 1.3rem; margin-bottom: 10px; color: #8af; }
#stats { font-size: 0.85rem; margin-bottom: 10px; color: #888; display: flex; gap: 20px; flex-wrap: wrap; align-items: center; }
.stat { display: inline-flex; align-items: center; gap: 5px; }
.dot { width: 8px; height: 8px; border-radius: 50%; display: inline-block; }
.dot.green { background: #4ade80; }
.dot.red { background: #f87171; }
.dot.gray { background: #555; }
.dot.yellow { background: #fbbf24; }
.dot.blue { background: #60a5fa; }
.card { background: #1a1a2e; border-radius: 10px; padding: 15px; margin-bottom: 15px; }
canvas { width: 100% !important; height: 200px !important; }
button { background: #2a2a4e; color: #e0e0e0; border: 1px solid #555; border-radius: 6px; padding: 4px 12px; cursor: pointer; font-size: 0.8rem; }
button:hover { background: #3a3a6e; }
button:disabled { opacity: 0.5; cursor: default; }
#cal-status { font-size: 0.85rem; margin-bottom: 10px; color: #fbbf24; }
</style>
</head>
<body>
<h1>RuView — Real-Time Vital Signs</h1>
<div id="stats">Connecting...</div>
<div id="cal-status"></div>
<div>
  <button id="cal-btn" onclick="calibrate()">Calibrate Empty Room</button>
  <button id="reset-btn" onclick="resetCal()" style="margin-left:8px">Reset</button>
</div>
<div class="card"><canvas id="vitalsChart"></canvas></div>
<div class="card"><canvas id="rssiChart"></canvas></div>
<div class="card"><canvas id="miscChart"></canvas></div>
<script>
const ctx1 = document.getElementById('vitalsChart').getContext('2d');
const ctx2 = document.getElementById('rssiChart').getContext('2d');
const ctx3 = document.getElementById('miscChart').getContext('2d');

const chart1 = new Chart(ctx1, {
    type: 'line',
    data: { labels: [], datasets: [
        { label: 'Breathing (BPM)', data: [], borderColor: '#4ade80', borderWidth: 2, fill: false, tension: 0.3, pointRadius: 0 },
        { label: 'Heart Rate (BPM)', data: [], borderColor: '#f87171', borderWidth: 2, fill: false, tension: 0.3, pointRadius: 0 }
    ]},
    options: { responsive: true, maintainAspectRatio: false, animation: false,
        scales: { x: { display: true, ticks: { color: '#888', maxTicksLimit: 10 } },
                 y: { title: { display: true, text: 'BPM', color: '#888' }, ticks: { color: '#888' }, min: 0 } },
        plugins: { legend: { labels: { color: '#ccc' } } } }
});

const chart2 = new Chart(ctx2, {
    type: 'line',
    data: { labels: [], datasets: [
        { label: 'RSSI (dBm)', data: [], borderColor: '#60a5fa', borderWidth: 2, fill: false, tension: 0.3, pointRadius: 0 },
        { label: 'Distance (cm)', data: [], borderColor: '#22d3ee', borderWidth: 2, fill: false, tension: 0.3, pointRadius: 0, yAxisID: 'y1' }
    ]},
    options: { responsive: true, maintainAspectRatio: false, animation: false,
        scales: { x: { display: true, ticks: { color: '#888', maxTicksLimit: 10 } },
                 y: { title: { display: true, text: 'RSSI (dBm)', color: '#888' }, ticks: { color: '#888' } },
                 y1: { position: 'right', title: { display: true, text: 'cm', color: '#888' }, ticks: { color: '#888' }, grid: { drawOnChartArea: false } } },
        plugins: { legend: { labels: { color: '#ccc' } } } }
});

const chart3 = new Chart(ctx3, {
    type: 'line',
    data: { labels: [], datasets: [
        { label: 'Motion Energy', data: [], borderColor: '#fbbf24', borderWidth: 2, fill: false, tension: 0.3, pointRadius: 0 },
    ]},
    options: { responsive: true, maintainAspectRatio: false, animation: false,
        scales: { x: { display: true, ticks: { color: '#888', maxTicksLimit: 10 } },
                 y: { title: { display: true, text: 'Energy', color: '#888' }, ticks: { color: '#888' } } },
        plugins: { legend: { labels: { color: '#ccc' } } } }
});

function calibrate() {
    var btn = document.getElementById('cal-btn');
    btn.disabled = true;
    btn.textContent = 'Calibrating...';
    fetch('/calibrate', {method: 'POST'}).catch(function() {
        btn.disabled = false;
        btn.textContent = 'Calibrate Empty Room';
    });
}

function resetCal() {
    fetch('/reset', {method: 'POST'}).then(function() {
        document.getElementById('cal-btn').disabled = false;
        document.getElementById('cal-btn').textContent = 'Calibrate Empty Room';
    });
}

function update() {
    fetch('/data').then(r => r.json()).then(d => {
        const statusEl = document.getElementById('stats');
        const personDot = d.person_now ? '<span class="dot green"></span>' : '<span class="dot gray"></span>';
        statusEl.innerHTML =
            `<span class="stat">ESP32: ${d.esp_ip}</span>` +
            `<span class="stat">${personDot} Person: ${d.person_now ? 'YES' : 'NO'}</span>` +
            `<span class="stat">RSSI: ${d.last_rssi} dBm</span>` +
            `<span class="stat">Packets: ${d.packets}</span>` +
            `<span class="stat">CSI: ${d.csi}</span>` +
            `<span class="stat">Vitals: ${d.fused}</span>` +
            (d.last_dist > 0 ? `<span class="stat">Distance: ${d.last_dist} cm</span>` : '') +
            (d.cal.threshold ? `<span class="stat">Motion Thresh: ${d.cal.threshold}</span>` : '');

        const calEl = document.getElementById('cal-status');
        const btn = document.getElementById('cal-btn');
        if (d.cal.state === 'idle') {
            calEl.innerHTML = '';
            btn.disabled = false;
            btn.textContent = 'Calibrate Empty Room';
        } else if (d.cal.state === 'countdown') {
            calEl.innerHTML = `<span class="dot yellow"></span> Calibrating — leave room now (${d.cal.remaining}s)`;
        } else if (d.cal.state === 'measuring') {
            calEl.innerHTML = `<span class="dot blue"></span> Measuring baseline (${d.cal.remaining}s) — samples: ${d.cal.samples}`;
        } else if (d.cal.state === 'done') {
            calEl.innerHTML = `<span class="dot green"></span> Calibration done &mdash; mean=${d.cal.baseline_mean} std=${d.cal.baseline_std} threshold=${d.cal.threshold}`;
            btn.disabled = false;
            btn.textContent = 'Calibrate Empty Room';
        }

        const secs = d.times.map(t => t.toFixed(0));
        chart1.data.labels = secs;
        chart1.data.datasets[0].data = d.br;
        chart1.data.datasets[1].data = d.hr;
        chart1.update('none');

        chart2.data.labels = secs;
        chart2.data.datasets[0].data = d.rssi;
        chart2.data.datasets[1].data = d.distances;
        chart2.update('none');

        chart3.data.labels = secs;
        chart3.data.datasets[0].data = d.motion;
        chart3.update('none');
    });
}
setInterval(update, 800);
update();
</script>
</body>
</html>'''

app = Flask(__name__)

@app.route('/')
def index():
    return render_template_string(HTML)

@app.route('/data')
def get_data():
    global LAST_PERSON_SEEN
    with lock:
        now = time.time()

        person_recently = (now - LAST_PERSON_SEEN) < STALE_TIMEOUT

        t = list(data['times'])[-60:]
        br = list(data['br'])[-60:]
        hr = list(data['hr'])[-60:]

        if not person_recently:
            br = [0.0] * len(br)
            hr = [0.0] * len(hr)

        rssi = list(data['rssi'])[-60:]
        pres = list(data['presence'])[-60:]
        mot = list(data['motion'])[-60:]
        dist = [d if d > 0 else None for d in list(data['distance'])[-60:]]
        last_rssi = rssi[-1] if rssi else 0
        last_dist = dist[-1] if dist and dist[-1] else 0
        person_now = bool(data['has_target'] and data['has_target'][-1])

        cal_state = cal['state']
        cal_info = {'state': cal_state}
        if cal_state == 'countdown':
            cal_info['remaining'] = max(0, int(cal['countdown_until'] - now))
        elif cal_state == 'measuring':
            cal_info['remaining'] = max(0, int(cal['measure_until'] - now))
            cal_info['samples'] = len(cal['samples'])
        elif cal_state == 'done':
            cal_info['threshold'] = round(cal['motion_threshold'], 2)
            cal_info['baseline_mean'] = round(cal['baseline_mean'], 2)
            cal_info['baseline_std'] = round(cal['baseline_std'], 2)
        elif cal_state == 'idle':
            cal_info['threshold'] = round(cal['motion_threshold'], 2)

        return jsonify({
            'times': t, 'br': br, 'hr': hr, 'rssi': rssi,
            'presence': pres, 'motion': mot, 'distances': dist,
            'csi': stats['csi'], 'fused': stats['fused'],
            'esp_ip': stats['esp_ip'], 'packets': stats['packets'],
            'last_rssi': last_rssi, 'last_dist': last_dist,
            'person_now': person_now,
            'cal': cal_info,
        })

@app.route('/calibrate', methods=['POST'])
def start_calibrate():
    with lock:
        cal['state'] = 'countdown'
        cal['countdown_until'] = time.time() + 10
        cal['measure_until'] = 0
        cal['samples'] = []
    return jsonify({'status': 'ok', 'message': 'Calibration started. Leave the room for 30s.'})

@app.route('/reset', methods=['POST'])
def reset_cal():
    with lock:
        cal['state'] = 'idle'
        cal['samples'] = []
        cal['motion_threshold'] = 3.0
        cal['baseline_mean'] = 0.0
        cal['baseline_std'] = 0.0
        cal['baseline_max'] = 0.0
    return jsonify({'status': 'ok', 'message': 'Reset to defaults. Threshold=3.0'})

def check_person(flags, motion, dist, targets, mmwave_hr=0, mmwave_br=0):
    global LAST_PERSON_SEEN
    pres_bit = flags & 1
    mm_pres_bit = (flags >> 3) & 1
    motion_bit = (flags >> 2) & 1

    thresh = cal['motion_threshold']

    person = (
        pres_bit or
        mm_pres_bit or
        (motion_bit and motion > thresh) or
        (targets > 0) or
        (dist > 0 and dist < 800) or
        (mmwave_hr > 0) or
        (mmwave_br > 0)
    )

    if person:
        LAST_PERSON_SEEN = time.time()

    return person

def parse_fused(p):
    magic = struct.unpack_from('<I', p, 0)[0]
    if magic != MAGIC_FUSED or len(p) < 48:
        return None
    flags = p[5]
    return {
        'flags': flags,
        'br': struct.unpack_from('<H', p, 6)[0] / 100.0,
        'hr': struct.unpack_from('<I', p, 8)[0] / 10000.0,
        'rssi': struct.unpack_from('<b', p, 12)[0],
        'presence': struct.unpack_from('<f', p, 20)[0],
        'motion': struct.unpack_from('<f', p, 16)[0],
        'distance': struct.unpack_from('<f', p, 36)[0],
        'targets': p[40],
        'confidence': p[41],
        'mmwave_hr': struct.unpack_from('<f', p, 28)[0],
        'mmwave_br': struct.unpack_from('<f', p, 32)[0],
    }

def parse_vitals(p):
    magic = struct.unpack_from('<I', p, 0)[0]
    if magic != MAGIC_VITALS or len(p) < 32:
        return None
    return {
        'flags': p[5],
        'br': struct.unpack_from('<H', p, 6)[0] / 100.0,
        'hr': struct.unpack_from('<I', p, 8)[0] / 10000.0,
        'rssi': struct.unpack_from('<b', p, 12)[0],
        'presence': struct.unpack_from('<f', p, 20)[0],
        'motion': struct.unpack_from('<f', p, 16)[0],
        'distance': 0,
        'targets': 0,
        'confidence': 0,
        'mmwave_hr': 0,
        'mmwave_br': 0,
    }

def udp_listener():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.bind(('0.0.0.0', UDP_PORT))
    s.settimeout(0.5)
    while True:
        try:
            pkt, addr = s.recvfrom(2048)
            if len(pkt) < 4:
                continue
            magic = struct.unpack_from('<I', pkt, 0)[0]
            with lock:
                stats['esp_ip'] = addr[0]
                stats['packets'] += 1
            if magic == MAGIC_CSI:
                with lock: stats['csi'] += 1
            elif magic == MAGIC_FUSED:
                v = parse_fused(pkt)
                if v:
                    with lock:
                        now = time.time()
                        person = check_person(v['flags'], v['motion'],
                                              v['distance'], v['targets'],
                                              v['mmwave_hr'], v['mmwave_br'])
                        if cal['state'] == 'countdown' and now >= cal['countdown_until']:
                            cal['state'] = 'measuring'
                            cal['measure_until'] = now + 20
                            print("Calibration: measuring for 20s...", flush=True)
                        if cal['state'] == 'measuring':
                            cal['samples'].append(v['motion'])
                            if now >= cal['measure_until']:
                                try:
                                    cal_samples = cal['samples']
                                    if cal_samples:
                                        n = len(cal_samples)
                                        mean = sum(cal_samples) / n
                                        var = sum((x - mean)**2 for x in cal_samples) / n
                                        std = var ** 0.5
                                        cal['baseline_mean'] = mean
                                        cal['baseline_std'] = std
                                        cal['baseline_max'] = max(cal_samples)
                                        cal['motion_threshold'] = min(max(mean * 1.5, mean + std, 1.0), 3.0)
                                        print(f"Calibration done: mean={mean:.3f} std={std:.3f} threshold={cal['motion_threshold']:.3f}", flush=True)
                                except Exception as e:
                                    print(f"Calibration compute error: {e}", flush=True)
                                    traceback.print_exc()
                                cal['state'] = 'done'
                        stats['fused'] += 1
                        t = now - start_time
                        data['times'].append(t)
                        data['br'].append(v['br'] if person else 0)
                        data['hr'].append(v['hr'] if person else 0)
                        data['rssi'].append(v['rssi'])
                        data['presence'].append(min(v['presence'] / 10, 1))
                        data['motion'].append(min(v['motion'] / 10, 1))
                        data['distance'].append(v['distance'])
                        data['has_target'].append(1 if person else 0)
            elif magic == MAGIC_VITALS:
                v = parse_vitals(pkt)
                if v:
                    with lock:
                        person = check_person(v['flags'], v['motion'], 0, 0, 0, 0)
                        stats['vitals'] += 1
                        t = time.time() - start_time
                        data['times'].append(t)
                        data['br'].append(v['br'] if person else 0)
                        data['hr'].append(v['hr'] if person else 0)
                        data['rssi'].append(v['rssi'])
                        data['presence'].append(min(v['presence'] / 10, 1))
                        data['motion'].append(min(v['motion'] / 10, 1))
                        data['distance'].append(0)
                        data['has_target'].append(1 if person else 0)
        except TimeoutError:
            pass
        except Exception as e:
            print(f"UDP error: {e}", flush=True)
            traceback.print_exc()

t = threading.Thread(target=udp_listener, daemon=True)
t.start()

if __name__ == '__main__':
    print(f"Dashboard: http://localhost:5050")
    app.run(host='0.0.0.0', port=5050, debug=False, threaded=True)
