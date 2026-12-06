#!/usr/bin/env python3
"""Local model monitor: a small read-only web dashboard for the model server.

    python3 dash.py            serves http://127.0.0.1:8090  (DASH_PORT changes the port, MODEL_URL the server it reads)

It samples once a second: the model server's own live data (/metrics and /slots, as Basalt serves them; Strata's
/metrics is read as far as it has the same fields), system memory from /proc, and video memory from nvidia-smi.
Nothing is written anywhere and the model server only sees plain GET requests.
"""
import json
import os
import subprocess
import threading
import time
import urllib.request
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

MODEL = os.environ.get("MODEL_URL", "http://127.0.0.1:8080")
PORT = int(os.environ.get("DASH_PORT", "8090"))
HERE = os.path.dirname(os.path.abspath(__file__))
HISTORY_SECONDS = 1800
GIB = 1024 ** 3

state = {}
history = deque(maxlen=HISTORY_SECONDS)
lock = threading.Lock()


def get_json(path, timeout=1.5):
    try:
        with urllib.request.urlopen(MODEL + path, timeout=timeout) as r:
            return json.load(r)
    except Exception:
        return None


def meminfo():
    out = {}
    with open("/proc/meminfo") as f:
        for line in f:
            key, value = line.split(":", 1)
            out[key] = int(value.split()[0]) * 1024
    return out


def find_engine():
    """The engine process: Basalt's is named basalt, Strata's strata-host."""
    for pid in os.listdir("/proc"):
        if not pid.isdigit():
            continue
        try:
            with open("/proc/%s/comm" % pid) as f:
                comm = f.read().strip()
        except OSError:
            continue
        if comm in ("basalt", "strata-host"):
            return int(pid), ("Basalt" if comm == "basalt" else "Strata")
    return None, None


def process_memory(pid):
    """Resident memory by kind, from the kernel's counters (cheap: no page walk)."""
    out = {"RssAnon": 0, "RssFile": 0, "RssShmem": 0}
    try:
        with open("/proc/%d/status" % pid) as f:
            for line in f:
                key = line.split(":", 1)[0]
                if key in out:
                    out[key] = int(line.split()[1]) * 1024
    except OSError:
        return None
    return out


def find_sensor(chip, label):
    """Path of a temperature input in /sys/class/hwmon, by chip name and sensor label."""
    base = "/sys/class/hwmon"
    try:
        for h in sorted(os.listdir(base)):
            d = os.path.join(base, h)
            try:
                with open(os.path.join(d, "name")) as f:
                    if f.read().strip() != chip:
                        continue
                for name in sorted(os.listdir(d)):
                    if name.startswith("temp") and name.endswith("_label"):
                        with open(os.path.join(d, name)) as f:
                            if f.read().strip() == label:
                                return os.path.join(d, name.replace("_label", "_input"))
            except OSError:
                continue
    except OSError:
        pass
    return None


SENSORS = {"cpu": find_sensor("k10temp", "Tctl") or find_sensor("coretemp", "Package id 0"),
           "ssd": find_sensor("nvme", "Composite")}


def read_temp(path):
    try:
        with open(path) as f:
            return int(f.read()) / 1000.0
    except Exception:
        return None


def cpu_times():
    with open("/proc/stat") as f:
        parts = [int(x) for x in f.readline().split()[1:]]
    idle = parts[3] + parts[4]
    return sum(parts), idle


def nvidia():
    try:
        q = "memory.used,memory.total,memory.free,utilization.gpu,temperature.gpu,power.draw,power.limit,fan.speed"
        g = subprocess.run(["nvidia-smi", "--query-gpu=" + q, "--format=csv,noheader,nounits"],
                           capture_output=True, text=True, timeout=4).stdout.strip().splitlines()[0].split(",")
        apps = subprocess.run(["nvidia-smi", "--query-compute-apps=pid,used_memory", "--format=csv,noheader,nounits"],
                              capture_output=True, text=True, timeout=4).stdout
        per = {}
        for line in apps.splitlines():
            p = [x.strip() for x in line.split(",")]
            if len(p) == 2 and p[0].isdigit() and p[1].isdigit():
                per[int(p[0])] = int(p[1]) * 1048576
        num = lambda s: float(s) if s.strip().replace(".", "", 1).isdigit() else None
        return {"used": int(g[0]) * 1048576, "total": int(g[1]) * 1048576, "free": int(g[2]) * 1048576,
                "util": num(g[3]), "temp": num(g[4]), "power": num(g[5]), "power_limit": num(g[6]),
                "fan": num(g[7]) if len(g) > 7 else None, "apps": per}
    except Exception:
        return None


def build(metrics, slots, mem, rss, gpu, engine_pid, engine_name, cpu_pct, temps):
    now = time.time()
    m = metrics or {}
    eng = m.get("engine") or {}
    live = m.get("live") or {}
    reqs = sorted(m.get("requests") or [], key=lambda r: r.get("time") or 0)   # the server lists newest first
    slot = slots[0] if isinstance(slots, list) and slots else {}
    online = metrics is not None

    # --- what the model is doing right now
    busy = bool(slot.get("is_processing")) or live.get("state") in ("generating", "reading", "prefill", "loading")
    generated = slot.get("generated", live.get("generated")) or 0
    if not online:
        activity = "offline"
    elif not busy:
        activity = "idle"
    elif str(slot.get("state", "")).startswith("decod") or generated > 0:
        activity = "generating"
    else:
        activity = "reading"
    last = reqs[-1] if reqs else {}
    max_context = eng.get("max_context") or slot.get("n_ctx") or 0
    if busy:
        prompt_tokens = slot.get("prompt_tokens", live.get("prompt_tokens")) or 0
        reused = slot.get("reused") or 0
        ctx_used = slot.get("ctx_used") or (prompt_tokens + generated)
        tok_s = (slot.get("tok_s") or live.get("tok_s")) if activity == "generating" else None
    else:
        prompt_tokens = last.get("prompt_tokens") or 0
        reused = last.get("reused") or 0
        generated = last.get("output_tokens") or 0
        ctx_used = prompt_tokens + generated
        tok_s = None

    # --- RAM: what the engine holds, what other programs hold, what is left
    total = mem.get("MemTotal", 0)
    available = mem.get("MemAvailable", 0)
    locked = (rss["RssAnon"] + rss["RssShmem"]) if rss else 0
    cache = rss["RssFile"] if rss else 0
    other = max(0, total - available - locked)
    rest = max(0, available - cache)
    ram = {"total": total, "available": available, "engine_locked": locked, "engine_cache": cache, "other_apps": other,
           "free": rest, "swap_used": mem.get("SwapTotal", 0) - mem.get("SwapFree", 0), "swap_total": mem.get("SwapTotal", 0)}

    # --- video memory
    hw = ((m.get("hardware") or {}).get("gpus") or [{}])[0]
    parts = hw.get("vram_parts") or {}
    vram = None
    if gpu:
        engine_total = gpu["apps"].get(engine_pid, 0) if engine_pid else 0
        experts = min(parts.get("experts") or 0, engine_total)
        kv = min(parts.get("kv") or 0, max(0, engine_total - experts))
        vram = {"total": gpu["total"], "free": gpu["free"], "experts": experts, "kv": kv,
                "engine_other": max(0, engine_total - experts - kv), "engine_total": engine_total,
                "desktop": max(0, gpu["used"] - engine_total),
                "util": gpu["util"], "temp": gpu["temp"], "power": gpu["power"], "power_limit": gpu["power_limit"]}

    totals = m.get("totals") or {}
    recent = []
    for r in reqs[-30:]:
        offered = r.get("drafts_offered") or 0
        recent.append({"time": r.get("time"), "prompt": r.get("prompt_tokens"), "reused": r.get("reused"),
                       "prompt_ms": r.get("prompt_ms"), "output": r.get("output_tokens"), "tok_s": r.get("decode_tok_s"),
                       "ttft": r.get("ttft_s"), "hit": r.get("hit_rate"),
                       "accept": (r.get("drafts_accepted") or 0) / offered if offered else None,
                       "finish": r.get("finish"), "duration": r.get("duration_s")})
    experts_total = (m.get("experts_map") or {}).get("total")
    info = {
        "online": online, "engine": engine_name if engine_pid else None, "model": eng.get("model"),
        "version": eng.get("version") or eng.get("engine"), "quant": eng.get("quant"), "kv": eng.get("kv"),
        "max_context": max_context, "expert_slots": eng.get("expert_slots") or hw.get("expert_slots"),
        "experts_total": experts_total, "since": totals.get("since"),
        "activity": activity, "phase": live.get("phase") if busy else None,
        "elapsed": live.get("elapsed_s") if busy else None, "tok_s": tok_s,
        "prompt_tokens": prompt_tokens, "reused": reused, "generated": generated,
        "max_tokens": slot.get("max_tokens") if busy else None, "prefill_done": slot.get("prefill_done") if busy else None,
        "ctx_used": ctx_used, "ram": ram, "vram": vram, "cpu": cpu_pct, "requests": recent,
        "totals": {"requests": totals.get("requests"), "written": totals.get("written"), "prompt": totals.get("prompt"),
                   "reused": totals.get("reused"), "decode_ms": totals.get("decode_ms")},
        "parked": (m.get("conversation") or {}).get("parked"), "now": now,
        "temps": {"gpu": gpu["temp"] if gpu else hw.get("temp"), "cpu": temps.get("cpu"), "ssd": temps.get("ssd"),
                  "gpu_fan": gpu.get("fan") if gpu else None},
    }
    point = [round(now, 1), None if tok_s is None else round(tok_s, 1), round(available / GIB, 2), round(locked / GIB, 2),
             None if not vram else round(vram["free"] / GIB, 2), None if not vram else vram["util"],
             ctx_used, None if cpu_pct is None else round(cpu_pct, 1),
             None if info["temps"]["gpu"] is None else round(info["temps"]["gpu"], 1),
             None if info["temps"]["cpu"] is None else round(info["temps"]["cpu"], 1)]
    return info, point


def sampler():
    gpu = None
    engine = (None, None)
    prev_cpu = cpu_times()
    tick = 0
    while True:
        started = time.time()
        try:
            if tick % 3 == 0:
                gpu = nvidia() or gpu
            if tick % 5 == 0 or engine[0] is None or not os.path.exists("/proc/%d" % engine[0]):
                engine = find_engine()
            metrics = get_json("/metrics")
            slots = get_json("/slots") if metrics is not None else None
            cur = cpu_times()
            dt, di = cur[0] - prev_cpu[0], cur[1] - prev_cpu[1]
            cpu_pct = 100.0 * (1 - di / dt) if dt > 0 else None
            prev_cpu = cur
            rss = process_memory(engine[0]) if engine[0] else None
            temps = {k: read_temp(v) for k, v in SENSORS.items() if v}
            info, point = build(metrics, slots, meminfo(), rss, gpu, engine[0], engine[1], cpu_pct, temps)
            with lock:
                state.clear()
                state.update(info)
                history.append(point)
        except Exception as e:                      # a sampling error must never stop the monitor
            with lock:
                state["error"] = repr(e)[:200]
        tick += 1
        time.sleep(max(0.05, 1.0 - (time.time() - started)))


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def send(self, code, body, ctype):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path = self.path.split("?", 1)[0]
        if path == "/api/state":
            with lock:
                body = json.dumps({"now": state, "history": list(history)}).encode()
            self.send(200, body, "application/json")
        elif path in ("/", "/index.html"):
            with open(os.path.join(HERE, "index.html"), encoding="utf-8") as f:
                page = f.read()
            with lock:                      # the first frame is drawn from this, before the first poll answers
                first = json.dumps({"now": state, "history": list(history)}).replace("</", "<\\/")
            self.send(200, page.replace("/*INITIAL*/null", first, 1).encode(), "text/html; charset=utf-8")
        else:
            self.send(404, b"not found", "text/plain")


if __name__ == "__main__":
    if os.environ.get("DASH_PIDFILE"):
        with open(os.environ["DASH_PIDFILE"], "w") as f:
            f.write(str(os.getpid()))
    threading.Thread(target=sampler, daemon=True).start()
    server = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    print("Local model monitor: http://127.0.0.1:%d" % PORT, flush=True)
    server.serve_forever()
