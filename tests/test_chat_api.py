from uuid import uuid4

from fastapi.testclient import TestClient

from enterprise_assistant.chat_api import browser_result, export_csv
from enterprise_assistant.contracts import WorkflowResult
from enterprise_assistant.main import create_app
from enterprise_assistant.settings import Settings


def test_disabled_by_default():
    with TestClient(create_app(Settings(app_env="test", chat_api_enabled=False))) as client:
        assert client.post("/chat/conversations").status_code == 404


def test_enabled_chat_requires_authentication():
    with TestClient(create_app(Settings(app_env="test", chat_api_enabled=True))) as client:
        response = client.post("/chat/conversations")
        assert response.status_code == 401
        assert response.headers["cache-control"] == "no-store"


def test_csv_text_is_not_executable_formula():
    r = WorkflowResult(status="ok", answer="Data", data_columns=("=header","count"),
        data_rows=(("=1+1",3),("  +1",4),("@formula",5)))
    response = export_csv(r)
    text = response.body.decode()
    assert "'=header" in text and "'=1+1" in text and "'  +1" in text and "'@formula" in text
    assert response.headers["x-result-status"] == "ok"


def test_browser_preserves_large_integer_precision():
    r = WorkflowResult(status="ok", answer="Data", data_columns=("id", "count"),
        data_rows=((9007199254740993, 0), (-9007199254740993, 1)))
    assert browser_result(r)["data_rows"] == [["9007199254740993", 0], ["-9007199254740993", 1]]
