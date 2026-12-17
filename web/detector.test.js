// HUSS detection on made-up wrist paths, the same cases as tests/test_hand.py.
// Run: npm test (from web/)
import { test } from "node:test";
import assert from "node:assert/strict";
import { Hand } from "./detector.js";

const FPS = 30;
const HOLD = 0.4; // a short pause

/** Feed a path of [position, seconds to get there] moves; returns each HUSS's direction. */
function run(moves, threshold = 4.0) {
  const hand = new Hand("Right", threshold);
  let t = 0;
  let x = 0;
  const husses = [];
  for (const [target, seconds] of moves) {
    const steps = Math.max(1, Math.round(seconds * FPS));
    for (let i = 1; i <= steps; i++) {
      t += 1 / FPS;
      const hit = hand.update(t, x + ((target - x) * i) / steps, true);
      if (hit) husses.push(hit.direction);
    }
    x = target;
  }
  return husses;
}

test("a swipe is a huss", () => {
  assert.deepEqual(run([[0, HOLD], [1.2, 0.2], [1.2, HOLD]]), [1]);
});

test("going back into place is not", () => {
  assert.deepEqual(run([[0, HOLD], [1.2, 0.2], [1.2, HOLD], [0, 0.2], [0, HOLD]]), [1]);
});

test("going straight back is not", () => {
  assert.deepEqual(run([[0, HOLD], [1.2, 0.2], [0, 0.2], [0, HOLD]]), [1]);
});

test("swipe, return, swipe is two", () => {
  const moves = [[0, HOLD], [1.2, 0.2], [0, 0.25], [0, HOLD], [1.2, 0.2], [0, 0.25], [0, HOLD]];
  assert.deepEqual(run(moves), [1, 1]);
});

test("quick back and forth counts each swipe out", () => {
  const moves = [[0, HOLD], ...Array(3).fill([[1.2, 0.18], [0, 0.18]]).flat(), [0, HOLD]];
  assert.deepEqual(run(moves), [1, 1, 1]);
});

test("either direction works", () => {
  assert.deepEqual(run([[0, HOLD], [-1.2, 0.2], [-1.2, HOLD], [0, 0.2], [0, HOLD]]), [-1]);
});

test("a slow move is not", () => {
  assert.deepEqual(run([[0, HOLD], [1.2, 0.8], [1.2, HOLD]]), []);
});

test("a short flick is not", () => {
  assert.deepEqual(run([[0, HOLD], [0.5, 0.08], [0.5, HOLD]]), []);
});

test("a hand that never comes back can huss the other way later", () => {
  assert.deepEqual(run([[0, HOLD], [1.2, 0.2], [1.2, 2.5], [0, 0.2], [0, HOLD]]), [1, -1]);
});
