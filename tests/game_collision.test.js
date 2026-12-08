const test = require("node:test");
const assert = require("node:assert/strict");

const collision = require("../static/js/game_collision.js");

const lake = {
  name: "Test Lake",
  points: [[10, 10], [20, 10], [20, 20], [10, 20]],
  bounds: { minX: 10, minY: 10, maxX: 20, maxY: 20 },
};

test("movement bounds support a cheap broad-phase rejection", () => {
  assert.deepEqual(
    collision.movementBounds({ x: 8, y: 6 }, { x: 3, y: 12 }),
    { minX: 3, minY: 6, maxX: 8, maxY: 12 }
  );
  const unreadablePoint = {};
  Object.defineProperty(unreadablePoint, "0", {
    get() {
      throw new Error("narrow-phase geometry should not be read");
    },
  });
  assert.equal(
    collision.wouldHitLake(
      { x: 0, y: 0 },
      { x: 5, y: 5 },
      [{
        points: [unreadablePoint, unreadablePoint, unreadablePoint],
        bounds: lake.bounds,
      }]
    ),
    false
  );
});

test("an endpoint inside a lake is blocked", () => {
  assert.equal(
    collision.wouldHitLake({ x: 5, y: 15 }, { x: 15, y: 15 }, [lake]),
    true
  );
});

test("a swept segment cannot tunnel across a lake", () => {
  assert.equal(
    collision.wouldHitLake({ x: 5, y: 15 }, { x: 25, y: 15 }, [lake]),
    true
  );
});

test("a nearby segment that misses the lake is allowed", () => {
  assert.equal(
    collision.wouldHitLake({ x: 5, y: 9 }, { x: 25, y: 9 }, [lake]),
    false
  );
});

test("movement resolution retains the legal position on collision", () => {
  assert.deepEqual(
    collision.resolveMovement({ x: 5, y: 15 }, { x: 25, y: 15 }, [lake]),
    { x: 5, y: 15, hit: true }
  );
  assert.deepEqual(
    collision.resolveMovement({ x: 5, y: 5 }, { x: 6, y: 6 }, [lake]),
    { x: 6, y: 6, hit: false }
  );
});
