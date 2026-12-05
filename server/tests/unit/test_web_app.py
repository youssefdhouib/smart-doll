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


def test_nothing_hides_the_go_navigation():
    import re

    script = (WEB / "app.js").read_text(encoding="utf-8")
    assert "function go(" in script
    assert not re.search(r"\b(const|let|var)\s+go\b", script)  # a local "go" broke pairing: the phone paired, then crashed


def test_the_pairing_call_the_page_uses_exists(client):
    assert client.post("/api/v1/pair", json={"code": "000000"}).status_code == 401


# ---- installable app ---------------------------------------------------------------------------------


def test_the_manifest_is_valid_and_points_at_files_that_exist():
    import json

    manifest = json.loads((WEB / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["display"] == "standalone" and manifest["name"] and manifest["start_url"]
    sizes = {icon["sizes"] for icon in manifest["icons"]}
    assert {"192x192", "512x512"} <= sizes  # the two sizes a browser asks for before offering "Install"
    for icon in manifest["icons"]:
        data = (WEB / icon["src"]).read_bytes()
        if icon["type"] == "image/svg+xml":
            assert data.startswith(b"<svg")
        else:
            assert icon["type"] == "image/png" and data[:8] == b"\x89PNG\r\n\x1a\n"
    assert any(i["purpose"] == "maskable" for i in manifest["icons"])  # Android crops it into its own shape


def test_every_file_the_offline_copy_keeps_exists():
    import re

    shell = re.search(r"const SHELL = \[(.*?)\];", (WEB / "sw.js").read_text(encoding="utf-8")).group(1)
    for name in re.findall(r'"([^"]+)"', shell):
        assert name == "./" or (WEB / name).is_file(), name  # one missing file and the browser keeps no offline copy


def test_the_icons_are_the_size_they_claim():
    import struct

    for size in (192, 512):
        header = (WEB / f"icon-{size}.png").read_bytes()[16:24]
        assert struct.unpack(">II", header) == (size, size)


def test_the_page_links_the_manifest_and_the_service_worker_is_served(client):
    assert 'rel="manifest"' in client.get("/app/").text
    assert client.get("/app/manifest.json").status_code == 200 and client.get("/app/sw.js").status_code == 200


def test_the_service_worker_never_keeps_api_answers():
    script = (WEB / "sw.js").read_text(encoding="utf-8")
    assert 'startsWith("/app/")' in script and "/api" not in script  # the parent's data is never stored on the phone by the worker
