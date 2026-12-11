const { expect, test } = require("@playwright/test");

const adUrl =
  process.env.PSYNET_AD_URL ||
  "http://127.0.0.1:5000/ad?generate_tokens=true&recruiter=hotair";
const runRoundTests = process.env.SHARED_CANVAS_E2E === "1";
const condition = process.env.SHARED_CANVAS_CONDITION || "social";
const botCount = Number(process.env.SHARED_CANVAS_E2E_BOT_COUNT || 0);
const humanCount = Number(process.env.SHARED_CANVAS_E2E_HUMAN_COUNT ??
  { asocial: 1, social: 17, live: 2 }[condition]);
const liveSeats = condition === "live" ? humanCount : 1;
const replayCount = condition === "social" ? humanCount - 1 : 0;
const viewport = { width: 1280, height: 720 };
const tutorialReadTimeout = 15_000;

async function assertPageLayout(page, label, selectors = ["#tutorial-panel", "#game-canvas"]) {
  await page.mouse.move(0, 0).catch(() => {});
  const violations = await page.evaluate(async (visibleSelectors) => {
    if (window.psynetLayout?.check) {
      return await window.psynetLayout.check();
    }
    const output = [];
    if (document.documentElement.scrollWidth > document.documentElement.clientWidth) {
      output.push("horizontal page overflow");
    }
    for (const selector of visibleSelectors) {
      const element = document.querySelector(selector);
      const rect = element?.getBoundingClientRect();
      if (!rect || rect.width <= 0 || rect.height <= 0) {
        output.push(`${selector} is not visible`);
      }
    }
    return output;
  }, selectors);
  expect(violations, label).toEqual([]);
}

async function enterTutorial(page) {
  await page.goto(adUrl);
  const beginButton = page.locator("#begin-button:visible");
  const consentButton = page.locator("#consent:visible");
  const intro = page.getByRole("heading", { name: "Airdrop collection game" });
  const panel = page.locator("#tutorial-panel");
  const afterGateway = consentButton.or(intro).or(panel);
  await expect(beginButton.or(afterGateway).first()).toBeVisible({ timeout: 60_000 });
  if (await beginButton.isVisible()) {
    await beginButton.click();
    await expect(afterGateway.first()).toBeVisible({ timeout: 60_000 });
  }
  if (await consentButton.isVisible()) {
    await consentButton.click();
    await expect(intro.or(panel).first()).toBeVisible({ timeout: 60_000 });
  }
  if (await intro.isVisible()) {
    await page.locator("#next-button").click({ timeout: 20_000 });
  }
  await expect(panel).toHaveAttribute("data-step", "movement", { timeout: 60_000 });
  return panel;
}

async function driveTutorial(page, expectedCondition) {
  const panel = await enterTutorial(page);
  if (expectedCondition) {
    await expect(panel).toHaveAttribute("data-condition", expectedCondition);
  }
  const canvas = page.locator("#game-canvas");
  const overview = page.locator("#overview-map");
  const timer = page.locator("#tutorial-timer");
  const action = page.locator("#tutorial-action");
  const statusBar = page.locator("#game-status-bar");
  const speedGauge = page.locator("#speed-gauge");
  const bonusDisplay = page.locator("#bonus-display");
  const gameCountdown = page.locator("#game-countdown");
  const airdropLegend = page.locator("#airdrop-legend");
  const sightingLegend = page.locator("#sighting-legend");
  const landingZoneLegend = page.locator("#landing-zone-legend");
  const highZoneLegend = page.locator("#high-zone-legend");
  const participantLegend = page.locator("#participant-legend");
  const otherDriversLegend = page.locator("#other-drivers-legend");
  const adviceCompass = page.locator("#advice-compass");
  const adviceEnabled = (await adviceCompass.count()) > 0;

  const toolbarSlots = () => statusBar.evaluate(bar => {
    const origin = bar.getBoundingClientRect();
    return [...bar.querySelectorAll(".bonus-pill, .game-countdown, .legend-group, .legend-item")]
      .map(slot => {
        const { x, y, width, height } = slot.getBoundingClientRect();
        return [x - origin.x, y - origin.y, width, height].map(Math.round);
      });
  });

  await assertPageLayout(page, "guided tutorial");
  await expect(overview).toBeHidden();
  await expect(statusBar).toBeVisible();
  await expect(speedGauge).toBeVisible();
  await expect(speedGauge).toHaveAttribute("aria-valuenow", "0");
  await expect(bonusDisplay).toBeHidden();
  await expect(gameCountdown).toBeHidden();
  await expect(airdropLegend).toBeHidden();
  await expect(participantLegend).toBeHidden();
  await expect(adviceCompass).toBeHidden();
  const initialSlots = await toolbarSlots();
  expect(initialSlots.every(([, , width, height]) => width > 0 && height > 0)).toBe(true);
  const [landingSlot, sightingSlot] = await Promise.all([
    landingZoneLegend.evaluate(slot => slot.getBoundingClientRect().right),
    sightingLegend.evaluate(slot => slot.getBoundingClientRect().left),
  ]);
  expect(landingSlot).toBeLessThanOrEqual(sightingSlot);
  await expect(canvas).toHaveAttribute("data-tutorial-arrow-visible", "true");
  await expect(canvas).toHaveAttribute("data-tutorial-frozen", "true");
  await expect(timer).toHaveText(/^\d+s$/);
  await expect(action).toBeHidden();

  await canvas.click();
  await expect(canvas).toHaveAttribute("data-tutorial-frozen", "false", {
    timeout: tutorialReadTimeout,
  });
  await expect(action).toBeVisible();
  await expect(action).toContainText("drive away from your starting point");
  await expect(panel).not.toContainText("drive away from your starting point");
  await page.keyboard.down("ArrowUp");
  await expect.poll(async () =>
    Number(await speedGauge.getAttribute("aria-valuenow"))
  ).toBeGreaterThan(0);
  await expect(panel).toHaveAttribute("data-step", "overview_map", {
    timeout: 8_000,
  });
  await page.keyboard.up("ArrowUp");
  await expect(canvas).toHaveAttribute("data-tutorial-frozen", "true");
  await expect(action).toBeHidden();
  await expect(canvas).toHaveAttribute("data-tutorial-focus", "overview_map");
  await expect(overview).toBeVisible();
  await expect(gameCountdown).toBeHidden();
  await expect(participantLegend.getByText("You", { exact: true })).toBeVisible();
  await expect(otherDriversLegend).toBeHidden();

  await expect(canvas).toHaveAttribute("data-tutorial-frozen", "false", {
    timeout: tutorialReadTimeout,
  });
  await expect(panel).toHaveAttribute("data-step", "airdrop", {
    timeout: 6_000,
  });
  await expect(statusBar).toBeVisible();
  await expect(bonusDisplay).toBeVisible();
  await expect(airdropLegend).toBeVisible();
  await expect(sightingLegend).toBeHidden();
  await expect(landingZoneLegend).toBeHidden();
  await expect(overview).toHaveAttribute("data-active-airdrop-pulse-count", "1");
  await expect(overview).toHaveAttribute("data-tutorial-arrow-count", "1");
  await expect(canvas).toHaveAttribute("data-tutorial-frozen", "false", {
    timeout: tutorialReadTimeout,
  });
  await page.keyboard.down("ArrowUp");
  await expect(panel).toHaveAttribute("data-step", "landing_zone_medium", {
    timeout: 15_000,
  });
  await page.keyboard.up("ArrowUp");
  await expect(page.locator("#coin-bonus")).toHaveText("0.10", {
    timeout: 6_000,
  });
  await expect(landingZoneLegend).toBeVisible();
  await expect(highZoneLegend).toBeHidden();
  await expect(sightingLegend).toBeHidden();
  expect(await toolbarSlots()).toEqual(initialSlots);
  await expect(overview).toHaveAttribute("data-tutorial-arrow-count", "1");
  await expect(canvas).toHaveAttribute("data-visible-zone-mesh-count", "1");
  await expect(canvas).toHaveAttribute("data-tutorial-frozen", "false", {
    timeout: tutorialReadTimeout,
  });
  await page.keyboard.down("ArrowUp");

  await expect(panel).toHaveAttribute("data-step", "landing_zone_high", {
    timeout: 15_000,
  });
  await page.keyboard.up("ArrowUp");
  await expect(highZoneLegend).toBeVisible();
  await expect(sightingLegend).toBeHidden();
  await expect(gameCountdown).toBeHidden();
  expect(await toolbarSlots()).toEqual(initialSlots);
  await expect(overview).toHaveAttribute("data-tutorial-arrow-count", "1");
  await expect(canvas).toHaveAttribute("data-visible-zone-mesh-count", "1");
  await expect(canvas).toHaveAttribute("data-tutorial-frozen", "false", {
    timeout: tutorialReadTimeout,
  });
  await driveForward(page, () =>
    expect(panel).toHaveAttribute("data-step", "airplane_sighting", {
      timeout: 15_000,
    })
  );
  await expect(sightingLegend).toBeVisible();
  await expect(landingZoneLegend).toBeVisible();
  await expect(highZoneLegend).toBeVisible();
  await expect(gameCountdown).toBeHidden();
  expect(await toolbarSlots()).toEqual(initialSlots);
  await expect(overview).toHaveAttribute("data-tutorial-arrow-count", "1");
  await expect(sightingLegend.locator(".legend-square:visible")).toHaveCount(5);

  const condition = await panel.getAttribute("data-condition");
  const demoSteps = [];
  if (condition === "live" || (condition === "social" && replayCount > 0)) {
    demoSteps.push("other_car");
  }
  if (botCount > 0) demoSteps.push("autonomous_car");
  if (!demoSteps.length) await expect(otherDriversLegend).toHaveCount(0);
  await expect(adviceCompass).toBeHidden();
  const responsePromise = page.waitForResponse(
    (response) =>
      response.url().includes("/response") &&
      response.request().method() === "POST" &&
      response.status() === 200,
    { timeout: 110_000 }
  );
  await expect(canvas).toHaveAttribute("data-tutorial-frozen", "false", {
    timeout: tutorialReadTimeout,
  });
  if (!demoSteps.length && !adviceEnabled) {
    await expect(gameCountdown).toBeVisible();
  }
  if (demoSteps.length) {
    await driveForward(page, () =>
      expect(panel).toHaveAttribute("data-step", demoSteps[0], { timeout: 15_000 })
    );
    for (const [index, step] of demoSteps.entries()) {
      await expect(panel).toHaveAttribute("data-step", step, { timeout: 25_000 });
      if (step === "autonomous_car") {
        await expect(panel.getByRole("heading", { name: "Autonomous cars" })).toBeVisible();
        await expect(panel).toContainText("White cars with a roof camera drive on their own.");
      }
      await expect(otherDriversLegend).toBeVisible();
      await expect(canvas).toHaveAttribute("data-tutorial-demo-car-visible", "true");
      await expect(canvas).toHaveAttribute("data-tutorial-arrow-visible", "true");
      await expect(overview).toHaveAttribute("data-tutorial-arrow-count", "1");
      await expect(adviceCompass).toBeHidden();
      const hasNextStep = adviceEnabled || index + 1 < demoSteps.length;
      if (hasNextStep) await expect(gameCountdown).toBeHidden();
      await expect(timer).toContainText(hasNextStep ? "Next step in" : "Tutorial ends in");
      expect(await toolbarSlots()).toEqual(initialSlots);
    }
  } else if (adviceEnabled) {
    await driveForward(page, () =>
      expect(panel).toHaveAttribute("data-step", "advice", { timeout: 15_000 })
    );
  } else {
    await driveForward(page, () => responsePromise);
  }

  if (adviceEnabled) {
    await expect(panel).toHaveAttribute("data-step", "advice", { timeout: 25_000 });
    await expect(adviceCompass).toBeVisible();
    await expect(canvas).toHaveAttribute("data-tutorial-demo-car-visible", "false");
    await expect(canvas).toHaveAttribute("data-tutorial-arrow-visible", "false");
    await expect(gameCountdown).toBeHidden();
    await expect(canvas).toHaveAttribute("data-tutorial-frozen", "false", {
      timeout: tutorialReadTimeout,
    });
    await expect(panel).toHaveAttribute("data-step", "advice");
    await expect(gameCountdown).toBeVisible();
    await driveForward(page, () => responsePromise);
  } else if (demoSteps.length) {
    await expect(gameCountdown).toBeVisible({ timeout: tutorialReadTimeout });
    await responsePromise;
  }

  await expect(panel).toBeHidden({ timeout: 30_000 });
}

test("guided tutorial and solo practice teach movement, airdrops, and map cues", async ({
  page,
}) => {
  test.setTimeout(250_000);
  await page.setViewportSize(viewport);
  await driveTutorial(page);

  const practice = await startPractice(page);
  const status = page.locator("#practice-status");
  const overview = page.locator("#overview-map");
  const collected = page.locator("#practice-collected");
  const response = page.waitForResponse(
    (response) => response.ok() && isPostTo(response.request(), "/response"),
    { timeout: 40_000 }
  );
  await assertPageLayout(page, "solo practice", ["#practice-status", "#game-canvas"]);
  await expect(practice).toHaveAttribute("data-peer-count", "0");
  await expect(page.locator("#other-drivers-legend, #advice-compass, #bonus-display")).toHaveCount(0);
  await expect(collected).toHaveText("$0.00");
  await expect(status).toContainText("appeared in yellow", { timeout: 8_000 });
  await expect(practice).toHaveAttribute("data-visible-zone-mesh-count", "1");
  await expect(overview).toHaveAttribute("data-active-airdrop-pulse-count", "0");

  // Steering in place at 0.65 rad/s points the car toward both zones.
  await page.keyboard.down("ArrowRight");
  await page.waitForTimeout(1_600);
  await page.keyboard.up("ArrowRight");
  await expect(status).toHaveText("A likely landing zone appeared in red, beyond the yellow zone.", { timeout: 8_000 });
  await expect(practice).toHaveAttribute("data-visible-zone-mesh-count", "2");
  await expect(overview).toHaveAttribute("data-active-airdrop-pulse-count", "0");
  // Start toward the farther zone before the airdrop appears.
  await driveForward(page, () => page.waitForTimeout(3_000));
  await expect(status).toHaveText("An airdrop appeared in the red zone. Drive into the purple cylinder to collect it.", { timeout: 10_000 });
  await expect(overview).toHaveAttribute("data-active-airdrop-pulse-count", "1");
  await driveForward(page, () => expect(collected).toHaveText("$0.10", { timeout: 8_000 }));
  await expect(status).toHaveText("Airdrop collected!");
  await expect(practice).toHaveAttribute("data-peer-count", "0");
  const submission = (await response).request().postData();
  expect(submission).toMatch(/"completed_practice"\s*:\s*true/);
  expect(submission).toMatch(/"collected_airdrop"\s*:\s*true/);
  expect(submission).not.toContain('"coin_bonus"');
  await expect(practice).toBeHidden();
});

const nextButton = (page) => page.locator("#next-button");
const gameCanvas = (page) => page.locator('#game-canvas[aria-label="3D airdrop driving area"]');
const readyPrompt = (page) => page.getByText("Click Next when you are ready", { exact: true });
const stepTimeout = 30_000;
const roundTimeout = 6 * 60_000;

function isPostTo(request, path) {
  return request.method() === "POST" && new URL(request.url()).pathname === path;
}

async function startPractice(page) {
  await expect(page.getByRole("heading", { name: "Tutorial finished" })).toBeVisible({
    timeout: stepTimeout,
  });
  await nextButton(page).click({ timeout: stepTimeout });
  const practice = page.getByLabel("3D solo practice", { exact: true });
  await expect(practice).toHaveAttribute("data-game-started", "true", { timeout: stepTimeout });
  return practice;
}

async function leaveTutorial(page) {
  const practice = await startPractice(page);
  await expect(practice).toBeHidden({ timeout: 40_000 });
}

async function waitForReady(page) {
  await expect(readyPrompt(page)).toBeVisible({ timeout: stepTimeout });
  await expect(nextButton(page)).toBeEnabled({ timeout: stepTimeout });
}

async function driveForward(page, until) {
  await page.keyboard.down("ArrowUp");
  try {
    return await until();
  } finally {
    await page.keyboard.up("ArrowUp");
  }
}

function waitForPresence(page, matchesPose = () => true, timeout = stepTimeout) {
  return page.waitForResponse((response) => {
    const request = response.request();
    return response.ok() && isPostTo(request, "/lobby/presence") &&
      matchesPose(request.postDataJSON());
  }, { timeout });
}

async function exerciseLobby(page) {
  // Only the first arrival must see the lobby; the final arrival may be released
  // by SimpleGrouper before it can send a presence update of its own.
  const [presence] = await Promise.all([waitForPresence(page, undefined, 60_000), leaveTutorial(page)]);
  expect(await presence.json()).toEqual({ active: true, peers: {} });
  const lobby = page.locator('#game-canvas[aria-label="3D waiting room"]');
  await expect(lobby).toBeVisible();
  await expect(page.getByText("You will now be playing the game. Your car speed will be limited to 60 mph.")).toBeVisible();
  await expect(readyPrompt(page)).toHaveCount(0);
  await lobby.focus();
  const moving = await driveForward(page, () =>
    waitForPresence(page, ({ pose }) => Math.hypot(pose.vx, pose.vy) > 0)
  );
  expect(await moving.json()).toMatchObject({ active: true });
}

async function roundState(page) {
  return page.evaluate(() => {
    const probe = window.__sharedCanvasRound;
    if (!probe) return null;
    const { game, view } = probe;
    return {
      time: game.gameTime(),
      playing: game.playing,
      seat: String(game.player),
      view,
    };
  });
}

async function waitForRound(page, peers, previousWorld) {
  const canvas = gameCanvas(page);
  await expect(canvas).toHaveAttribute("data-game-started", "true", { timeout: stepTimeout });
  await expect(canvas).toHaveAttribute("data-world-id", /.+/);
  const world = await canvas.getAttribute("data-world-id");
  expect(world).not.toBe(previousWorld);

  // Observe the normal server views without replacing the renderer subscription.
  await page.evaluate((worldId) => {
    const game = window.psynet.liveGame;
    const probe = { game, view: null };
    window.__sharedCanvasRound = probe;
    game.onChange((view) => {
      probe.view = view;
    });
    game.onEnded(() => {
      if (window.__sharedCanvasRound === probe) {
        sessionStorage.setItem("shared-canvas-e2e-ended", worldId);
      }
    });
  }, world);
  // The renderer also counts replay cars, which aren't in the server view.
  if (condition !== "social" || replayCount === 0) {
    await expect(canvas).toHaveAttribute("data-peer-count", String(peers + botCount), { timeout: stepTimeout });
  }
  await expect.poll(() => roundState(page), { timeout: stepTimeout }).toMatchObject({
    playing: true,
    time: expect.any(Number),
    view: { world_id: world, players: expect.any(Object) },
  });
  const state = await roundState(page);
  expect(Object.keys(state.view.players)).toHaveLength(peers + botCount + 1);
  expect(state.view.players).toHaveProperty(state.seat);
  for (const pose of Object.values(state.view.players)) {
    expect(pose).toMatchObject({
      x: expect.any(Number),
      y: expect.any(Number),
      vx: expect.any(Number),
      vy: expect.any(Number),
      color: expect.any(String),
      label: expect.any(String),
      revision: expect.any(Number),
    });
  }
  await assertPageLayout(page, `scored world ${world}`, ["#game-canvas"]);
  return state.view;
}

const distance = (a, b) => Math.hypot(a.x - b.x, a.y - b.y);

async function witnessDriving(driver, observer) {
  const { seat } = await roundState(driver);
  const { view: before } = await roundState(observer);
  const prior = before.players[seat];
  await driver.bringToFront();
  await gameCanvas(driver).focus();
  await driveForward(driver, async () => {
    await expect.poll(async () => {
      const { view } = await roundState(observer);
      const pose = view.players[seat];
      return pose.revision > prior.revision && distance(pose, prior) > 2;
    }, { message: "Observer receives a revised, displaced driver pose", timeout: 15_000 })
      .toBe(true);
  });
  return seat;
}

async function waitForGroupRound(pages, previousWorld) {
  const [firstView, ...otherViews] = await Promise.all(
    pages.map(page => waitForRound(page, pages.length - 1, previousWorld))
  );
  for (const view of otherViews) {
    expect(view.world_id).toBe(firstView.world_id);
    expect(Object.keys(view.players).sort()).toEqual(Object.keys(firstView.players).sort());
  }
  const states = await Promise.all(pages.map(roundState));
  expect(new Set(states.map(state => state.seat)).size).toBe(pages.length);
  return firstView;
}

async function waitForFeedback(page, world) {
  const result = page.getByRole("heading", { name: /^Navigation (complete|ended)$/ });
  await expect(result).toBeVisible({
    timeout: roundTimeout,
  });
  await expect(result).toHaveText("Navigation complete");
  expect(await page.evaluate(() => sessionStorage.getItem("shared-canvas-e2e-ended"))).toBe(world);
  const bonus = page.getByText(/^Your airdrop bonus is \$\d+\.\d{2}\.$/);
  await expect(bonus).toBeVisible();
  return bonus;
}

test("live countdown freezes every driver and releases them on the shared clock", async ({ browser }) => {
  test.skip(condition !== "live" || process.env.SHARED_CANVAS_COUNTDOWN_E2E !== "1",
    "Requires a live preview with tutorial and practice skipped.");
  test.setTimeout(120_000);
  const contexts = await Promise.all(Array.from({ length: liveSeats }, () =>
    browser.newContext({ viewport })
  ));
  let releaseMap;
  const mapGate = new Promise(resolve => { releaseMap = resolve; });
  try {
    const pages = await Promise.all(contexts.map(async context => {
      const page = await context.newPage();
      await page.addInitScript(() => {
        const probe = window.countdownProbe = { numbers: [], audio: [], go: null };
        new MutationObserver(() => {
          const overlay = document.querySelector("#waiting-overlay.round-countdown");
          const countdown = overlay?.textContent;
          if (countdown && probe.numbers.at(-1) !== countdown) probe.numbers.push(countdown);
          const game = document.querySelector('#game-canvas[aria-label="3D airdrop driving area"]');
          if (game?.dataset.gameStarted === "true") probe.go ??= performance.timeOrigin + performance.now();
        }).observe(document, { subtree: true, childList: true, attributes: true });
        const play = HTMLMediaElement.prototype.play;
        HTMLMediaElement.prototype.play = function () {
          const sound = new URL(this.src, location.href).pathname.split("/").at(-1);
          const playback = play.call(this);
          if (["live-countdown.mp3", "starting-alarm.mp3"].includes(sound)) {
            playback.then(() => probe.audio.push(sound), () => {});
          }
          return playback;
        };
      });
      await page.goto(adUrl);
      const intro = page.getByRole("heading", { name: "Airdrop collection game" });
      const begin = page.locator("#begin-button:visible");
      const consent = page.locator("#consent:visible");
      await expect(begin.or(consent).or(intro).first()).toBeVisible({ timeout: 60_000 });
      if (await begin.isVisible()) await begin.click();
      await expect(consent.or(intro).first()).toBeVisible({ timeout: stepTimeout });
      if (await consent.isVisible()) await consent.click();
      await expect(intro).toBeVisible({ timeout: stepTimeout });
      return page;
    }));
    const last = pages.at(-1);
    await last.route("**/asset/**", async route => {
      if (route.request().resourceType() === "fetch") await mapGate;
      await route.continue();
    });
    await Promise.all(pages.map(page => nextButton(page).click()));
    const first = pages[0];
    await expect(first.locator("#waiting-overlay")).toContainText(/\d+ ready/, { timeout: stepTimeout });
    await expect(gameCanvas(first)).toHaveAttribute("data-game-started", "false");
    releaseMap();

    await Promise.all(pages.map(async page => {
      await expect(page.locator("#waiting-overlay")).toHaveClass(/round-countdown/, { timeout: stepTimeout });
      await page.keyboard.press("ArrowUp");
      await expect(gameCanvas(page)).toHaveAttribute("data-game-started", "false");
      await expect(page.locator("#speed-gauge")).toHaveAttribute("aria-valuenow", "0");
      await expect(page.locator("#game-time-left")).toHaveText("03:00");
    }));
    await waitForGroupRound(pages);
    const probes = await Promise.all(pages.map(page => page.evaluate(() => window.countdownProbe)));
    for (const { numbers, audio, go } of probes) {
      expect(numbers).toEqual(["5", "4", "3", "2", "1"]);
      expect(audio).toEqual(["live-countdown.mp3", "starting-alarm.mp3"]);
      expect(go).not.toBeNull();
    }
    const starts = probes.map(probe => probe.go);
    expect(Math.max(...starts) - Math.min(...starts)).toBeLessThan(350);
    await witnessDriving(first, last);

    await first.reload();
    await expect(gameCanvas(first)).toHaveAttribute("data-game-started", "true", { timeout: stepTimeout });
    expect(await first.evaluate(() => window.countdownProbe.numbers)).toEqual([]);
    expect(await first.evaluate(() => window.countdownProbe.audio)).toEqual([]);
  } finally {
    releaseMap();
    await Promise.all(contexts.map(context => context.close()));
  }
});

test.describe("Shared Canvas v2 rounds", () => {
  test.skip(!runRoundTests, "Set SHARED_CANVAS_E2E=1 to run multi-minute rounds.");
  if (runRoundTests && !["live", "social", "asocial"].includes(condition)) {
    throw new Error(`Unknown SHARED_CANVAS_CONDITION: ${condition}`);
  }

  const pairTest = condition === "live" && liveSeats === 2 ? test : test.skip;
  pairTest("live pair exchanges poses, resumes, and plays consecutive worlds", async ({ browser }) => {
    test.setTimeout(16 * 60_000);
    const firstContext = await browser.newContext({ viewport });
    const secondContext = await browser.newContext({ viewport });
    try {
      const first = await firstContext.newPage();
      const second = await secondContext.newPage();
      await first.bringToFront();
      await driveTutorial(first, "live");
      await second.bringToFront();
      await driveTutorial(second, "live");
      const participantId = (page) => page.evaluate(() => window.psynet.participantId);
      const ids = await Promise.all([participantId(first), participantId(second)]);
      expect(ids[0]).toBeDefined();
      expect(ids[1]).toBeDefined();
      expect(ids[1]).not.toBe(ids[0]);

      await test.step("Drive in the lobby and match through native release", async () => {
        await first.bringToFront();
        await exerciseLobby(first);
        await leaveTutorial(second);
      });
      const firstView = await test.step("Start automatically when both drivers are ready", () =>
        waitForGroupRound([first, second])
      );
      const firstSeat = await test.step("Exchange revised poses in both directions", async () => {
        const seat = await witnessDriving(first, second);
        await witnessDriving(second, first);
        return seat;
      });

      await test.step("Reload during play and receive further peer movement", async () => {
        await expect.poll(async () => (await roundState(first)).time).toBeGreaterThan(3);
        const before = await roundState(first);
        await first.reload();
        const resumed = await waitForRound(first, 1);
        expect(resumed.world_id).toBe(firstView.world_id);
        expect(await participantId(first)).toBe(ids[0]);
        const { seat, time } = await roundState(first);
        expect(seat).toBe(firstSeat);
        expect(time).toBeGreaterThanOrEqual(before.time);
        expect(resumed.players[firstSeat].revision).toBeGreaterThanOrEqual(
          before.view.players[firstSeat].revision
        );
        expect(distance(resumed.players[firstSeat], firstView.players[firstSeat])).toBeGreaterThan(2);
        expect(resumed.collected_coin_ids).toEqual(expect.arrayContaining(before.view.collected_coin_ids));
        expect(resumed.bonus).toBeGreaterThanOrEqual(before.view.bonus);
        await witnessDriving(second, first);
      });

      await test.step("Reload completed feedback without resubmitting the round", async () => {
        const [bonus] = await Promise.all([
          waitForFeedback(first, firstView.world_id),
          waitForFeedback(second, firstView.world_id),
        ]);
        const savedBonus = await bonus.textContent();
        const posts = [];
        const record = (request) => {
          if (isPostTo(request, "/response")) posts.push(request);
        };
        first.on("request", record);
        try {
          await first.reload();
          await expect(first.getByRole("heading", { name: "Navigation complete" })).toBeVisible();
          await expect(bonus).toHaveText(savedBonus);
          expect(posts).toHaveLength(0);
        } finally {
          first.off("request", record);
        }
      });

      await test.step("Start a different world and complete it with the same pair", async () => {
        const feedback = (page) => page.getByRole("heading", { name: "Navigation complete" });
        await nextButton(first).click();
        await expect(feedback(first)).toBeHidden();
        await expect(feedback(second)).toBeVisible();
        await expect(first.locator('#game-canvas[data-game-started="true"]')).toHaveCount(0);
        await nextButton(second).click();
        const secondView = await waitForGroupRound([first, second], firstView.world_id);
        expect(await Promise.all([participantId(first), participantId(second)])).toEqual(ids);
        expect(secondView.collected_coin_ids).toEqual([]);
        expect(secondView.bonus).toBe(0);
        await Promise.all([
          waitForFeedback(first, secondView.world_id),
          waitForFeedback(second, secondView.world_id),
        ]);
      });
    } finally {
      await Promise.all([firstContext.close(), secondContext.close()]);
    }
  });

  for (const soloCondition of ["asocial", "social"]) {
    const soloTest = condition === soloCondition ? test : test.skip;
    soloTest(`${soloCondition} starts and completes with no live peers`, async ({ page }) => {
      test.setTimeout(9 * 60_000);
      await page.setViewportSize(viewport);
      await driveTutorial(page, soloCondition);
      await leaveTutorial(page);
      await waitForReady(page);
      await nextButton(page).click();
      const view = await waitForRound(page, 0);
      const others = page.locator("#participant-legend").getByText("Others", { exact: true });
      if (soloCondition === "social" && (replayCount > 0 || botCount > 0)) {
        await expect(others).toBeVisible();
      } else {
        await expect(others).toHaveCount(0);
      }
      await Promise.all([
        witnessDriving(page, page),
        waitForFeedback(page, view.world_id),
        // Recorded chasers enter at world-dependent times, not necessarily at start.
        soloCondition === "social" && replayCount > 0 && expect.poll(
          () => page.evaluate(() => Number(document.querySelector("#game-canvas")?.dataset.peerCount || 0)),
          { timeout: roundTimeout, message: "Social solo renders recorded cars without live peers" }
        ).toBeGreaterThan(botCount),
      ]);
    });
  }
});

test("roof-camera cars appear under Others and resume on reload", async ({ browser }) => {
  test.skip(condition === "asocial" || botCount === 0, "Requires bots in social or live mode.");
  test.setTimeout(Math.max(360_000, liveSeats * 190_000));
  const contexts = await Promise.all(
    Array.from({ length: liveSeats }, () => browser.newContext({ viewport }))
  );
  try {
    const pages = [];
    for (const context of contexts) {
      const page = await context.newPage();
      await page.bringToFront();
      await driveTutorial(page, condition);
      pages.push(page);
    }

    const [first, ...peers] = pages;
    let view;
    if (peers.length) {
      await first.bringToFront();
      await exerciseLobby(first);
      await Promise.all(peers.map(leaveTutorial));
      view = await waitForGroupRound(pages);
      await witnessDriving(peers.at(-1), first);
    } else {
      await leaveTutorial(first);
      await waitForReady(first);
      await nextButton(first).click();
      view = await waitForRound(first, 0);
    }

    await expect(first.locator("#other-drivers-legend")).toHaveText("Others");
    const keys = Object.keys(view.players);
    const cameraCars = Object.values(view.players).filter(pose => pose.vehicle_model === "roof_camera");
    expect(cameraCars).toHaveLength(botCount);
    expect(cameraCars.every(pose => pose.label === "Other driver")).toBe(true);
    await expect.poll(async () => Number(await gameCanvas(first).getAttribute("data-peer-count")))
      .toBeGreaterThanOrEqual(peers.length + botCount);
    if (condition === "social" && replayCount > 0) {
      await expect.poll(
        async () => Number(await gameCanvas(first).getAttribute("data-peer-count")),
        { timeout: roundTimeout, message: "Recorded and server-driven cars render together" },
      ).toBeGreaterThan(peers.length + botCount);
      expect(Number(await gameCanvas(first).getAttribute("data-peer-count")))
        .toBeLessThanOrEqual(peers.length + botCount + replayCount);
    }
    await first.bringToFront();
    await first.reload();
    const resumed = await waitForRound(first, peers.length);
    expect(resumed.world_id).toBe(view.world_id);
    expect(Object.keys(resumed.players).sort()).toEqual(keys.sort());
    for (const pose of cameraCars) {
      expect(resumed.players[pose.participant_id].vehicle_model).toBe("roof_camera");
    }
    await expect.poll(async () => {
      const { view: current } = await roundState(first);
      return keys.filter(key => current.players[key].revision > view.players[key].revision).length;
    }).toBeGreaterThanOrEqual(botCount);
    if (peers.length) await witnessDriving(peers.at(-1), first);
  } finally {
    await Promise.all(contexts.map(context => context.close()));
  }
});
