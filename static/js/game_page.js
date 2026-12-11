/* global Game3D, THREE */

function startLobby(canvas, psynet) {
  if (canvas.experiment_condition !== "live") return Game3D.start(canvas).cleanup;

  const controller = new AbortController();
  let busy = false;
  let active = true;
  let lastResponse = -Infinity;
  const renderer = Game3D.start({ ...canvas, send_interval_ms: 200 }, {
    async send(type, { x, y, vx, vy, heading }) {
      if (!active) return;
      if (performance.now() - lastResponse > 2000) renderer.applyPeerPoses({});
      if (busy) return;
      busy = true;
      try {
        const response = await fetch("/lobby/presence", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ unique_id: psynet.uniqueId, pose: { x, y, vx, vy, heading } }),
          signal: controller.signal,
        });
        if (!response.ok || !active) return;
        const result = await response.json();
        if (!active) return;
        lastResponse = performance.now();
        renderer.applyPeerPoses(result.peers);
        if (!result.active) {
          // PsyNet advances the waiting page on release/timeout.
          active = false;
          renderer.finish();
        }
      } catch (error) {
        if (!controller.signal.aborted) console.warn("Lobby presence update failed", error);
      } finally {
        busy = false;
      }
    },
  });
  return () => {
    active = false;
    controller.abort();
    renderer.cleanup();
  };
}

export async function activate({ root, config, vars, psynet }) {
  const canvas = { ...(config?.canvas_config ?? vars.canvas_config) };
  if (typeof THREE === "undefined" || !window.Game3D) {
    throw new Error("Three.js airdrop game client failed to load.");
  }
  if (canvas.mode === "tutorial") return Game3D.start(canvas).cleanup;
  if (canvas.mode === "lobby") return startLobby(canvas, psynet);
  if (canvas.mode === "practice") {
    return Game3D.start({
      ...canvas,
      onPracticeComplete: (answer) => psynet.nextPage(answer),
    }).cleanup;
  }

  const live = psynet.liveGame;
  if (!live.hasGame) return;
  try {
    // PsyNet joins on page-ready (or the first game API subscription).
    // Await the map here so a slow fetch doesn't count as a ready driver.
    const response = await fetch(canvas.world_url);
    if (!response.ok) throw new Error(`Failed to load world map (${response.status}).`);
    Object.assign(canvas, await response.json());
  } catch (error) {
    root.querySelector("#waiting-overlay").textContent =
      "The map could not load. Reload this page to try again.";
    throw error;
  }
  canvas.chaser_tracks = canvas.experiment_condition === "social"
    ? (canvas.chaser_tracks ?? []).slice(0, canvas.storm_chaser_track_count)
    : [];
  const startDelay = canvas.start_delay_seconds ?? 0;
  let renderer;
  live.onChange((view) => {
    if (!view) return;
    const seat = String(live.player);
    if (!renderer && !live.ended && view.players[seat]) {
      renderer = Game3D.start({
        ...canvas,
        participant_id: seat,
        initial_player: view.players[seat],
        initial_players: view.players,
      }, {
        // The shared lead-in has negative time; zero is the first scored frame.
        gameTime: () => {
          const time = live.gameTime();
          return time === null ? null : time - startDelay;
        },
        send: (type, message) => live.playing ? live.send(type, message) : undefined,
      });
    }
    renderer?.applyView(view, live.playing, live.ended);
  });
  live.onRejected((id) => renderer?.collectRejected(id));
  live.onEnded(() => renderer?.finish());
  return () => renderer?.cleanup();
}
