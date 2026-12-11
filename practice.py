"""A short, unscored solo round that demonstrates the weather sequence."""

from psynet.modular_page import Control, ModularPage

from . import game
from .tutorial import tutorial_player

PRACTICE_LABEL = "solo_weather_practice"
PRACTICE_SECONDS = 30


class PracticeControl(game.GameAssets, Control):
    external_template = "game.html"
    macro = "game_control"

    def __init__(self, participant):
        self.participant_id = int(participant.id)
        super().__init__(show_next_button=False)

    @property
    def canvas_config(self):
        player = tutorial_player(self.participant_id)
        return {
            "mode": "practice",
            "experiment_condition": "asocial",
            "show_other_drivers": False,
            "participant_id": self.participant_id,
            "initial_player": player,
            "canvas_size": game.CANVAS_SIZE,
            "canvas_width": game.CANVAS_RENDER_WIDTH,
            "canvas_height": game.CANVAS_RENDER_HEIGHT,
            "trial_seconds": PRACTICE_SECONDS,
            "player_radius": game.PLAYER_RADIUS,
            "max_player_speed": 4,
            "speed_limit_mph": game.PLAYER_SPEED_LIMIT_MPH,
            "coin_bonus": game.COIN_BONUS,
            "practice_weather": {
                "landing_zone_ms": 4_000,
                "tornado_warning_ms": 11_000,
                "tornado_ms": 19_000,
                "bearing_degrees": 60,
                "distance": 22,
                "zone_half_width": 8,
                "reward_radius": 5,
            },
        }

    def get_bot_response(self, experiment, bot, page, prompt):
        return {"completed_practice": True, "collected_airdrop": False}


def practice_page(participant):
    return ModularPage(
        PRACTICE_LABEL,
        "",
        PracticeControl(participant),
        save_answer=PRACTICE_LABEL,
        time_estimate=PRACTICE_SECONDS,
        session_id=PRACTICE_LABEL,
        requires_full_page_reload=True,
    )
