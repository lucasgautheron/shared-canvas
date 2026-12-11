/* global performance */
(function (root) {
  "use strict";

  var STEP_TRANSITION_SOUND_URL = "/static/starting-alarm.mp3";
  var INSTRUCTION_MS_PER_CHARACTER = 12;
  var MAX_INSTRUCTION_REVEAL_MS = 1600;

  var STEP_COPY = {
    movement: {
      title: "Driving controls",
      description: "The arrow keys and WASD control your car.",
      action: "Use the keyboard to drive away from your starting point.",
    },
    airdrop: {
      title: "Airdrops",
      description: "The transparent purple cylinder marks an airdrop. Everyone in the airdrop area receives a {bonus} bonus.",
      action: "Follow the arrow into the purple airdrop before it expires.",
    },
    overview_map: {
      title: "The overview map",
      description: "The overview map in the upper right shows a wider area around your car.",
      action: "Find your car on the map.",
    },
    airplane_sighting: {
      title: "Airplane sightings",
      description: "Squares on the overview map mark airplane sightings. When no landing zone is visible, sightings can help you tell where one may appear. White means low confidence; red means high confidence.",
      action: "Follow the arrow to the highlighted square.",
    },
    landing_zone_medium: {
      title: "Possible landing zones",
      description: "Landing zones are your most important clue for finding airdrops. Yellow polygons mark possible landing zones.",
      action: "Follow the arrow into the yellow zone.",
    },
    landing_zone_high: {
      title: "Likely landing zones",
      description: "Red polygons mark likely landing zones.",
      action: "Follow the arrow into the red zone.",
    },
    other_car: {
      title: "Other drivers",
      description: "Other cars may move through the same space. They **cannot** take away bonuses from you.",
      action: "Watch the other car move.",
    },
    autonomous_car: {
      title: "Autonomous cars",
      description: "White cars with a roof camera drive on their own. They can collect airdrops.",
      action: "Watch the autonomous car move.",
    },
    advice: {
      title: "Suggested direction",
      description: "During the game, this arrow will suggest a direction to drive.",
      action: "Follow the arrow to the marked spot.",
    },
  };

  function createTextReveal(element) {
    if (!element) return { show: function () {}, update: function () {} };
    // Announce the full copy once. The hidden suffix reserves space as it types.
    var announcement = document.createElement("span");
    announcement.className = "visually-hidden";
    var visual = document.createElement("span");
    visual.setAttribute("aria-hidden", "true");
    element.replaceChildren(announcement, visual);
    var segments = [];
    var length = 0;
    var startedAt = 0;
    var msPerCharacter = INSTRUCTION_MS_PER_CHARACTER;
    var shown = 0;

    function update(now) {
      if (shown === length) return;
      var elapsed = Math.max(0, now - startedAt);
      var next = Math.min(length, 1 + Math.floor(elapsed / msPerCharacter));
      if (shown === next) return;
      segments.forEach(function (segment) {
        var count = Math.max(0, Math.min(next - segment.offset, segment.characters.length));
        if (count === segment.shown) return;
        segment.visible.data = segment.characters.slice(0, count).join("");
        segment.pending.textContent = segment.characters.slice(count).join("");
        segment.shown = count;
      });
      shown = next;
    }

    return {
      show: function (text, now) {
        visual.replaceChildren();
        length = 0;
        segments = text.split(/(\*\*[^*]+\*\*)/).filter(Boolean).map(function (part) {
          var bold = part.startsWith("**") && part.endsWith("**");
          var content = bold ? part.slice(2, -2) : part;
          var run = bold ? document.createElement("strong") : visual;
          if (bold) visual.append(run);
          var visible = document.createTextNode("");
          var pending = document.createElement("span");
          pending.style.visibility = "hidden";
          pending.textContent = content;
          run.append(visible, pending);
          var characters = Array.from(content);
          var segment = { characters: characters, offset: length, visible: visible, pending: pending, shown: 0 };
          length += characters.length;
          return segment;
        });
        announcement.textContent = segments.map(function (segment) {
          return segment.characters.join("");
        }).join("");
        startedAt = now;
        msPerCharacter = Math.min(
          INSTRUCTION_MS_PER_CHARACTER,
          MAX_INSTRUCTION_REVEAL_MS / Math.max(1, length)
        );
        shown = -1;
        update(now);
      },
      update: update,
    };
  }

  function createGameTutorial(options) {
    var config = options.config || {};
    var steps = (config.steps || []).slice();
    var stepIndex = 0;
    var stepStartedAt = performance.now();
    var completedSteps = [];
    var stepElapsedMs = {};
    var readingDurationMs = Number(config.reading_duration_ms || 10000);
    var overviewPlayDurationMs = Number(
      config.overview_play_duration_ms || 4000
    );
    var carDemoPlayDurationMs = Number(config.car_demo_play_duration_ms || 10000);
    var panel = document.getElementById("tutorial-panel");
    var progress = document.getElementById("tutorial-progress");
    var title = document.getElementById("tutorial-title");
    var description = createTextReveal(document.getElementById("tutorial-description"));
    var action = document.getElementById("tutorial-action");
    var actionCopy = createTextReveal(action);
    var driveKeys = document.getElementById("tutorial-drive-keys");
    var timer = document.getElementById("tutorial-timer");
    var gameCountdown = document.getElementById("game-countdown");
    var continueButton = document.getElementById("tutorial-continue");
    var toolbarReveals = {
      "overview_map": ["participant-legend"],
      "airdrop": ["bonus-display", "airdrop-legend"],
      "airplane_sighting": ["sighting-legend"],
      "landing_zone_medium": ["landing-zone-legend", "medium-zone-legend"],
      "landing_zone_high": ["high-zone-legend"],
      "other_car": ["other-drivers-legend"],
      "autonomous_car": ["other-drivers-legend"],
    };
    var overviewMap = document.getElementById("overview-map");
    var overviewLabel = document.getElementById("overview-label");
    var overviewZoomKeys = document.getElementById("overview-zoom-keys");
    function currentStep() {
      return steps[stepIndex] || null;
    }

    function elapsed(now) {
      return Math.max(0, now - stepStartedAt);
    }

    function playElapsed(now) {
      return Math.max(0, elapsed(now) - readingDurationMs);
    }

    function isObserving(now) {
      return currentStep() != null && elapsed(now) < readingDurationMs;
    }

    function renderCopy() {
      var step = currentStep();
      var copy = STEP_COPY[step];
      if (!copy) return;
      if (panel) {
        panel.dataset.step = step;
        panel.dataset.condition = options.condition;
      }
      if (progress) {
        progress.textContent =
          "Step " + String(stepIndex + 1) + " of " + String(steps.length);
      }
      if (title) title.textContent = copy.title;
      description.show(
        copy.description.replace(
          "{bonus}",
          "$" + Number(options.bonus || 0).toFixed(2)
        ),
        stepStartedAt
      );
      if (driveKeys) {
        driveKeys.classList.toggle("hidden", step !== "movement");
      }
      if (continueButton) continueButton.classList.add("hidden");
      if (overviewMap) {
        overviewMap.classList.toggle("tutorial-hidden", step === "movement");
      }
      if (overviewLabel) {
        overviewLabel.classList.toggle("tutorial-hidden", step === "movement");
      }
      if (overviewZoomKeys) {
        overviewZoomKeys.classList.toggle(
          "tutorial-hidden",
          step === "movement"
        );
      }
      (toolbarReveals[step] || []).forEach(function (id) {
        document.getElementById(id)?.classList.remove("tutorial-unrevealed");
      });
    }

    function update(now) {
      var step = currentStep();
      var stepElapsed = elapsed(now);
      var observing = isObserving(now);
      var isCarDemo = step === "other_car" || step === "autonomous_car";
      var carDemoEndMs = readingDurationMs + carDemoPlayDurationMs;
      if (panel) panel.classList.toggle("observing", observing);
      options.canvas.dataset.tutorialFrozen = String(observing);
      description.update(now);
      var actionText = STEP_COPY[step]?.action;
      if (action && !observing && actionText) {
        if (action.hidden) {
          action.hidden = false;
          actionCopy.show(actionText, now);
        }
        actionCopy.update(now);
      }
      if (!observing && stepIndex === steps.length - 1) {
        gameCountdown?.classList.remove("tutorial-unrevealed");
      }
      if (timer) {
        if (isCarDemo) {
          var demoRemaining = Math.max(
            0,
            Math.ceil((carDemoEndMs - stepElapsed) / 1000)
          );
          var label = steps[stepIndex + 1] ? "Next step in " : "Tutorial ends in ";
          timer.textContent = label + String(demoRemaining) + " s";
          timer.classList.remove("hidden");
        } else if (observing) {
          var introRemaining = Math.max(
            0,
            Math.ceil((readingDurationMs - stepElapsed) / 1000)
          );
          timer.textContent = String(introRemaining) + "s";
          timer.classList.remove("hidden");
        } else {
          timer.classList.add("hidden");
        }
      }
      if (options.onFocusChange) {
        options.onFocusChange(step, observing);
      }
      if (isCarDemo && stepElapsed >= carDemoEndMs) {
        return "advance";
      }
      if (
        step === "overview_map" &&
        stepElapsed >= readingDurationMs + overviewPlayDurationMs
      ) {
        return "advance";
      }
      return null;
    }

    function playStepTransitionSound() {
      var audio = new Audio(STEP_TRANSITION_SOUND_URL);
      var playback = audio.play();
      if (playback && typeof playback.catch === "function") {
        playback.catch(function () {});
      }
    }

    function advance(now) {
      var step = currentStep();
      if (!step) return;
      completedSteps.push(step);
      stepElapsedMs[step] = Math.max(0, Math.round(elapsed(now)));
      stepIndex += 1;
      stepStartedAt = now;
      if (action) action.hidden = true;
      if (options.onStepChanged) {
        options.onStepChanged(currentStep(), now);
      }
      if (stepIndex >= steps.length) {
        if (panel) panel.dataset.step = "complete";
        if (options.onComplete) options.onComplete(now);
        return;
      }
      playStepTransitionSound();
      renderCopy();
    }

    renderCopy();

    return {
      advance: advance,
      completedSteps: function () {
        return completedSteps.slice();
      },
      currentStep: currentStep,
      elapsed: elapsed,
      isObserving: isObserving,
      playElapsed: playElapsed,
      stepElapsedMs: function () {
        return Object.assign({}, stepElapsedMs);
      },
      update: update,
    };
  }

  root.GameTutorial = {
    create: createGameTutorial,
  };
})(window);
