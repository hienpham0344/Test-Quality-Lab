def test_health_is_liveness_only(client):
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_api_system_info(client):
    response = client.get("/api/v1/system/info")
    assert response.status_code == 200
    payload = response.json()
    assert payload == {"name": client.app.title, "version": client.app.version}
    assert "phase" not in payload
    assert "features" not in payload
    assert "scaffold" not in payload.values()
    assert "not-implemented" not in payload.values()
