import shutil
import subprocess
import sys
from contextlib import contextmanager

import pytest

from scripts import deploy_prolific as deploy


@pytest.fixture
def snapshot_with_pending_files(monkeypatch):
    snapshot = deploy.snapshot

    @contextmanager
    def stage_pending_files(source, ref):
        with snapshot(source, ref) as commit:
            for path in (
                "experiment.py", "game.py", "hybrid_consent.py", "templates/hybrid_consent.html",
                "recaptcha.py", "static/js/recaptcha.js",
            ):
                shutil.copyfile(deploy.ROOT / path, source / path)
            yield commit

    monkeypatch.setattr(deploy, "snapshot", stage_pending_files)


@pytest.mark.parametrize("count", ["0", "6"])
def test_recruitment_requires_whole_groups(count):
    with pytest.raises(SystemExit) as exc:
        deploy.parse_args(["--participants", count])
    assert exc.value.code == 2


def test_missing_consent_ref_cannot_deploy(tmp_path):
    with pytest.raises(ValueError, match=r"missing hybrid_consent\.py"):
        deploy.stage_study(tmp_path, deploy.parse_args(["--participants", "8"]))


@pytest.mark.usefixtures("snapshot_with_pending_files")
def test_dry_run_does_not_invoke_psynet(monkeypatch, capsys):
    def unexpected_deployment(*args):
        pytest.fail("A dry run must not prepare a deployment environment")

    monkeypatch.setattr(deploy, "deploy_environment", unexpected_deployment)
    deploy.main(["--participants", "8"])
    output = capsys.readouterr().out
    assert "20 minutes, $4.00 base pay" in output
    assert "no Prolific study created" in output


@pytest.mark.usefixtures("snapshot_with_pending_files")
def test_staged_settings_reach_native_prolific_draft(tmp_path, monkeypatch):
    original = tmp_path / "original-home"
    original.mkdir()
    (original / ".dallingerconfig").write_text(
        "[Parameters]\n"
        "prolific_api_token = fake-for-test\n"
        "prolific_project = test-project\n"
        "prolific_workspace = test-workspace\n"
        "recaptcha_site_key = example-site-key\n"
        "recaptcha_secret_key = private-test-key\n"
        "openrouter_api_key = ignored-by-this-script\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("HOME", str(original))
    monkeypatch.setenv("publish_experiment", "true")
    monkeypatch.setenv("prolific_recruitment_config", '{"filters": []}')
    args = deploy.parse_args(["--participants", "8", "--minutes", "23"])
    source = tmp_path / "experiment"
    with deploy.snapshot(source, "HEAD"):
        config = deploy.stage_study(source, args)
        env = deploy.deploy_environment(tmp_path / "private-home", config)
        assert not (source / ".dallingerconfig").exists()
        assert set(p.name for p in (source / "data").iterdir()) == {".gitignore"}
        subprocess.run(
            [sys.executable, "-c", NATIVE_DRAFT_CHECK],
            cwd=source, env=env, check=True,
        )


NATIVE_DRAFT_CHECK = """
import uuid
from types import SimpleNamespace

from dallinger.config import get_config
from dallinger.experiment import load
from dallinger.prolific import ProlificService
from psynet.page import RejectedConsentPage
from psynet.recruiters import ProlificRecruiter
from psynet.timeline import StartSwitch

exp = load()
config = get_config(load=True)
from dallinger_experiment.experiment import ENABLE_TUTORIAL_AND_PRACTICE
from dallinger_experiment.game import GroupCanvasGame
from dallinger_experiment.hybrid_consent import HybridConsentPageMaker

consent_maker, = exp.timeline.consents
assert isinstance(consent_maker, HybridConsentPageMaker)
consent = consent_maker.function()
assert "Human-AI Hybrid Societies" in consent.prompt.text
assert "<strong>23</strong>" in consent.prompt.text
assert "<strong>4.60</strong>" in consent.prompt.text
assert "$12.00 per hour" in consent.prompt.text
assert "$0.10 bonus" in consent.prompt.text
assert consent.control.choices == ["I consent", "I do not consent"]

assert config.is_sensitive("recaptcha_secret_key")
main = exp.timeline.elts["main"]
captcha_maker = next(elt for elt in main if getattr(elt, "label", None) == "recaptcha")
assert main.index(consent_maker) < main.index(captcha_maker)
captcha = captcha_maker.function()
assert captcha.requires_full_page_reload
assert "example-site-key" in captcha.prompt.text
assert "private-test-key" not in captcha.prompt.text

module = exp.timeline.get_module("consent_irb_nj6")
decision = next(elt for elt in module.elts if isinstance(elt, StartSwitch))
assert any(isinstance(elt, RejectedConsentPage) for elt in module.elts)
for answer in ("I consent", "I do not consent", None, "skip"):
    participant = SimpleNamespace(
        answer=answer, module_state=None, append_branch_log=lambda entry: None
    )
    assert decision.get_target(exp, participant).name is (answer != "I consent")

assert exp.variables_initial_values["experiment_condition"] == "live"
assert exp.variables_initial_values["group_size"] == 4
grouper = exp.lobby_grouper
assert grouper.initial_group_size == grouper.batch_size == GroupCanvasGame.max_players == 4
assert grouper.quorum == grouper.start_short_with == GroupCanvasGame.min_players == 3
assert 0 < grouper.start_short_after < grouper.max_wait_time
assert exp.variables_initial_values["bot_count"] == 0
assert ENABLE_TUTORIAL_AND_PRACTICE is True
assert config.get("auto_recruit") is False
assert config.get("base_payment") == 4.60
assert config.get("initial_recruitment_size") == 8
ProlificRecruiter.check_screen_out_config(config)
config.set("id", str(uuid.uuid4()))
config.set("mode", "live")

requests = []
service = ProlificService("fake-for-test", "v1", "test")
service._translate_workspace = lambda workspace: "workspace-id"
service._translate_project_name = lambda workspace, project: "project-id"

def record_request(**request):
    requests.append(request)
    return {"id": "test-draft", "external_study_url": request["json"]["external_study_url"]}

service._req = record_request
recruiter = ProlificRecruiter.__new__(ProlificRecruiter)
recruiter.config = config
recruiter.study_domain = "experiment.example"
recruiter.ad_url = "https://experiment.example/ad?recruiter=prolific"
recruiter.prolificservice = service
study_ids = {}
recruiter.store = SimpleNamespace(get=study_ids.get, set=study_ids.__setitem__)
recruiter.open_recruitment(config.get("initial_recruitment_size"))
assert recruiter.current_study_id == "test-draft"
assert len(requests) == 1, requests
request = requests[0]
assert (request["method"], request["endpoint"]) == ("POST", "/studies/")
payload = request["json"]
assert payload["status"] == "UNPUBLISHED"
assert payload["is_custom_screening"] is False
assert payload["filters"] == [
    {"filter_id": "current-country-of-residence", "selected_values": ["1"]},
    {"filter_id": "first-language", "selected_values": ["18"]},
]
assert payload["total_available_places"] == 8
assert payload["estimated_completion_time"] == 23
assert payload["reward"] == 460
"""
