#!/usr/bin/env python3
"""Shared iperf3 multi-server management logic.

Each managed iperf3 server is a systemd template instance `iperf3@<port>.service`
whose bind args live in /opt/iperf3-console/servers/<port>.env (IPERF3_ARGS=...).
Imported by both the REST API (app.main) and the MCP server (app.mcp_server),
so the two interfaces always behave identically.

Privileged ops go through `sudo -n` (fcp has passwordless sudo on this lab VM):
systemctl, journalctl, ss -K.
"""
import ipaddress
import os
import re
import socket
import subprocess
import time

IPERF3 = "/usr/bin/iperf3"
BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))  # /opt/iperf3-console
SERVERS_DIR = os.path.join(BASE, "servers")


# ---- low-level helpers ----------------------------------------------------
def sh(args, timeout=12):
    return subprocess.run(args, capture_output=True, text=True, timeout=timeout)


def unit(port):
    return "iperf3@%d.service" % int(port)


def _env_path(port):
    return os.path.join(SERVERS_DIR, "%d.env" % int(port))


def systemctl(port, *actions):
    return sh(["sudo", "-n", "systemctl", *actions, unit(port)])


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
    """True if something LISTENs on the port. Read the socket table with ss
    instead of connecting — dialing an iperf3 control port makes it log
    'unable to receive cookie' for every probe."""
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


# ---- instance config ------------------------------------------------------
def list_ports():
    ports = []
    try:
        for f in os.listdir(SERVERS_DIR):
            m = re.match(r"(\d+)\.env$", f)
            if m:
                ports.append(int(m.group(1)))
    except FileNotFoundError:
        pass
    return sorted(ports)


def read_instance(port):
    bind = "0.0.0.0"
    try:
        txt = open(_env_path(port)).read()
    except FileNotFoundError:
        return None
    m = re.search(r'IPERF3_ARGS\s*=\s*"?([^"\n]*)', txt)
    if m:
        a = m.group(1).split()
        if "-B" in a:
            bind = a[a.index("-B") + 1]
    return {"port": int(port), "bind": bind}


def _write_instance(port, bind):
    os.makedirs(SERVERS_DIR, exist_ok=True)
    args = "-s -p %d" % int(port)
    if bind and bind != "0.0.0.0":
        args += " -B %s" % bind
    with open(_env_path(port), "w") as f:
        f.write("IPERF3_ARGS=%s\n" % args)


def _validate(port, bind):
    port = int(port)
    if not (1 <= port <= 65535):
        raise ValueError("port out of range (1-65535)")
    if bind and bind != "0.0.0.0":
        valid = {i["ip"] for i in host_interfaces()}
        if bind not in valid:
            ipaddress.ip_address(bind)  # raises ValueError if not a valid IP
    return port, (bind or "0.0.0.0")


# ---- public API (used by REST + MCP) --------------------------------------
def status(port):
    u = unit(port)
    active = sh(["systemctl", "is-active", u]).stdout.strip()
    props = sh(["systemctl", "show", u, "-p",
                "MainPID,SubState,ExecMainStartTimestamp,ActiveEnterTimestamp"]).stdout
    d = dict(x.split("=", 1) for x in props.splitlines() if "=" in x)
    pid = d.get("MainPID", "0")
    inst = read_instance(port) or {"port": int(port), "bind": "0.0.0.0"}
    peers = connected_clients(port)
    return {
        **inst,
        "unit": u,
        "active": active,
        "running": active == "active",
        "substate": d.get("SubState", ""),
        "pid": int(pid) if pid.isdigit() else 0,
        "started": d.get("ExecMainStartTimestamp", "") or d.get("ActiveEnterTimestamp", ""),
        "listening": port_listening(port),
        "clients": peers,
        "client_count": len(peers),
    }


def list_servers():
    return [status(p) for p in list_ports()]


def create_server(port, bind="0.0.0.0"):
    port, bind = _validate(port, bind)
    if read_instance(port) is not None:
        raise ValueError("a server on port %d already exists" % port)
    _write_instance(port, bind)
    r = systemctl(port, "enable", "--now")
    time.sleep(0.8)
    st = status(port)
    st["ok"] = r.returncode == 0
    if r.returncode != 0:
        st["stderr"] = r.stderr.strip()
    return st


def next_free_ports(start, count):
    """`count` ports from `start` upward, skipping ports that already have an
    instance."""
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


def delete_server(port):
    if read_instance(port) is None:
        raise ValueError("no server on port %d" % int(port))
    r = systemctl(port, "disable", "--now")
    try:
        os.remove(_env_path(port))
    except FileNotFoundError:
        pass
    return {"ok": r.returncode == 0, "port": int(port), "deleted": True,
            "stderr": r.stderr.strip()}


def server_action(port, action):
    if action not in ("start", "stop", "restart"):
        raise ValueError("action must be start|stop|restart")
    if read_instance(port) is None:
        raise ValueError("no server on port %d" % int(port))
    r = systemctl(port, action)
    time.sleep(0.7)
    return {"ok": r.returncode == 0, "port": int(port), "action": action,
            "active": sh(["systemctl", "is-active", unit(port)]).stdout.strip(),
            "stderr": r.stderr.strip()}


def disconnect(port, peer=None):
    if read_instance(port) is None:
        raise ValueError("no server on port %d" % int(port))
    if not peer:
        r = systemctl(port, "restart")           # drop all cleanly
        time.sleep(0.7)
        return {"ok": r.returncode == 0, "port": int(port), "method": "restart", "closed": "all"}
    ip = _peer_host(peer)
    ipaddress.ip_address(ip)                      # raises if bad
    r = sh(["sudo", "-n", "ss", "-K", "dst", ip, "sport", "=", str(int(port))])
    if r.returncode != 0:
        return {"ok": False, "port": int(port), "method": "ss -K",
                "stderr": r.stderr.strip() or r.stdout.strip(),
                "hint": "kernel may lack socket-destroy; use disconnect-all"}
    return {"ok": True, "port": int(port), "method": "ss -K", "closed": ip}


def logs(port, lines=60):
    lines = max(1, min(int(lines), 500))
    r = sh(["sudo", "-n", "journalctl", "-u", unit(port), "-n", str(lines),
            "--no-pager", "-o", "short-iso"])
    return r.stdout or r.stderr or "(no log)"
