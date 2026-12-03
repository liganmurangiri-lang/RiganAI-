import json
import os
import secrets
import shlex
import shutil
import signal
import subprocess
import threading
import time
import uuid
from functools import wraps
from pathlib import Path

from flask import (Flask, Response, abort, redirect, render_template_string,
                   request, session)
from markupsafe import Markup

HOME = Path(os.environ.get("RIGAN_HOME", Path.home() / "rigan_rp"))
APPS, LOGS = HOME / "apps", HOME / "logs"
DB = HOME / "services.json"
for d in (APPS, LOGS):
    d.mkdir(parents=True, exist_ok=True)

PASSWORD = os.environ.get("RIGAN_PASSWORD", "admin123")
HOST = os.environ.get("RIGAN_HOST", "127.0.0.1")   # tumia 0.0.0.0 kuruhusu mtandao wa Wi-Fi
PORT = int(os.environ.get("RIGAN_PORT", "8000"))

KEYFILE = HOME / "secret.key"
if not KEYFILE.exists():
    KEYFILE.write_text(secrets.token_hex(32))

app = Flask(__name__)
app.secret_key = KEYFILE.read_text()
lock = threading.Lock()
procs = {}  # sid -> Popen


# ------------------------------------------------------------------ data
def load():
    try:
        return json.loads(DB.read_text())
    except Exception:
        return {}


def save(data):
    DB.write_text(json.dumps(data, indent=2))


def get(sid):
    return load().get(sid)


def update(sid, **kw):
    with lock:
        data = load()
        if sid in data:
            data[sid].update(kw)
            save(data)


def parse_env(text):
    out = {}
    for line in (text or "").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            out[k.strip()] = v.strip()
    return out


def next_port():
    used = {int(s.get("port") or 0) for s in load().values()}
    p = 9001
    while p in used:
        p += 1
    return p


# ------------------------------------------------------------------ logs
def logfile(sid):
    return LOGS / f"{sid}.log"


def log(sid, msg):
    with open(logfile(sid), "a") as f:
        f.write(msg + "\n")


def run(sid, cmd, cwd, env=None):
    """Endesha amri ya shell, andika pato kwenye log, rudisha return code."""
    log(sid, f"$ {cmd}")
    with open(logfile(sid), "a") as f:
        p = subprocess.Popen(cmd, shell=True, cwd=str(cwd), env=env,
                             stdout=f, stderr=subprocess.STDOUT)
        return p.wait()


# ------------------------------------------------------------------ process control
def svc_env(s):
    env = os.environ.copy()
    env.update(parse_env(s.get("env")))
    env["PORT"] = str(s.get("port"))
    return env


def is_running(sid):
    p = procs.get(sid)
    return p is not None and p.poll() is None


def stop(sid):
    p = procs.pop(sid, None)
    if p and p.poll() is None:
        try:
            os.killpg(os.getpgid(p.pid), signal.SIGTERM)
            p.wait(timeout=5)
        except Exception:
            try:
                os.killpg(os.getpgid(p.pid), signal.SIGKILL)
            except Exception:
                pass
    if get(sid):
        update(sid, status="stopped")
        log(sid, "[RIGAN RP] imesimamishwa")


def start(sid):
    s = get(sid)
    if not s or is_running(sid):
        return
    d = APPS / sid
    if s["type"] == "cron":
        update(sid, status="scheduled")
        log(sid, "[RIGAN RP] cron job imewashwa")
        return
    if s["type"] == "static":
        publish = d / (s.get("publish") or ".")
        cmd = f"python -m http.server {s['port']} --directory {shlex.quote(str(publish))}"
    else:
        cmd = s.get("start_cmd") or "echo 'Hakuna start command'"
    log(sid, f"[RIGAN RP] anza: {cmd} (PORT={s['port']})")
    f = open(logfile(sid), "a")
    procs[sid] = subprocess.Popen(cmd, shell=True, cwd=str(d), env=svc_env(s),
                                  stdout=f, stderr=subprocess.STDOUT,
                                  start_new_session=True)
    update(sid, status="running")


def deploy(sid):
    s = get(sid)
    if not s:
        return
    update(sid, status="deploying")
    stop(sid)
    update(sid, status="deploying")
    d = APPS / sid
    log(sid, f"\n=== DEPLOY {time.strftime('%F %T')} ===")
    env = svc_env(s)
    branch = shlex.quote(s.get("branch") or "main")
    repo = s.get("repo", "").strip()
    try:
        if repo:
            if (d / ".git").exists():
                rc = run(sid, f"git fetch origin && git checkout {branch} && "
                              f"git reset --hard origin/{branch}", d, env)
            else:
                shutil.rmtree(d, ignore_errors=True)
                rc = run(sid, f"git clone --depth 1 -b {branch} {shlex.quote(repo)} {shlex.quote(str(d))}", APPS, env)
            if rc != 0:
                update(sid, status="failed")
                log(sid, "[RIGAN RP] git imeshindwa")
                return
        else:
            d.mkdir(exist_ok=True)
        if s.get("build_cmd"):
            if run(sid, s["build_cmd"], d, env) != 0:
                update(sid, status="failed")
                log(sid, "[RIGAN RP] build imeshindwa")
                return
        update(sid, last_deploy=time.strftime("%F %T"))
        start(sid)
        log(sid, "[RIGAN RP] deploy imekamilika")
    except Exception as e:
        update(sid, status="failed")
        log(sid, f"[RIGAN RP] kosa: {e}")


def bg(fn, *a):
    threading.Thread(target=fn, args=a, daemon=True).start()


def cron_loop():
    while True:
        now = time.time()
        for sid, s in load().items():
            if s["type"] != "cron" or s.get("status") != "scheduled":
                continue
            every = max(1, int(s.get("interval") or 60)) * 60
            if now - float(s.get("last_run") or 0) >= every:
                update(sid, last_run=now)
                bg(lambda i=sid, sv=s: (log(i, f"\n--- cron {time.strftime('%F %T')} ---"),
                                        run(i, sv.get("start_cmd") or "true", APPS / i, svc_env(sv))))
        time.sleep(20)


def live_status(s):
    sid = s["id"]
    if s["type"] != "cron" and s.get("status") == "running" and not is_running(sid):
        return "crashed"
    return s.get("status", "stopped")


# ------------------------------------------------------------------ UI
BASE = """<!doctype html><html><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{{title}} - RIGAN RP</title>
<style>
:root{--bg:#0b0b14;--card:#14141f;--line:#262638;--fg:#e8e8f2;--dim:#8a8aa5;--pri:#8b5cf6;--ok:#22c55e;--bad:#ef4444;--warn:#f59e0b}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--fg);font-family:system-ui,sans-serif}
header{display:flex;justify-content:space-between;align-items:center;padding:14px 16px;border-bottom:1px solid var(--line)}
header a{color:var(--fg);text-decoration:none;font-weight:700;letter-spacing:2px}
header b{color:var(--pri)}main{padding:16px;max-width:760px;margin:auto}
.card{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:14px;margin-bottom:12px}
.row{display:flex;justify-content:space-between;align-items:center;gap:8px}
.badge{padding:2px 10px;border-radius:99px;font-size:12px;border:1px solid}
.running{color:var(--ok)}.scheduled{color:var(--ok)}.failed,.crashed{color:var(--bad)}.deploying{color:var(--warn)}.stopped{color:var(--dim)}
label{display:block;margin:10px 0 4px;color:var(--dim);font-size:13px}
input,select,textarea{width:100%;padding:10px;border-radius:8px;border:1px solid var(--line);background:#0e0e18;color:var(--fg);font-size:15px}
textarea{min-height:80px;font-family:monospace}
button,.btn{background:var(--pri);color:#fff;border:0;border-radius:8px;padding:10px 14px;font-size:14px;text-decoration:none;display:inline-block}
.btn2{background:#2a2a40}.danger{background:var(--bad)}
pre{background:#05050a;border:1px solid var(--line);border-radius:8px;padding:10px;height:320px;overflow:auto;font-size:12px;white-space:pre-wrap;word-break:break-all}
.actions{display:flex;flex-wrap:wrap;gap:8px;margin:10px 0}.actions form{margin:0}
small{color:var(--dim)}h2,h3{margin:6px 0 10px}
</style></head><body>
<header><a href="/">RIGAN <b>RP</b></a>{% if session.ok %}<a href="/logout" style="font-weight:400;color:var(--dim)">Toka</a>{% endif %}</header>
<main>{{body}}</main></body></html>"""


def page(tpl, title="Dashboard", **ctx):
    body = Markup(render_template_string(tpl, **ctx))
    return render_template_string(BASE, title=title, body=body)


def auth(fn):
    @wraps(fn)
    def w(*a, **k):
        if not session.get("ok"):
            return redirect("/login")
        return fn(*a, **k)
    return w


LOGIN = """<div class="card"><h2>Ingia</h2>{% if err %}<p style="color:var(--bad)">Nenosiri si sahihi</p>{% endif %}
<form method="post"><label>Nenosiri</label><input type="password" name="pw" autofocus>
<p><button>Ingia</button></p></form></div>"""

INDEX = """<div class="row"><h2>Huduma zako</h2><a class="btn" href="/new">+ Mpya</a></div>
{% for s in services %}<a href="/s/{{s.id}}" style="text-decoration:none;color:inherit"><div class="card">
<div class="row"><b>{{s.name}}</b><span class="badge {{s.st}}">{{s.st}}</span></div>
<small>{{s.type}}{% if s.type!='cron' %} · port {{s.port}}{% endif %}{% if s.last_deploy %} · {{s.last_deploy}}{% endif %}</small>
</div></a>{% else %}<div class="card"><small>Bado hakuna huduma. Bonyeza "+ Mpya".</small></div>{% endfor %}"""

FORM = """<div class="card"><h2>{{ 'Hariri' if s else 'Huduma mpya' }}</h2>
<form method="post" action="{{action}}">
<label>Jina</label><input name="name" required value="{{s.name if s else ''}}">
<label>Aina</label><select name="type">
{% for t,l in [('web','Web Service'),('static','Static Site'),('cron','Cron Job')] %}
<option value="{{t}}" {{'selected' if s and s.type==t}}>{{l}}</option>{% endfor %}</select>
<label>Git repo URL (acha wazi kama huna)</label><input name="repo" value="{{s.repo if s else ''}}">
<label>Branch</label><input name="branch" value="{{s.branch if s else 'main'}}">
<label>Build command</label><input name="build_cmd" placeholder="pip install -r requirements.txt" value="{{s.build_cmd if s else ''}}">
<label>Start command (cron: amri ya kuendesha)</label><input name="start_cmd" placeholder="python app.py" value="{{s.start_cmd if s else ''}}">
<label>Publish directory (static pekee)</label><input name="publish" placeholder="." value="{{s.publish if s else ''}}">
<label>Port (inapatikana kama $PORT)</label><input name="port" type="number" value="{{s.port if s else port}}">
<label>Cron: kila dakika ngapi</label><input name="interval" type="number" value="{{s.interval if s else 60}}">
<label>Environment variables (KEY=VALUE kila mstari)</label><textarea name="env">{{s.env if s else ''}}</textarea>
<label><input type="checkbox" name="auto" style="width:auto" {{'checked' if not s or s.auto}}> Auto-deploy kupitia webhook</label>
<p><button>Hifadhi</button></p></form></div>"""

DETAIL = """<div class="row"><h2>{{s.name}}</h2><span class="badge {{st}}">{{st}}</span></div>
<small>{{s.type}}{% if s.repo %} · {{s.repo}}{% endif %}</small>
{% if s.type!='cron' %}<p><a class="btn btn2" href="{{url}}" target="_blank">Fungua {{url}}</a></p>{% endif %}
<div class="actions">
{% for a,l,c in [('deploy','Deploy',''),('start','Anza','btn2'),('stop','Simamisha','btn2'),('restart','Restart','btn2'),('delete','Futa','danger')] %}
<form method="post" action="/s/{{s.id}}/{{a}}" {% if a=='delete' %}onsubmit="return confirm('Futa huduma hii?')"{% endif %}><button class="{{c}}">{{l}}</button></form>{% endfor %}
<a class="btn btn2" href="/s/{{s.id}}/edit">Hariri</a></div>
<h3>Logs</h3><pre id="log">...</pre>
<div class="card"><small>Webhook ya auto-deploy (POST):<br>{{hook}}</small></div>
<script>
const pre=document.getElementById('log');
async function t(){try{const r=await fetch('/s/{{s.id}}/logs');const x=await r.text();
const bottom=pre.scrollTop+pre.clientHeight>=pre.scrollHeight-30;pre.textContent=x;if(bottom)pre.scrollTop=pre.scrollHeight}catch(e){}}
t();setInterval(t,2000);
</script>"""


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        if secrets.compare_digest(request.form.get("pw", ""), PASSWORD):
            session["ok"] = True
            return redirect("/")
        return page(LOGIN, "Ingia", err=True)
    return page(LOGIN, "Ingia", err=False)


@app.route("/logout")
def logout():
    session.clear()
    return redirect("/login")


@app.route("/")
@auth
def index():
    svcs = list(load().values())
    for s in svcs:
        s["st"] = live_status(s)
    return page(INDEX, services=svcs)


def form_to_service(base=None):
    f = request.form
    s = base or {"id": uuid.uuid4().hex[:8], "token": secrets.token_hex(12), "status": "stopped"}
    s.update(name=f["name"].strip(), type=f["type"], repo=f.get("repo", "").strip(),
             branch=f.get("branch", "main").strip() or "main", build_cmd=f.get("build_cmd", "").strip(),
             start_cmd=f.get("start_cmd", "").strip(), publish=f.get("publish", "").strip(),
             port=int(f.get("port") or next_port()), interval=int(f.get("interval") or 60),
             env=f.get("env", ""), auto=bool(f.get("auto")))
    return s


@app.route("/new", methods=["GET", "POST"])
@auth
def new():
    if request.method == "POST":
        s = form_to_service()
        with lock:
            data = load()
            data[s["id"]] = s
            save(data)
        bg(deploy, s["id"])
        return redirect(f"/s/{s['id']}")
    return page(FORM, "Mpya", s=None, action="/new", port=next_port())


@app.route("/s/<sid>")
@auth
def detail(sid):
    s = get(sid) or abort(404)
    host = request.host.split(":")[0]
    return page(DETAIL, s["name"], s=s, st=live_status(s), url=f"http://{host}:{s['port']}",
                hook=f"{request.host_url}hook/{sid}/{s['token']}")


@app.route("/s/<sid>/edit", methods=["GET", "POST"])
@auth
def edit(sid):
    s = get(sid) or abort(404)
    if request.method == "POST":
        new_s = form_to_service(dict(s))
        with lock:
            data = load()
            data[sid] = new_s
            save(data)
        return redirect(f"/s/{sid}")
    return page(FORM, "Hariri", s=s, action=f"/s/{sid}/edit", port=s["port"])


@app.route("/s/<sid>/logs")
@auth
def logs(sid):
    f = logfile(sid)
    txt = "\n".join(f.read_text(errors="ignore").splitlines()[-300:]) if f.exists() else ""
    return Response(txt, mimetype="text/plain")


@app.route("/s/<sid>/<action>", methods=["POST"])
@auth
def act(sid, action):
    if not get(sid):
        abort(404)
    if action == "deploy":
        bg(deploy, sid)
    elif action == "start":
        start(sid)
    elif action == "stop":
        stop(sid)
    elif action == "restart":
        stop(sid)
        start(sid)
    elif action == "delete":
        stop(sid)
        with lock:
            data = load()
            data.pop(sid, None)
            save(data)
        shutil.rmtree(APPS / sid, ignore_errors=True)
        logfile(sid).unlink(missing_ok=True)
        return redirect("/")
    else:
        abort(404)
    return redirect(f"/s/{sid}")


@app.route("/hook/<sid>/<token>", methods=["POST"])
def hook(sid, token):
    s = get(sid)
    if not s or not secrets.compare_digest(token, s["token"]) or not s.get("auto"):
        abort(403)
    bg(deploy, sid)
    return "deploy started"


if __name__ == "__main__":
    # Rudisha huduma zilizokuwa zinaendeshwa kabla ya restart
    for sid, s in load().items():
        if s.get("status") in ("running", "scheduled", "deploying"):
            update(sid, status="stopped")
            if s["type"] != "cron" and (APPS / sid).exists():
                start(sid)
            elif s["type"] == "cron":
                update(sid, status="scheduled")
    threading.Thread(target=cron_loop, daemon=True).start()
    if PASSWORD == "admin123":
        print("ONYO: badilisha nenosiri -> export RIGAN_PASSWORD='...'")
    print(f"RIGAN RP: http://{HOST}:{PORT}")
    app.run(host=HOST, port=PORT, threaded=True)
