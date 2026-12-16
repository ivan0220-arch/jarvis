from fastapi.testclient import TestClient

from jarvis.gateway.api import server


def test_system_stats_endpoint(monkeypatch):
    monkeypatch.setenv("JARVIS_AUTH_DISABLED", "1")

    monkeypatch.setattr(server.system_info, "get_os", lambda: "Windows")
    monkeypatch.setattr(server.system_info, "get_os_version", lambda: "10.0")
    monkeypatch.setattr(server.system_info, "get_machine", lambda: "AMD64")
    monkeypatch.setattr(server.system_info, "get_processor", lambda: "Test CPU")
    monkeypatch.setattr(server.system_info, "get_username", lambda: "TestUser")
    monkeypatch.setattr(server.system_info, "get_cpu_usage", lambda: 12.5)
    monkeypatch.setattr(server.system_info, "get_ram_total", lambda: 16.0)
    monkeypatch.setattr(server.system_info, "get_ram_available", lambda: 8.0)
    monkeypatch.setattr(server.system_info, "get_ram_usage", lambda: 50.0)
    monkeypatch.setattr(server.system_info, "get_disk_info", lambda: "Test disk")

    with TestClient(server.app) as client:
        response = client.get("/api/system/stats")

    assert response.status_code == 200

    data = response.json()

    assert data["os"] == "Windows"
    assert data["cpu_usage_percent"] == 12.5
    assert data["ram_total_gb"] == 16.0
    assert data["ram_available_gb"] == 8.0
    assert data["ram_usage_percent"] == 50.0
    assert data["disk_info"] == "Test disk"
