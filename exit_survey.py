"""Post-game questionnaire for all conditions."""

from psynet.modular_page import ModularPage, SurveyJSControl

from . import policy_advice

EXIT_SURVEY_LABEL = "exit_survey"
EXIT_SURVEY_SECONDS = 60


def exit_survey_page(experiment):
    questions = [
        {
            "type": "comment",
            "name": "issues",
            "title": "Report any issue with the instructions or any technical bug.",
        },
        {
            "type": "comment",
            "name": "strategy",
            "title": "Please describe your strategy during the game.",
        },
    ]
    bot_answer = {"strategy": "I drove toward likely landing zones."}
    if policy_advice.configured_mode(experiment.var) != "none":
        questions.append(
            {
                "type": "rating",
                "name": "advice_usefulness",
                "title": "Please rate how useful the direction suggestion was:",
                "rateMin": 1,
                "rateMax": 5,
                "minRateDescription": "Not useful at all",
                "maxRateDescription": "Very useful",
            }
        )
        bot_answer["advice_usefulness"] = 4

    return ModularPage(
        EXIT_SURVEY_LABEL,
        "Exit survey",
        SurveyJSControl({"elements": questions}, bot_response=bot_answer),
        save_answer=EXIT_SURVEY_LABEL,
        time_estimate=EXIT_SURVEY_SECONDS,
    )
