import importlib
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT.parent))
tutorial = importlib.import_module(f"{ROOT.name}.tutorial")


@pytest.mark.parametrize("condition", ["asocial", "social", "live"])
def test_advice_practice_is_optional_and_last(condition):
    baseline = tutorial.tutorial_steps(condition, show_algorithmic_advice=False)
    assert baseline[-1] == (
        "landing_zone_high" if condition == "asocial" else "other_car"
    )
    assert tutorial.tutorial_steps(condition, show_algorithmic_advice=True) == [
        *baseline,
        "advice",
    ]


@pytest.mark.parametrize("mode", ["none", "collective", "individualistic"])
def test_tutorial_control_and_bot_share_advice_setting(mode):
    participant = SimpleNamespace(id=1)
    experiment = SimpleNamespace(var={"advice_mode": mode})
    page = tutorial.tutorial_page(experiment, participant)
    control = page.control
    enabled = mode != "none"
    config = control.canvas_config
    answer = control.get_bot_response(None, participant, None, None)
    assert config["show_algorithmic_advice"] is enabled
    assert config["tutorial"]["steps"] == answer["completed_steps"]
    assert ("advice" in answer["completed_steps"]) is enabled


@pytest.mark.parametrize("mode", [None, "legacy", "unknown"])
def test_invalid_mode_is_rejected(mode):
    with pytest.raises(ValueError, match="Unknown advice mode"):
        tutorial.policy_advice.configured_mode({"advice_mode": mode})
