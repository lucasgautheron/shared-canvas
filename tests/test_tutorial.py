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
        "airplane_sighting" if condition == "asocial" else "other_car"
    )
    assert tutorial.tutorial_steps(condition, show_algorithmic_advice=True) == [
        *baseline,
        "advice",
    ]


def test_tutorial_teaches_landing_zones_before_sightings():
    assert tutorial.tutorial_steps("asocial", show_algorithmic_advice=False) == [
        "movement",
        "overview_map",
        "airdrop",
        "landing_zone_medium",
        "landing_zone_high",
        "airplane_sighting",
    ]


@pytest.mark.parametrize("mode", ["none", "collective", "individualistic"])
@pytest.mark.parametrize("bot_count", [0, 2])
@pytest.mark.parametrize("replay_count", [0, 3])
def test_tutorial_control_and_bot_share_steps(monkeypatch, mode, bot_count, replay_count):
    monkeypatch.setattr(tutorial.game, "EXPERIMENT_CONDITION", "social")
    monkeypatch.setattr(tutorial.game, "GROUP_SIZE", 1)
    monkeypatch.setattr(tutorial.game, "REPLAY_TRACK_COUNT", replay_count)
    participant = SimpleNamespace(id=1)
    experiment = SimpleNamespace(var={"advice_mode": mode, "bot_count": bot_count})
    page = tutorial.tutorial_page(experiment, participant)
    control = page.control
    enabled = mode != "none"
    config = control.canvas_config
    answer = control.get_bot_response(None, participant, None, None)
    assert config["show_algorithmic_advice"] is enabled
    assert config["tutorial"]["steps"] == answer["completed_steps"]
    assert ("advice" in answer["completed_steps"]) is enabled
    expected_tail = ["other_car"] if replay_count else []
    if bot_count:
        expected_tail.append("autonomous_car")
    if enabled:
        expected_tail.append("advice")
    assert answer["completed_steps"][6:] == expected_tail
    assert set(answer["step_elapsed_ms"]) == set(answer["completed_steps"])
    assert config["show_other_drivers"] is bool(replay_count or bot_count)


@pytest.mark.parametrize("mode", [None, "legacy", "unknown"])
def test_invalid_mode_is_rejected(mode):
    with pytest.raises(ValueError, match="Unknown advice mode"):
        tutorial.policy_advice.configured_mode({"advice_mode": mode})
