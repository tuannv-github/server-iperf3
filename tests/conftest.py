"""Test fixtures: isolate app.manage from the real host.

No real iperf3 is spawned, no systemctl/ss/ip is run — _spawn/_kill and the
shell helper are faked, state goes to a tmp dir, and the supervisor thread is
disabled. So the suite is fast and runs anywhere (no container needed).
"""
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from app import manage  # noqa: E402


class FakeProc:
    def __init__(self, pid=4242):
        self.pid = pid
        self.alive = True

    def poll(self):
        return None if self.alive else 0


class FakeSh:
    def __init__(self, returncode=0, stdout="", stderr=""):
        self.returncode = returncode
        self.stdout = stdout
        self.stderr = stderr


@pytest.fixture(autouse=True)
def isolate(tmp_path, monkeypatch):
    monkeypatch.setattr(manage, "DATA_DIR", str(tmp_path))
    monkeypatch.setattr(manage, "STATE_FILE", str(tmp_path / "servers.json"))
    monkeypatch.setattr(manage, "LOG_DIR", str(tmp_path / "logs"))
    manage._desired.clear()
    manage._procs.clear()
    manage._logfiles.clear()

    monkeypatch.setattr(manage, "_spawn", lambda port: manage._procs.__setitem__(port, FakeProc()))
    monkeypatch.setattr(manage, "_kill", lambda port: manage._procs.pop(port, None))
    monkeypatch.setattr(manage, "start_supervisor", lambda: None)
    monkeypatch.setattr(manage.time, "sleep", lambda *a, **k: None)

    def fake_sh(args, timeout=12):
        a = list(args)
        if a[:2] == ["ss", "-ltnH"]:
            return FakeSh(stdout="\n".join(
                "LISTEN 0 0 0.0.0.0:%d 0.0.0.0:*" % p for p in manage._procs))
        if a[:1] == ["ss"] and "established" in a:
            return FakeSh(stdout="")                 # no clients by default
        if a[:3] == ["ip", "-o", "-4"]:
            return FakeSh(stdout="2: enp4s0    inet 10.1.101.153/24 scope global enp4s0")
        if a and a[0].endswith("iperf3"):
            return FakeSh(stdout="iperf 3.9 (cJSON 1.7.13)")
        return FakeSh()

    monkeypatch.setattr(manage, "sh", fake_sh)
    yield


@pytest.fixture
def client(monkeypatch):
    from fastapi.testclient import TestClient
    from app.main import app
    with TestClient(app) as c:
        yield c
