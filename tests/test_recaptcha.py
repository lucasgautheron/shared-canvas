import importlib
import io
import json
import sys
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import parse_qs

import pytest
from psynet.timeline import FailedValidation

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT.parent))
recaptcha = importlib.import_module(f"{ROOT.name}.recaptcha")


@pytest.fixture(autouse=True)
def config(monkeypatch):
    settings = {
        "recaptcha_site_key": "test-site-key",
        "recaptcha_secret_key": "test-private-key",
        "recaptcha_min_score": 0.6,
    }
    monkeypatch.setattr(recaptcha, "get_config", lambda: settings)
    return settings


@pytest.mark.parametrize(
    ("fields", "expected"),
    [
        ({}, True),
        ({"success": False}, False),
        ({"action": "wrong_action"}, False),
        ({"score": 0.59}, False),
        ({"score": None}, False),
    ],
)
def test_server_verifies_action_and_score(monkeypatch, fields, expected):
    def google(url, *, data, timeout):
        assert url == recaptcha.VERIFY_URL
        assert parse_qs(data.decode()) == {
            "secret": ["test-private-key"], "response": ["token"],
        }
        assert timeout == 10
        result = {"success": True, "action": recaptcha.ACTION, "score": 0.60, **fields}
        return io.BytesIO(json.dumps(result).encode())

    monkeypatch.setattr(recaptcha, "urlopen", google)
    assert recaptcha.verify_token("token") is expected


def test_missing_token_and_unavailable_service_fail_closed(monkeypatch):
    def offline(*args, **kwargs):
        raise OSError("offline")

    monkeypatch.setattr(recaptcha, "urlopen", offline)
    assert not recaptcha.verify_token("")
    assert not recaptcha.verify_token("token")


def test_only_framework_bots_can_skip_verification(monkeypatch):
    page = recaptcha.RecaptchaPage()

    class TestBot:
        pass

    monkeypatch.setattr(recaptcha, "Bot", TestBot)
    monkeypatch.setattr(recaptcha, "verify_token", lambda token: token == "verified")
    assert page.validate(SimpleNamespace(answer="psynet-bot"), participant=TestBot()) is None
    for token in ("", "psynet-bot"):
        assert isinstance(
            page.validate(SimpleNamespace(answer=token), participant=object()), FailedValidation
        )
    assert page.validate(SimpleNamespace(answer="verified"), participant=object()) is None
