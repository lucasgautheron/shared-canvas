// The token is sent through PsyNet's TextControl on Next, as in AI Delegation.
(() => {
    let tokenReady = false;
    let started = false;
    let attempts = 0;

    function runCheck() {
        const status = document.getElementById("recaptcha-status");
        const input = document.getElementById("text-input");
        if (!status || !input || !window.grecaptcha?.ready) {
            if (++attempts < 100) {
                setTimeout(runCheck, 100);
            } else if (status) {
                status.textContent = "Could not load Google reCAPTCHA. Check your connection or ad blocker, then refresh.";
            }
            return;
        }
        status.textContent = "Running security check…";
        const {siteKey, action} = status.dataset;
        window.grecaptcha.ready(async () => {
            try {
                input.value = await window.grecaptcha.execute(siteKey, {action});
                input.dispatchEvent(new Event("input", {bubbles: true}));
                input.dispatchEvent(new Event("change", {bubbles: true}));
                tokenReady = true;
                status.textContent = "Security check complete. You may continue.";
                psynet.submit.enable();
            } catch {
                status.textContent = "Security check failed to run. Please refresh or contact the researcher.";
            }
        });
    }

    psynet.trial.onEvent("submitEnable", () => {
        if (!tokenReady) psynet.submit.disable();
    });
    psynet.trial.onEvent("responseEnable", () => {
        if (started) return;
        started = true;
        runCheck();
    });
})();
