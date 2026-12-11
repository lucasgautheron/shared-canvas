"""reCAPTCHA v3 security check adapted from AI Delegation."""

import json
import re
from urllib.parse import urlencode
from urllib.request import urlopen

from dallinger.config import get_config
from markupsafe import Markup
from psynet.bot import Bot
from psynet.modular_page import ModularPage, TextControl
from psynet.timeline import FailedValidation, PageMaker
from psynet.utils import get_logger

ACTION = "shared_canvas"
VERIFY_URL = "https://www.google.com/recaptcha/api/siteverify"
DEFAULT_MIN_SCORE = 0.5
logger = get_logger()


def register_parameters(config):
    config.register("recaptcha_site_key", str)
    config.register("recaptcha_secret_key", str, sensitive=True)
    config.register("recaptcha_min_score", float)


def verify_token(token):
    """Verify a browser token server-side; never trust a score from the browser."""
    config = get_config()
    secret = config.get("recaptcha_secret_key", "")
    if not secret or not isinstance(token, str) or not token.strip():
        return False
    data = urlencode({"secret": secret, "response": token}).encode()
    try:
        with urlopen(VERIFY_URL, data=data, timeout=10) as response:
            result = json.load(response)
    except (OSError, ValueError):
        logger.warning("reCAPTCHA verification service did not return a usable response")
        return False
    if not isinstance(result, dict):
        return False
    score = result.get("score")
    threshold = config.get("recaptcha_min_score", DEFAULT_MIN_SCORE)
    return (
        result.get("success") is True
        and result.get("action") == ACTION
        and type(score) in (float, int)
        and 0 <= threshold <= score <= 1
    )


class RecaptchaPage(ModularPage):
    def __init__(self):
        key = get_config().get("recaptcha_site_key", "")
        if not re.fullmatch(r"[A-Za-z0-9_-]+", key):
            raise RuntimeError("Configure a valid recaptcha_site_key before enabling reCAPTCHA")
        super().__init__(
            "recaptcha_v3",
            Markup("""
                <h2>Security Check</h2>
                <p>We are checking that your browser can access the experiment normally.
                   This should only take a moment.</p>
                <p id="recaptcha-status" role="status" data-site-key="{}" data-action="{}">
                    Preparing security check…
                </p>
                <style>#text-input {{ display: none; }}</style>
                <script async src="https://www.google.com/recaptcha/api.js?render={}"></script>
                <script src="/static/js/recaptcha.js"></script>
            """).format(key, ACTION, key),
            TextControl(one_line=True, bot_response="psynet-bot"),
            time_estimate=5,
            # Google's script and badge need a fresh document for this check.
            requires_full_page_reload=True,
        )

    def validate(self, response, **kwargs):
        if isinstance(kwargs.get("participant"), Bot):
            return None
        if not response.answer:
            return FailedValidation(
                "The security check is still running. Wait until it completes, then click Next."
            )
        if not verify_token(response.answer):
            return FailedValidation(
                "The browser security check did not pass. Please refresh the page and try again."
            )
        return None


def recaptcha_page():
    return PageMaker(RecaptchaPage, time_estimate=5, label="recaptcha")
