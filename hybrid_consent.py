"""Use AI Delegation's Cornell Human–AI Hybrid MAIN consent for Prolific."""

from pathlib import Path

from dallinger.config import get_config
from markupsafe import Markup
from psynet.consent import Consent
from psynet.modular_page import ModularPage, PushButtonControl
from psynet.page import RejectedConsentPage
from psynet.timeline import CodeBlock, Module, PageMaker, conditional

ROOT = Path(__file__).parent
CONSENT_VAR = "irb_nj6_consent"
ACCEPT = "I consent"
DECLINE = "I do not consent"


class HybridConsentPageMaker(PageMaker, Consent):
    """Mark the delayed page as consent for PsyNet's timeline checks."""


def _consent_page(coin_bonus):
    config = get_config()
    template = Markup((ROOT / "templates" / "hybrid_consent.html").read_text(encoding="utf-8"))
    content = template.format(
        wage=config.get("wage_per_hour"),
        minutes=config.get("prolific_estimated_completion_minutes"),
        payment=config.get("base_payment"),
        coin_bonus=coin_bonus,
    )
    return ModularPage(
        "consent_choice",
        content,
        PushButtonControl(
            choices=[ACCEPT, DECLINE], arrange_vertically=False, bot_response=ACCEPT
        ),
        time_estimate=60,
    )


def hybrid_consent(coin_bonus):
    """Render the study's configured pay and duration when consent is shown."""
    return Module(
        "consent_irb_nj6",
        HybridConsentPageMaker(lambda: _consent_page(coin_bonus), time_estimate=60),
        conditional(
            f"{CONSENT_VAR}_conditional",
            lambda participant: participant.answer != ACCEPT,
            RejectedConsentPage(failure_tags=["irb_nj6_consent_rejected"]),
        ),
        CodeBlock(lambda participant: participant.var.set(CONSENT_VAR, participant.answer)),
    )
