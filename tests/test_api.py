"""API tests via FastAPI TestClient (manage is mocked by conftest)."""


def test_servers_crud(client):
    assert client.get("/api/servers").json() == []

    r = client.post("/api/servers", json={"port": 5201, "bind": "0.0.0.0"})
    assert r.status_code == 201
    assert r.json()["port"] == 5201 and r.json()["running"] is True

    assert len(client.get("/api/servers").json()) == 1
    assert client.get("/api/servers/5201").status_code == 200
    assert client.get("/api/servers/5999").status_code == 404

    # duplicate -> 400
    assert client.post("/api/servers", json={"port": 5201}).status_code == 400

    assert client.delete("/api/servers/5201").json()["deleted"] is True
    assert client.get("/api/servers").json() == []


def test_bulk_and_undeploy_all(client):
    r = client.post("/api/servers/bulk", json={"start_port": 5201, "count": 3})
    assert r.json()["created"] == [5201, 5202, 5203]
    assert len(client.get("/api/servers").json()) == 3

    r = client.delete("/api/servers")
    assert sorted(r.json()["deleted"]) == [5201, 5202, 5203]
    assert client.get("/api/servers").json() == []


def test_action_validation(client):
    client.post("/api/servers", json={"port": 5201})
    assert client.post("/api/servers/5201/action", json={"action": "restart"}).json()["ok"] is True
    assert client.post("/api/servers/5201/action", json={"action": "bogus"}).status_code == 400


def test_connections_and_disconnect(client):
    client.post("/api/servers", json={"port": 5201})
    c = client.get("/api/servers/5201/connections").json()
    assert c["port"] == 5201 and c["client_count"] == 0
    assert client.post("/api/servers/5201/disconnect", json={}).json()["ok"] is True


def test_port_range_validation(client):
    assert client.post("/api/servers", json={"port": 70000}).status_code == 422  # pydantic ge/le
    assert client.post("/api/servers/bulk", json={"start_port": 5201, "count": 999}).status_code == 422


def test_system_endpoints(client):
    ifaces = client.get("/api/interfaces").json()["interfaces"]
    assert any(i["ip"] == "0.0.0.0" for i in ifaces)
    h = client.get("/api/health").json()
    assert h["ok"] is True
