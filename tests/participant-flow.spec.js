const { expect, test } = require("@playwright/test");

const adUrl =
  process.env.PSYNET_AD_URL ||
  "http://127.0.0.1:5000/ad?generate_tokens=true&recruiter=hotair";

async function assertPageLayout(page, label) {
  await page.mouse.move(0, 0).catch(() => {});
  const violations = await page.evaluate(async () => {
    if (window.psynetLayout?.check) {
      return await window.psynetLayout.check();
    }
    const output = [];
    if (document.documentElement.scrollWidth > document.documentElement.clientWidth) {
      output.push("horizontal page overflow");
    }
    for (const selector of ["#tutorial-panel", "#game-canvas"]) {
      const element = document.querySelector(selector);
      const rect = element?.getBoundingClientRect();
      if (!rect || rect.width <= 0 || rect.height <= 0) {
        output.push(`${selector} is not visible`);
      }
    }
    return output;
  });
  expect(violations, label).toEqual([]);
}

async function enterTutorial(page) {
  await page.goto(adUrl);
  const beginButton = page.locator("#begin-button");
  if (await beginButton.isVisible({ timeout: 10_000 }).catch(() => false)) {
    await beginButton.click();
  }
  const consentButton = page.locator("#consent");
  if (await consentButton.isVisible({ timeout: 10_000 }).catch(() => false)) {
    await consentButton.click();
  }
  const panel = page.locator("#tutorial-panel");
  await expect(panel).toHaveAttribute("data-step", "movement", { timeout: 60_000 });
  return panel;
}

test("guided tutorial teaches movement, airdrops, map cues, and condition-specific cars", async ({
  page,
}) => {
  test.setTimeout(180_000);
  await page.setViewportSize({ width: 1280, height: 720 });
  const panel = await enterTutorial(page);
  const canvas = page.locator("#game-canvas");
  const overview = page.locator("#overview-map");
  const sightingScale = page.locator("#tutorial-sighting-scale");
  const timer = page.locator("#tutorial-timer");
  const statusBar = page.locator("#game-status-bar");
  const speedGauge = page.locator("#speed-gauge");
  const bonusDisplay = page.locator("#bonus-display");
  const airdropLegend = page.locator("#airdrop-legend");
  const sightingLegend = page.locator("#sighting-legend");
  const landingZoneLegend = page.locator("#landing-zone-legend");
  const highZoneLegend = page.locator("#high-zone-legend");
  const participantLegend = page.locator("#participant-legend");

  await assertPageLayout(page, "guided tutorial");
  await expect(overview).toBeHidden();
  await expect(statusBar).toBeVisible();
  await expect(speedGauge).toBeVisible();
  await expect(speedGauge).toHaveAttribute("aria-valuenow", "0");
  await expect(bonusDisplay).toBeHidden();
  await expect(airdropLegend).toBeHidden();
  await expect(participantLegend).toBeHidden();
  await expect(canvas).toHaveAttribute("data-tutorial-arrow-visible", "true");
  await expect(canvas).toHaveAttribute("data-tutorial-frozen", "true");
  await expect(timer).toContainText("Read:");

  await canvas.click();
  await expect(canvas).toHaveAttribute("data-tutorial-frozen", "false", {
    timeout: 12_000,
  });
  await page.keyboard.down("ArrowUp");
  await expect.poll(async () =>
    Number(await speedGauge.getAttribute("aria-valuenow"))
  ).toBeGreaterThan(0);
  await expect(panel).toHaveAttribute("data-step", "overview_map", {
    timeout: 8_000,
  });
  await page.keyboard.up("ArrowUp");
  await expect(canvas).toHaveAttribute("data-tutorial-frozen", "true");
  await expect(canvas).toHaveAttribute("data-tutorial-focus", "overview_map");
  await expect(overview).toBeVisible();

  await expect(canvas).toHaveAttribute("data-tutorial-frozen", "false", {
    timeout: 12_000,
  });
  await expect(panel).toHaveAttribute("data-step", "airdrop", {
    timeout: 6_000,
  });
  await expect(statusBar).toBeVisible();
  await expect(bonusDisplay).toBeVisible();
  await expect(airdropLegend).toBeVisible();
  await expect(sightingLegend).toBeHidden();
  await expect(overview).toHaveAttribute("data-active-airdrop-pulse-count", "1");
  await expect(overview).toHaveAttribute("data-tutorial-arrow-count", "1");
  await expect(canvas).toHaveAttribute("data-tutorial-frozen", "false", {
    timeout: 12_000,
  });
  await page.keyboard.down("ArrowUp");
  await expect(panel).toHaveAttribute("data-step", "airplane_sighting", {
    timeout: 15_000,
  });
  await page.keyboard.up("ArrowUp");
  await expect(page.locator("#coin-bonus")).toHaveText("0.10", {
    timeout: 6_000,
  });
  await expect(sightingLegend).toBeVisible();
  await expect(landingZoneLegend).toBeHidden();
  await expect(overview).toHaveAttribute("data-tutorial-arrow-count", "1");
  await expect(sightingScale).toBeVisible();
  await expect(sightingScale.locator(".tutorial-sighting-square")).toHaveCount(5);
  await expect(canvas).toHaveAttribute("data-tutorial-frozen", "false", {
    timeout: 12_000,
  });
  await page.keyboard.down("ArrowUp");

  await expect(panel).toHaveAttribute("data-step", "landing_zone_medium", {
    timeout: 15_000,
  });
  await page.keyboard.up("ArrowUp");
  await expect(sightingScale).toBeHidden();
  await expect(landingZoneLegend).toBeVisible();
  await expect(highZoneLegend).toBeHidden();
  await expect(overview).toHaveAttribute("data-tutorial-arrow-count", "1");
  await expect(canvas).toHaveAttribute("data-visible-zone-mesh-count", "1");
  await expect(canvas).toHaveAttribute("data-tutorial-frozen", "false", {
    timeout: 12_000,
  });
  await page.keyboard.down("ArrowUp");

  await expect(panel).toHaveAttribute("data-step", "landing_zone_high", {
    timeout: 15_000,
  });
  await page.keyboard.up("ArrowUp");
  await expect(highZoneLegend).toBeVisible();
  await expect(overview).toHaveAttribute("data-tutorial-arrow-count", "1");
  await expect(canvas).toHaveAttribute("data-visible-zone-mesh-count", "1");

  const condition = await panel.getAttribute("data-condition");
  const responsePromise = page.waitForResponse(
    (response) =>
      response.url().includes("/response") &&
      response.request().method() === "POST" &&
      response.status() === 200
  );
  if (condition === "asocial") {
    await expect(canvas).toHaveAttribute("data-tutorial-frozen", "false", {
      timeout: 12_000,
    });
    await page.keyboard.down("ArrowUp");
    await responsePromise;
    await page.keyboard.up("ArrowUp");
  } else {
    await expect(canvas).toHaveAttribute("data-tutorial-frozen", "false", {
      timeout: 12_000,
    });
    await page.keyboard.down("ArrowUp");
    await expect(panel).toHaveAttribute("data-step", "other_car", {
      timeout: 15_000,
    });
    await page.keyboard.up("ArrowUp");
    await expect(participantLegend).toBeVisible();
    await expect(participantLegend).toContainText("Drivers");
    await expect(participantLegend).toContainText("You");
    await expect(participantLegend).toContainText("Others");
    await expect(canvas).toHaveAttribute("data-tutorial-demo-car-visible", "true");
    await expect(canvas).toHaveAttribute("data-tutorial-arrow-visible", "true");
    await expect(overview).toHaveAttribute("data-tutorial-arrow-count", "1");
    await expect(timer).toContainText("Tutorial ends in");
    await responsePromise;
  }

  await expect(panel).toBeHidden({ timeout: 30_000 });
});
