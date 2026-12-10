/* global performance */
(function (root) {
  "use strict";

  var STEP_TRANSITION_SOUND_URL = "/static/starting-alarm.mp3";

  var STEP_COPY = {
    movement: {
      title: "Learn to move your car",
      instruction: "Move away from your starting point using your keyboard.",
    },
    airdrop: {
      title: "Collect an airdrop",
      instruction: "The transparent purple cylinder marks an airdrop. Follow the arrows and drive into it, before it expires. Everyone in the airdrop area receives a {bonus} bonus.",
    },
    overview_map: {
      title: "Use the overview map",
      instruction: "The overview map in the upper right shows a wider area around your car. The bar shows what the map symbols mean.",
    },
    airplane_sighting: {
      title: "Drive to an airplane sighting",
      instruction: "Squares on the overview map mark airplane sightings. White means low confidence; red means high confidence. Follow the arrow and drive to the highlighted square.",
    },
    landing_zone_medium: {
      title: "Drive to a possible landing zone",
      instruction: "Yellow polygons mark possible landing zones. Follow the arrow and drive inside the highlighted yellow polygon.",
    },
    landing_zone_high: {
      title: "Drive to a likely landing zone",
      instruction: "Red polygons mark likely landing zones. Follow the arrow and drive inside the highlighted red polygon.",
    },
    other_car: {
      title: "Watch for other cars",
      instruction: "Other cars may move through the same space.",
    },
    autonomous_car: {
      title: "Watch for autonomous cars",
      instruction: "White cars with a roof camera drive on their own. They can collect airdrops.",
    },
    advice: {
      title: "Follow the suggested direction",
      instruction: "During the game, this arrow will suggest a direction to drive. For practice, follow it to the marked spot on the map.",
    },
  };

  function createGameTutorial(options) {
    var config = options.config || {};
    var steps = (config.steps || []).slice();
    var stepIndex = 0;
    var stepStartedAt = performance.now();
    var completedSteps = [];
    var stepElapsedMs = {};
    var introDurationMs = Number(config.intro_duration_ms || 5000);
    var overviewPlayDurationMs = Number(
      config.overview_play_duration_ms || 4000
    );
    var carDemoDurationMs = Number(config.car_demo_duration_ms || 15000);
    var panel = document.getElementById("tutorial-panel");
    var progress = document.getElementById("tutorial-progress");
    var title = document.getElementById("tutorial-title");
    var instruction = document.getElementById("tutorial-instruction");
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

    function isObserving(now) {
      return currentStep() != null && elapsed(now) < introDurationMs;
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
      if (instruction) {
        instruction.textContent = copy.instruction.replace(
          "{bonus}",
          "$" + Number(options.bonus || 0).toFixed(2)
        );
      }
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
      if (panel) panel.classList.toggle("observing", observing);
      options.canvas.dataset.tutorialFrozen = String(observing);
      if (!observing && stepIndex === steps.length - 1 &&
          gameCountdown?.classList.contains("tutorial-unrevealed")) {
        gameCountdown.classList.remove("tutorial-unrevealed");
        instruction?.append(" Time left shows the countdown in scored rounds.");
      }
      if (timer) {
        if (isCarDemo) {
          var demoRemaining = Math.max(
            0,
            Math.ceil((carDemoDurationMs - stepElapsed) / 1000)
          );
          var label = steps[stepIndex + 1] ? "Next step in " : "Tutorial ends in ";
          timer.textContent = label + String(demoRemaining) + " s";
          timer.classList.remove("hidden");
        } else if (observing) {
          var introRemaining = Math.max(
            0,
            Math.ceil((introDurationMs - stepElapsed) / 1000)
          );
          timer.textContent =
            "Read: " +
            String(introRemaining) +
            " s";
          timer.classList.remove("hidden");
        } else {
          timer.classList.add("hidden");
        }
      }
      if (options.onFocusChange) {
        options.onFocusChange(step, observing);
      }
      if (isCarDemo && stepElapsed >= carDemoDurationMs) {
        return "advance";
      }
      if (
        step === "overview_map" &&
        stepElapsed >= introDurationMs + overviewPlayDurationMs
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
