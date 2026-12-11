import importlib
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from psynet.modular_page import SurveyJSControl

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT.parent))
exit_survey = importlib.import_module(f"{ROOT.name}.exit_survey")


@pytest.mark.parametrize("mode", ["none", "collective", "individualistic"])
def test_exit_survey_questions_and_answers(mode):
    experiment = SimpleNamespace(var={"advice_mode": mode})
    page = exit_survey.exit_survey_page(experiment)
    assert page.save_answer == exit_survey.EXIT_SURVEY_LABEL
    assert isinstance(page.control, SurveyJSControl)

    feedback = {"issues": "The map flickered.", "strategy": "I followed the map."}
    expected_questions = [("issues", "comment"), ("strategy", "comment")]
    questions = page.control.design["elements"]
    if mode != "none":
        expected_questions.append(("advice_usefulness", "rating"))
        rating = questions[-1]
        assert (rating["rateMin"], rating["rateMax"]) == (1, 5)
        assert rating["minRateDescription"] == "Not useful at all"
        assert rating["maxRateDescription"] == "Very useful"
        feedback["advice_usefulness"] = 5

    assert [(question["name"], question["type"]) for question in questions] == (
        expected_questions
    )
    assert page.control.format_answer(json.dumps(feedback)) == feedback
