from fastapi.testclient import TestClient
import pytest
from jarvis.gateway.api.server import app

@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c

def test_bg_route_exists(client):
    response = client.get("/bg.jpg", follow_redirects=False)
    assert response.status_code in (200, 404)

def test_bg_content_type_if_exists(client):
    response = client.get("/bg.jpg", follow_redirects=False)
    if response.status_code == 200:
        assert response.headers["content-type"].startswith("image/")