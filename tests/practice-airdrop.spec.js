const { expect, test } = require("@playwright/test");

test("the practice airdrop stays visible after the driver earns the reward", async ({ page }) => {
  const start = new Date("2026-01-01T00:00:00Z");
  await page.clock.install({ time: start });
  await page.clock.pauseAt(new Date(start.getTime() + 1000));
  await page.setContent(`
    <div style="width: 480px">
      <canvas id="game-canvas" tabindex="0"></canvas>
      <canvas id="overview-map"></canvas>
    </div>
    <p id="practice-status"></p>
    <output id="practice-collected">$0.00</output>
  `);
  for (const script of ["three.min.js", "game_collision.js", "game_3d.js"]) {
    await page.addScriptTag({ path: require.resolve(`../static/js/${script}`) });
  }
  await page.evaluate(() => {
    window.psynet = { addPageEventListener: (target, ...args) => target.addEventListener(...args) };
    const Renderer = window.THREE.WebGLRenderer;
    window.THREE.WebGLRenderer = class extends Renderer {
      constructor(...args) {
        super(...args);
        const render = this.render.bind(this);
        this.render = (scene, camera) => {
          window.practiceDropVisible = scene.children.some(
            (mesh) => mesh.userData.id === "practice-airdrop" && mesh.visible
          );
          render(scene, camera);
        };
      }
    };
    window.Game3D.start({
      mode: "practice",
      experiment_condition: "asocial",
      trial_seconds: 6,
      coin_bonus: 0.25,
      player_radius: 0.5,
      practice_weather: {
        landing_zone_ms: 100,
        tornado_warning_ms: 200,
        tornado_ms: 300,
        bearing_degrees: 60,
        distance: 1,
        zone_half_width: 1,
        reward_radius: 5,
      },
      onPracticeComplete: (answer) => { window.practiceAnswer = answer; },
    });
  });

  const map = page.locator("#overview-map");
  const amount = page.locator("#practice-collected");
  await page.clock.fastForward(250);
  await expect(map).toHaveAttribute("data-active-airdrop-pulse-count", "0");
  await expect(amount).toHaveText("$0.00");
  await page.clock.fastForward(100);
  await expect(map).toHaveAttribute("data-active-airdrop-pulse-count", "1");
  await expect(amount).toHaveText("$0.25");
  await expect(page.locator("#practice-status")).toHaveText("Airdrop collected!");
  expect(await page.evaluate(() => window.practiceDropVisible)).toBe(true);

  // The initial pulse expires, but the drop's 3D cylinder and purple map ring remain.
  await page.clock.fastForward(4500);
  await expect(map).toHaveAttribute("data-active-airdrop-pulse-count", "0");
  const marker = await map.evaluate((canvas) => {
    const pixels = canvas.getContext("2d").getImageData(0, 0, canvas.width, canvas.height).data;
    return pixels.some((channel, i) =>
      i % 4 === 0 && channel === 139 && pixels[i + 1] === 92 && pixels[i + 2] === 246
    );
  });
  expect(marker).toBe(true);
  expect(await page.evaluate(() => window.practiceDropVisible)).toBe(true);
  await expect(amount).toHaveText("$0.25");
  await page.clock.fastForward(1500);
  expect(await page.evaluate(() => window.practiceAnswer)).toEqual({
    completed_practice: true,
    collected_airdrop: true,
  });
});
