from fastapi.testclient import TestClient

from enterprise_assistant.main import create_app
from enterprise_assistant.settings import Settings


def test_health_and_no_unprotected_chat():
    client = TestClient(create_app(Settings(app_env="test")))
    assert client.get("/health/live").json() == {"status": "alive"}
    assert client.post("/chat", json={"question": "test"}).status_code == 404
