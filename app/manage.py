#!/usr/bin/env python3
"""iPerf3 multi-server management — process supervisor (container-friendly).

Runs each iperf3 -s as a child process (NOT systemd), tracks them, and a
background supervisor keeps the desired set alive (restart-on-exit). Desired
state persists to a JSON file on a Docker volume, so it survives container
restarts. Used by the REST API (app.main); the MCP server talks to the REST
API instead of importing this, so there is a single supervisor.

No sudo: the container runs as root (host networking + NET_ADMIN cap), so
ss/ss -K and spawning iperf3 need no privilege escalation.
"""
import ipaddress
import json
import os
import socket
import subprocess
import threading
import time

IPERF3 = os.environ.get("IPERF3_BIN", "/usr/bin/iperf3")
DATA_DIR = os.environ.get("IPERF3_DATA", "/app/data")
STATE_FILE = os.path.join(DATA_DIR, "servers.json")
LOG_DIR = os.path.join(DATA_DIR, "logs")
BASE_PORT = int(os.environ.get("BASE_PORT", "5201"))
NUM_PORTS = int(os.environ.get("NUM_PORTS", "16"))

_lock = threading.RLock()
_procs = {}        # port -> Popen
_desired = {}      # port -> {"bind": str, "enabled": bool}
_logfiles = {}     # port -> open file handle
_started = False


# ---- shell / discovery helpers -------------------------------------------
def sh(args, timeout=12):
    return subprocess.run(args, capture_output=True, text=True, timeout=timeout)


def iperf3_version():
    try:
        return sh([IPERF3, "--version"]).stdout.splitlines()[0]
    except Exception:
        return "unavailable"


def host_interfaces():
    out = [{"iface": "all", "ip": "0.0.0.0", "label": "All interfaces (0.0.0.0)"}]
    try:
        res = sh(["ip", "-o", "-4", "addr", "show", "scope", "global"]).stdout
        for line in res.splitlines():
            p = line.split()
            if len(p) >= 4:
                iface, ip = p[1], p[3].split("/")[0]
                if iface.startswith(("docker", "br-", "veth")) or ip.startswith("172.17."):
                    continue
                out.append({"iface": iface, "ip": ip, "label": "%s  (%s)" % (ip, iface)})
    except Exception:
        pass
    return out


def port_listening(port):
    try:
        out = sh(["ss", "-ltnH"]).stdout
        suffix = ":" + str(int(port))
        for line in out.splitlines():
            p = line.split()
            if len(p) >= 4 and p[3].endswith(suffix):
                return True
    except Exception:
        pass
    return False


def _peer_host(peer):
    peer = (peer or "").strip()
    if peer.startswith("["):
        host = peer[1:peer.index("]")]
    else:
        host = peer.rsplit(":", 1)[0]
    if host.lower().startswith("::ffff:") and "." in host:
        host = host.split(":")[-1]
    return host


def connected_clients(port):
    peers = []
    try:
        out = sh(["ss", "-Htn", "state", "established"]).stdout
        for line in out.splitlines():
            p = line.split()
            if len(p) >= 4 and p[2].endswith(":" + str(int(port))):
                peers.append(p[3])
    except Exception:
        pass
    return peers


# ---- state persistence ----------------------------------------------------
def _ensure_dirs():
    os.makedirs(LOG_DIR, exist_ok=True)


def _save():
    _ensure_dirs()
    tmp = STATE_FILE + ".tmp"
    with open(tmp, "w") as f:
        json.dump({str(k): v for k, v in _desired.items()}, f)
    os.replace(tmp, STATE_FILE)


def _load():
    global _desired
    try:
        with open(STATE_FILE) as f:
            _desired = {int(k): v for k, v in json.load(f).items()}
    except FileNotFoundError:
        _desired = {p: {"bind": "0.0.0.0", "enabled": True}
                    for p in range(BASE_PORT, BASE_PORT + NUM_PORTS)}
        _ensure_dirs()
        _save()
    except Exception:
        _desired = {}


# ---- process control (hold _lock) -----------------------------------------
def _logfile(port):
    return os.path.join(LOG_DIR, "%d.log" % int(port))


def _spawn(port):
    cfg = _desired.get(port)
    if not cfg:
        return
    bind = cfg.get("bind", "0.0.0.0")
    # --forceflush: flush interval output each second instead of block-buffering
    # to the log file, so `tail -F` (the console's live log) streams smoothly.
    args = [IPERF3, "-s", "-p", str(port), "--forceflush"]
    if bind and bind != "0.0.0.0":
        args += ["-B", bind]
    _ensure_dirs()
    lf = open(_logfile(port), "a", buffering=1)
    lf.write("[%s] starting: %s\n" % (time.strftime("%Y-%m-%dT%H:%M:%S%z"), " ".join(args)))
    _logfiles[port] = lf
    _procs[port] = subprocess.Popen(args, stdout=lf, stderr=subprocess.STDOUT)


def _kill(port):
    p = _procs.pop(port, None)
    if p and p.poll() is None:
        p.terminate()
        try:
            p.wait(3)
        except Exception:
            p.kill()
    lf = _logfiles.pop(port, None)
    if lf:
        try:
            lf.close()
        except Exception:
            pass


def _supervise():
    while True:
        try:
            with _lock:
                for port, cfg in list(_desired.items()):
                    if cfg.get("enabled"):
                        p = _procs.get(port)
                        if p is None or p.poll() is not None:
                            _spawn(port)
                    elif port in _procs:
                        _kill(port)
                for port in list(_procs):
                    if port not in _desired:
                        _kill(port)
        except Exception:
            pass
        time.sleep(2)


def start_supervisor():
    global _started
    with _lock:
        if _started:
            return
        _load()
        _started = True
    threading.Thread(target=_supervise, daemon=True).start()


# ---- validation -----------------------------------------------------------
def _validate(port, bind):
    port = int(port)
    if not (1 <= port <= 65535):
        raise ValueError("port out of range (1-65535)")
    bind = bind or "0.0.0.0"
    if bind != "0.0.0.0":
        valid = {i["ip"] for i in host_interfaces()}
        if bind not in valid:
            ipaddress.ip_address(bind)
    return port, bind


# ---- public API (used by REST; MCP proxies REST) --------------------------
def list_ports():
    with _lock:
        return sorted(_desired)


def read_instance(port):
    with _lock:
        c = _desired.get(int(port))
        return {"port": int(port), "bind": c["bind"]} if c else None


def status(port):
    with _lock:
        c = _desired.get(int(port))
        p = _procs.get(int(port))
        running = bool(p and p.poll() is None)
        pid = p.pid if running else 0
        bind = (c or {}).get("bind", "0.0.0.0")
        enabled = (c or {}).get("enabled", False)
    peers = connected_clients(port)
    return {
        "port": int(port), "bind": bind, "enabled": enabled,
        "running": running,
        "active": "active" if running else ("stopped" if c else "absent"),
        "substate": "running" if running else "dead",
        "pid": pid, "listening": port_listening(port),
        "clients": peers, "client_count": len(peers),
    }


def list_servers():
    return [status(p) for p in list_ports()]


def create_server(port, bind="0.0.0.0"):
    port, bind = _validate(port, bind)
    with _lock:
        if port in _desired:
            raise ValueError("a server on port %d already exists" % port)
        _desired[port] = {"bind": bind, "enabled": True}
        _save()
        _spawn(port)
    time.sleep(0.3)
    st = status(port)
    st["ok"] = st["running"]
    return st


def delete_server(port):
    port = int(port)
    with _lock:
        if port not in _desired:
            raise ValueError("no server on port %d" % port)
        _kill(port)
        _desired.pop(port, None)
        _save()
    return {"ok": True, "port": port, "deleted": True}


def server_action(port, action):
    port = int(port)
    if action not in ("start", "stop", "restart"):
        raise ValueError("action must be start|stop|restart")
    with _lock:
        c = _desired.get(port)
        if not c:
            raise ValueError("no server on port %d" % port)
        if action == "start":
            c["enabled"] = True
            _save()
            if not (_procs.get(port) and _procs[port].poll() is None):
                _spawn(port)
        elif action == "stop":
            c["enabled"] = False
            _save()
            _kill(port)
        else:  # restart
            c["enabled"] = True
            _save()
            _kill(port)
            _spawn(port)
    time.sleep(0.3)
    return {"ok": True, "port": port, "action": action, "running": status(port)["running"]}


def disconnect(port, peer=None):
    port = int(port)
    if read_instance(port) is None:
        raise ValueError("no server on port %d" % port)
    if not peer:
        with _lock:
            _kill(port)
            _spawn(port)
        return {"ok": True, "port": port, "method": "restart", "closed": "all"}
    ip = _peer_host(peer)
    ipaddress.ip_address(ip)
    r = sh(["ss", "-K", "dst", ip, "sport", "=", str(port)])
    if r.returncode != 0:
        return {"ok": False, "port": port, "method": "ss -K",
                "stderr": r.stderr.strip() or r.stdout.strip(),
                "hint": "need NET_ADMIN cap; use disconnect-all"}
    return {"ok": True, "port": port, "method": "ss -K", "closed": ip}


def next_free_ports(start, count):
    used = set(list_ports())
    ports, p = [], int(start)
    while len(ports) < int(count) and p <= 65535:
        if p not in used:
            ports.append(p)
        p += 1
    return ports


def create_many(start_port=5201, count=1, bind="0.0.0.0"):
    count = int(count)
    if not (1 <= count <= 256):
        raise ValueError("count must be 1-256")
    results = []
    for p in next_free_ports(start_port, count):
        try:
            results.append(create_server(p, bind))
        except ValueError as e:
            results.append({"port": p, "ok": False, "error": str(e)})
    return {"requested": count,
            "created": [r["port"] for r in results if r.get("ok") is not False],
            "results": results}


def delete_all():
    results = []
    for p in list_ports():
        try:
            results.append(delete_server(p))
        except Exception as e:
            results.append({"port": p, "ok": False, "error": str(e)})
    return {"deleted": [r["port"] for r in results if r.get("ok")], "results": results}


def logs(port, lines=60):
    lines = max(1, min(int(lines), 500))
    try:
        with open(_logfile(port)) as f:
            data = f.readlines()
        return "".join(data[-lines:]) or "(no log yet)"
    except FileNotFoundError:
        return "(no log yet)"


def log_file(port):
    _ensure_dirs()
    lf = _logfile(port)
    if not os.path.exists(lf):
        open(lf, "a").close()
    return lf
