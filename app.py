#!/usr/bin/env python3
"""All-in-one Controller kwa Termux: TV, PC, Gari, Drone, IoT.
Endesha:  python controller.py   -> fungua http://localhost:5000 kwenye browser ya simu
"""
import socket
import subprocess
import urllib.request
from flask import Flask, jsonify, request, abort

# ===================== MIPANGILIO (BADILISHA HAPA) =====================
PIN = "1234"                      # badilisha PIN yako
TV_IP = "192.168.1.50"            # IP ya Android TV (washa ADB debugging)
PC_HOST = "user@192.168.1.20"     # SSH ya kompyuta (Linux/Mac; Windows tumia OpenSSH)
CAR_URL = "http://192.168.1.60"   # ESP32/Arduino ya gari (routes: /forward /back /left /right /stop)
DRONE_ADDR = ("192.168.10.1", 8889)  # DJI Tello (unganisha Wi-Fi ya drone)
IOT_URL = "http://192.168.1.70"   # kifaa cha IoT/relay (routes: /on /off)
# ========================================================================

app = Flask(__name__)


def sh(cmd, timeout=8):
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return (r.stdout + r.stderr).strip() or "OK"
    except Exception as e:
        return f"Kosa: {e}"


def http_get(url):
    try:
        with urllib.request.urlopen(url, timeout=4) as r:
            return f"OK {r.status}"
    except Exception as e:
        return f"Kosa: {e}"


# ---------- TV (ADB) ----------
TV_KEYS = {
    "power": 26, "up": 19, "down": 20, "left": 21, "right": 22, "ok": 23,
    "back": 4, "home": 3, "volup": 24, "voldown": 25, "mute": 164,
    "chup": 166, "chdown": 167,
}


def tv(action):
    if action == "connect":
        return sh(["adb", "connect", f"{TV_IP}:5555"])
    if action in TV_KEYS:
        return sh(["adb", "-s", f"{TV_IP}:5555", "shell", "input", "keyevent", str(TV_KEYS[action])])
    abort(404)


# ---------- PC (SSH) ----------
PC_CMDS = {
    "lock": "loginctl lock-session",
    "sleep": "systemctl suspend",
    "shutdown": "shutdown -h +1",
    "cancel": "shutdown -c",
    "volup": "amixer set Master 5%+",
    "voldown": "amixer set Master 5%-",
    "mute": "amixer set Master toggle",
}


def pc(action):
    if action not in PC_CMDS:
        abort(404)
    return sh(["ssh", "-o", "ConnectTimeout=4", PC_HOST, PC_CMDS[action]])


# ---------- GARI (ESP32 HTTP) ----------
def car(action):
    if action not in ("forward", "back", "left", "right", "stop"):
        abort(404)
    return http_get(f"{CAR_URL}/{action}")


# ---------- DRONE (Tello UDP) ----------
_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
_sock.settimeout(3)
DRONE_CMDS = {
    "connect": "command", "takeoff": "takeoff", "land": "land", "emergency": "emergency",
    "up": "up 30", "down": "down 30", "forward": "forward 30", "back": "back 30",
    "left": "left 30", "right": "right 30", "cw": "cw 30", "ccw": "ccw 30",
}


def drone(action):
    if action not in DRONE_CMDS:
        abort(404)
    try:
        _sock.sendto(DRONE_CMDS[action].encode(), DRONE_ADDR)
        return _sock.recvfrom(1024)[0].decode()
    except Exception as e:
        return f"Kosa: {e}"


# ---------- IoT ----------
def iot(action):
    if action not in ("on", "off"):
        abort(404)
    return http_get(f"{IOT_URL}/{action}")


MODULES = {"tv": tv, "pc": pc, "car": car, "drone": drone, "iot": iot}

# ---------- UI ----------
LAYOUT = {
    "TV": ("tv", ["connect", "power", "up", "home", "left", "ok", "right", "back", "down", "mute",
                  "volup", "voldown", "chup", "chdown"]),
    "Kompyuta": ("pc", ["lock", "sleep", "shutdown", "cancel", "volup", "voldown", "mute"]),
    "Gari": ("car", ["forward", "left", "stop", "right", "back"]),
    "Drone": ("drone", ["connect", "takeoff", "land", "up", "forward", "down", "left", "back", "right",
                        "ccw", "cw", "emergency"]),
    "IoT": ("iot", ["on", "off"]),
}


def build_page():
    sections = ""
    for title, (mod, actions) in LAYOUT.items():
        btns = "".join(f'<button onclick="send(\'{mod}\',\'{a}\')">{a}</button>' for a in actions)
        sections += f"<h2>{title}</h2><div class='grid'>{btns}</div>"
    return f"""<!doctype html><html><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Controller</title>
<style>
body{{font-family:sans-serif;background:#111;color:#eee;margin:0;padding:12px}}
h2{{margin:18px 0 6px;color:#7cf}}
.grid{{display:grid;grid-template-columns:repeat(3,1fr);gap:8px}}
button{{padding:16px 4px;font-size:16px;border:0;border-radius:10px;background:#2a3b55;color:#fff}}
button:active{{background:#4a6fa5}}
#log{{position:sticky;bottom:0;background:#000;padding:8px;margin-top:14px;border-radius:8px;font-size:13px}}
</style></head><body>
<h1>Controller</h1>{sections}<div id="log">Tayari</div>
<script>
let pin=localStorage.getItem('pin')||prompt('PIN:');localStorage.setItem('pin',pin);
async function send(m,a){{
  const r=await fetch(`/api/${{m}}/${{a}}`,{{method:'POST',headers:{{'X-PIN':pin}}}});
  if(r.status==401){{localStorage.removeItem('pin');location.reload();return}}
  document.getElementById('log').textContent=m+'/'+a+': '+(await r.text());
}}
</script></body></html>"""


@app.route("/")
def index():
    return build_page()


@app.route("/api/<module>/<action>", methods=["POST"])
def api(module, action):
    if request.headers.get("X-PIN") != PIN:
        abort(401)
    if module not in MODULES:
        abort(404)
    return MODULES[module](action)


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000)
        
