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


@pytest.mark.parametrize("enabled", [False, True])
def test_tutorial_control_and_bot_share_advice_setting(enabled):
    participant = SimpleNamespace(id=1)
    control = tutorial.TutorialControl(participant, show_algorithmic_advice=enabled)
    config = control.canvas_config
    answer = control.get_bot_response(None, participant, None, None)
    assert config["show_algorithmic_advice"] is enabled
    assert config["tutorial"]["steps"] == answer["completed_steps"]
    assert ("advice" in answer["completed_steps"]) is enabled
