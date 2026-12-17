// HUSS detection, a port of Hand in huss_tracker.py. Keep the two in step.
// Distances are in shoulder widths, speeds in shoulder widths per second.

export const SHOULDER_M = 0.35; // a typical shoulder width, only for the rough m/s readout
export const MOVING = 1.5; // slower than this and a hand isn't sweeping
export const HUSS_DIST = 0.8; // how far a sweep has to travel
export const MAX_SWEEP_S = 0.6; // a sweep slower than this is a wave, not a HUSS
export const COOLDOWN_S = 0.3; // stops one jittery sweep counting twice
// After a HUSS the hand has to come back. Moving the other way doesn't count
// until it has come back this far from the furthest point it reached...
export const RETURN_DIST = 0.4;
export const RETURN_S = 2.0; // ...or this long has passed
export const COMBO_S = 0.9; // HUSSes closer together than this build a combo
export const GLITCH = 22.0; // faster than this is the tracker losing the wrist
export const DEFAULT_THRESHOLD = 4.0; // wrist speed for a HUSS

/** Follows one wrist and decides when it has made a HUSS. */
export class Hand {
  // dist is how far a sweep has to travel: the web version's sensitivity
  // setting changes it (the Python version always uses HUSS_DIST).
  constructor(name, threshold = DEFAULT_THRESHOLD, dist = HUSS_DIST) {
    this.name = name;
    this.threshold = threshold;
    this.dist = dist;
    this.history = []; // [time, sideways position], the last few frames
    this.speed = 0;
    this.lastHuss = -9;
    // The way back after a HUSS: its direction (0 when not returning), the
    // furthest point the HUSS reached, and when we stop waiting. Kept through
    // reset(), since a hand that drops out of view after a HUSS usually comes
    // back in on its way back.
    this.returnDir = 0;
    this.outX = 0;
    this.returnUntil = 0;
    this.endSweep();
  }

  endSweep() {
    this.direction = 0;
    this.startX = this.startT = this.peak = 0;
    this.counted = false;
  }

  reset() {
    this.history = [];
    this.speed = 0;
    this.endSweep();
  }

  /** Feed the wrist's sideways position; returns {speed, direction} on a HUSS. */
  update(t, x, raised) {
    this.history.push([t, x]);
    if (this.history.length > 6) this.history.shift();
    if (this.history.length < 3) return null;
    // Measured across two frames to smooth out jitter.
    const [t0, x0] = this.history[this.history.length - 3];
    if (t <= t0) return null;
    const velocity = (x - x0) / (t - t0);
    if (Math.abs(velocity) > GLITCH) {
      this.reset(); // the tracker jumped, nobody moves that fast
      return null;
    }
    this.speed = Math.abs(velocity);

    if (this.speed >= MOVING) {
      const direction = velocity > 0 ? 1 : -1;
      if (direction !== this.direction) {
        this.endSweep();
        this.direction = direction;
        this.startX = x0;
        this.startT = t0;
      }
      this.peak = Math.max(this.peak, this.speed);
    } else {
      this.endSweep();
    }

    if (this.returnDir) {
      const out = -this.returnDir; // the direction the HUSS went
      if (t > this.returnUntil) {
        this.returnDir = 0;
      } else {
        this.outX = out * Math.max(out * this.outX, out * x);
        if (this.direction === this.returnDir) this.counted = true; // the way back never counts
        if ((this.outX - x) * out >= RETURN_DIST) this.returnDir = 0; // back in place
      }
    }

    if (
      this.direction &&
      !this.counted &&
      raised &&
      Math.abs(x - this.startX) >= this.dist &&
      this.peak >= this.threshold &&
      t - this.startT <= MAX_SWEEP_S &&
      t - this.lastHuss >= COOLDOWN_S
    ) {
      this.counted = true;
      this.lastHuss = t;
      this.returnDir = -this.direction;
      this.outX = x;
      this.returnUntil = t + RETURN_S;
      return { speed: this.peak, direction: this.direction };
    }
    return null;
  }
}
