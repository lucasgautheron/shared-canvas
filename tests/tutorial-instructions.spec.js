const { expect, test } = require("@playwright/test");

for (const reducedMotion of ["no-preference", "reduce"]) {
  test(`tutorial instruction reveal with reduced motion: ${reducedMotion}`, async ({ page }) => {
    await page.emulateMedia({ reducedMotion });
    await page.setContent(`
      <section id="tutorial-panel" aria-live="polite" style="width: 240px">
        <p id="tutorial-description"></p>
        <div id="game-countdown" class="tutorial-unrevealed"></div>
      </section>
      <div role="status"><p id="tutorial-action" hidden></p></div>
      <div id="tutorial-timer"></div>
    `);
    await page.addScriptTag({ path: require.resolve("../static/js/game_tutorial.js") });
    const result = await page.evaluate(() => {
      const panel = document.getElementById("tutorial-panel");
      const controller = window.GameTutorial.create({
        canvas: panel,
        config: { steps: ["movement", "overview_map"] },
      });
      const visual = panel.querySelector('[aria-hidden="true"]');
      const announcement = panel.querySelector(".visually-hidden");
      const action = document.getElementById("tutorial-action");
      const actionVisual = action.querySelector('[aria-hidden="true"]');
      const countdown = document.getElementById("game-countdown");
      const timer = document.getElementById("tutorial-timer");
      const firstStep = visual.innerText;
      const hiddenOnFirstStep = action.hidden;
      controller.update(performance.now() + 10000);
      const firstAction = actionVisual.innerText;
      controller.advance(11000);
      const initial = visual.innerText;
      const full = announcement.textContent;
      const initialHeight = visual.getBoundingClientRect().height;
      controller.update(11084);
      const readingTimer = timer.textContent;
      const partial = visual.innerText;
      controller.update(12700);
      const finished = visual.innerText;
      const finalHeight = visual.getBoundingClientRect().height;
      const hiddenWhileReading = action.hidden;
      controller.update(20999);
      const observing = controller.isObserving(20999);
      const countdownHiddenWhileReading = countdown.classList.contains("tutorial-unrevealed");
      controller.update(21000);
      const countdownRevealed = !countdown.classList.contains("tutorial-unrevealed");
      const actionStartsTyping = actionVisual.innerText;
      controller.update(22700);
      const actionFinished = actionVisual.innerText;
      const final = visual.innerText;
      const announced = announcement.textContent;
      const overviewBeforeEnd = controller.update(24999);
      const overviewAtEnd = controller.update(25000);
      controller.advance(25000);
      return {
        firstStep, initial, full, initialHeight, partial, finished, finalHeight,
        observing, countdownHiddenWhileReading, countdownRevealed, final, announced,
        hiddenOnFirstStep, firstAction,
        hiddenWhileReading, actionStartsTyping, actionFinished, hiddenOnCompletion: action.hidden,
        overviewBeforeEnd, overviewAtEnd, readingTimer,
      };
    });

    expect(result.firstStep).toBe("T");
    expect(result.initial).toBe("T");
    expect(result.partial).toBe("The over");
    expect(result.finished).toBe(result.full);
    expect(result.initialHeight).toBe(result.finalHeight);
    expect(result.observing).toBe(true);
    expect(result.readingTimer).toBe("10s");
    expect(result.countdownHiddenWhileReading).toBe(true);
    expect(result.countdownRevealed).toBe(true);
    expect(result.final).toBe(result.full);
    expect(result.announced).toBe(result.final);
    expect(result.hiddenOnFirstStep).toBe(true);
    expect(result.firstAction).toBe("U");
    expect(result.hiddenWhileReading).toBe(true);
    expect(result.actionStartsTyping).toBe("F");
    expect(result.actionFinished).toBe("Find your car on the map.");
    expect(result.overviewBeforeEnd).toBeNull();
    expect(result.overviewAtEnd).toBe("advance");
    expect(result.hiddenOnCompletion).toBe(true);
  });
}

test("driver demo keeps its ten seconds of play after ten seconds of reading", async ({ page }) => {
  await page.setContent('<div id="tutorial-panel"><p id="tutorial-description"></p></div>');
  await page.addScriptTag({ path: require.resolve("../static/js/game_tutorial.js") });
  const timing = await page.evaluate(() => {
    const controller = window.GameTutorial.create({
      canvas: document.getElementById("tutorial-panel"),
      config: { steps: ["movement", "other_car"] },
    });
    const start = 10000;
    controller.advance(start);
    const description = document.getElementById("tutorial-description");
    const bold = description.querySelector("strong");
    const boldInitially = bold.innerText;
    controller.update(start + 1600);
    return {
      boldInitially,
      boldWhenRevealed: bold.innerText,
      description: description.querySelector('[aria-hidden="true"]').innerText,
      announced: description.querySelector(".visually-hidden").textContent,
      frozenAtFiveSeconds: controller.isObserving(start + 5000),
      frozenBeforePlay: controller.isObserving(start + 9999),
      frozenAtPlay: controller.isObserving(start + 10000),
      playElapsed: controller.playElapsed(start + 15000),
      beforeEnd: controller.update(start + 19999),
      atEnd: controller.update(start + 20000),
    };
  });
  expect(timing).toEqual({
    boldInitially: "",
    boldWhenRevealed: "cannot",
    description: "Other cars may move through the same space. They cannot take away bonuses from you.",
    announced: "Other cars may move through the same space. They cannot take away bonuses from you.",
    frozenAtFiveSeconds: true,
    frozenBeforePlay: true,
    frozenAtPlay: false,
    playElapsed: 5000,
    beforeEnd: null,
    atEnd: "advance",
  });
});
