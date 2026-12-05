"""Unit tests for the process-supervisor logic in app.manage."""
import pytest

from app import manage
from tests.conftest import FakeSh


def test_peer_host_formats():
    assert manage._peer_host("10.1.1.5:443") == "10.1.1.5"
    assert manage._peer_host("[::ffff:10.1.1.5]:443") == "10.1.1.5"
    assert manage._peer_host("[2001:db8::1]:443") == "2001:db8::1"


def test_next_free_ports_skips_existing():
    manage._desired.update({5201: {"bind": "0.0.0.0", "enabled": True},
                            5202: {"bind": "0.0.0.0", "enabled": True}})
    assert manage.next_free_ports(5201, 3) == [5203, 5204, 5205]


def test_validate():
    assert manage._validate(5201, "0.0.0.0") == (5201, "0.0.0.0")
    assert manage._validate(5201, "10.1.101.153") == (5201, "10.1.101.153")
    with pytest.raises(ValueError):
        manage._validate(70000, "0.0.0.0")
    with pytest.raises(ValueError):
        manage._validate(5201, "not-an-ip")


def test_create_status_delete():
    st = manage.create_server(5201, "0.0.0.0")
    assert st["ok"] and st["running"] and st["port"] == 5201
    assert manage.list_ports() == [5201]
    assert manage.status(5201)["pid"] == 4242
    with pytest.raises(ValueError):           # duplicate
        manage.create_server(5201)
    manage.delete_server(5201)
    assert manage.list_ports() == []


def test_server_action_stop_start_restart():
    manage.create_server(5201)
    manage.server_action(5201, "stop")
    assert manage.status(5201)["running"] is False
    assert manage.read_instance(5201) is not None          # still configured
    manage.server_action(5201, "start")
    assert manage.status(5201)["running"] is True
    manage.server_action(5201, "restart")
    assert manage.status(5201)["running"] is True
    with pytest.raises(ValueError):
        manage.server_action(5201, "bogus")


def test_create_many_and_delete_all():
    manage.create_server(5201)
    res = manage.create_many(5201, 3)          # 5201 exists -> 5202,5203,5204
    assert res["created"] == [5202, 5203, 5204]
    assert manage.list_ports() == [5201, 5202, 5203, 5204]
    out = manage.delete_all()
    assert sorted(out["deleted"]) == [5201, 5202, 5203, 5204]
    assert manage.list_ports() == []


def test_create_many_count_bounds():
    with pytest.raises(ValueError):
        manage.create_many(5201, 0)
    with pytest.raises(ValueError):
        manage.create_many(5201, 999)


def test_port_listening_and_clients(monkeypatch):
    manage.create_server(5201)
    assert manage.port_listening(5201) is True
    assert manage.port_listening(5999) is False
    # inject an established client on 5201. NB: `ss ... state established`
    # omits the State column, so columns are: Recv-Q Send-Q Local Peer.
    monkeypatch.setattr(manage, "sh", lambda args, timeout=12: FakeSh(
        stdout="0 0 10.1.101.153:5201 10.1.101.24:51000"
    ) if ("established" in args) else FakeSh(stdout="LISTEN 0 0 0.0.0.0:5201 0.0.0.0:*"))
    peers = manage.connected_clients(5201)
    assert peers == ["10.1.101.24:51000"]


def test_disconnect_all_restarts():
    manage.create_server(5201)
    r = manage.disconnect(5201)                 # no peer -> drop all
    assert r["ok"] and r["method"] == "restart"
