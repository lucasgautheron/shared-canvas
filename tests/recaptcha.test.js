const assert = require("node:assert/strict");
const {readFileSync} = require("node:fs");
const {join} = require("node:path");
const {test} = require("node:test");
const {runInNewContext} = require("node:vm");

const script = readFileSync(join(__dirname, "../static/js/recaptcha.js"), "utf8");

test("Next stays disabled until the security check supplies a token", async () => {
    const events = {};
    const status = {dataset: {siteKey: "test-key", action: "shared_canvas"}};
    const inputEvents = [];
    const input = {dispatchEvent: (event) => inputEvents.push(event.type)};
    let enabled = true;
    let ready;
    runInNewContext(script, {
        Event,
        document: {getElementById: (id) => id === "recaptcha-status" ? status : input},
        psynet: {
            trial: {onEvent: (name, callback) => { events[name] = callback; }},
            submit: {
                disable: () => { enabled = false; },
                enable: () => { enabled = true; },
            },
        },
        window: {grecaptcha: {
            ready: (callback) => { ready = callback; },
            execute: async (key, options) => {
                assert.equal(key, "test-key");
                assert.equal(options.action, "shared_canvas");
                return "verified-token";
            },
        }},
    });
    events.submitEnable();
    events.responseEnable();
    assert.equal(enabled, false);
    await ready();
    assert.equal(input.value, "verified-token");
    assert.deepEqual(inputEvents, ["input", "change"]);
    assert.equal(enabled, true);
});
