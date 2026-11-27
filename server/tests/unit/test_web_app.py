from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from doll_server.config import Settings
from doll_server.core.conversation import Conversation
from doll_server.main import create_app
from doll_server.storage.db import Database

from .fakes import FakeLLM, FakeSTT, FakeTTS

WEB = Path(__file__).resolve().parents[2] / "src" / "doll_server" / "web"


@pytest.fixture
def client(tmp_path):
    db = Database()
    settings = Settings(doll_token="secret", parent_token="parent-secret", logs_dir=tmp_path, _env_file=None)
    yield TestClient(create_app(settings, Conversation(FakeSTT(), FakeLLM(), FakeTTS()), db))
    db.close()


def test_the_app_page_is_served_without_a_token(client):
    reply = client.get("/app/")
    assert reply.status_code == 200 and "Smart Doll" in reply.text and "app.js" in reply.text


def test_the_script_and_style_are_served(client):
    assert client.get("/app/app.js").status_code == 200 and client.get("/app/style.css").status_code == 200


def test_the_page_holds_no_secret_and_no_data(client):
    page = client.get("/app/").text + client.get("/app/app.js").text
    assert "parent-secret" not in page and "change-me" not in page


def test_the_app_loads_nothing_from_the_internet():
    for name in ("index.html", "app.js", "style.css"):
        text = (WEB / name).read_text(encoding="utf-8")
        assert "http://" not in text and "https://" not in text, name  # the server works with no internet


def test_server_text_is_never_put_in_as_html():
    script = (WEB / "app.js").read_text(encoding="utf-8")
    assert "innerHTML" not in script.replace("t.innerHTML = markup.trim()", "")  # only the fixed doll drawing and icons use it
    assert "document.write" not in script and "eval(" not in script


def test_the_pairing_call_the_page_uses_exists(client):
    assert client.post("/api/v1/pair", json={"code": "000000"}).status_code == 401
