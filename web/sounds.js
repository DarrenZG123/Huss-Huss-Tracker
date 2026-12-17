// The HUSS sound, a port of sounds.py.
// The husses play in order, then start over. At most MAX_VOICES play at once:
// a HUSS past that cuts off the oldest, so the newest swipe is always heard.
// One HUSS in five comes out slowed + reverb.

const MAX_VOICES = 2;
const FADE_S = 0.008; // quick fade on a cut-off huss, so it doesn't click
const SLOWED_CHANCE = 1 / 5;
const SLOW = 0.75; // playback speed; slower is also lower
const REVERB_S = 2.2; // how long the reverb tail rings
const WET = 0.8; // reverb level against the huss itself

export class HussSound {
  constructor(urls) {
    this.urls = urls;
    this.names = urls.map((u) => u.split("/").pop());
    this.ctx = null;
    this.buffers = [];
    this.next = 0;
    this.voices = []; // {gain, end, stopping}
    this.muted = false;
  }

  /** Call from a tap or click: browsers only allow audio after one. */
  async start() {
    if (this.ctx) return this.ctx.resume();
    this.ctx = new AudioContext();
    const ctx = this.ctx;
    this.buffers = await Promise.all(
      this.urls.map(async (url) => ctx.decodeAudioData(await (await fetch(url)).arrayBuffer())),
    );
    this.impulse = makeImpulse(ctx);
    // Two husses at once can add up past full scale; a limiter keeps it clean.
    this.out = ctx.createDynamicsCompressor();
    this.out.threshold.value = -3;
    this.out.ratio.value = 12;
    this.out.connect(ctx.destination);
  }

  /** Start the next huss in the cycle. Returns {name, slowed}. */
  play() {
    const slowed = Math.random() < SLOWED_CHANCE;
    const i = this.next;
    this.next = (i + 1) % this.urls.length;
    const result = { name: this.names[i], slowed };
    if (this.muted || !this.ctx || !this.buffers.length) return result;

    const ctx = this.ctx;
    const now = ctx.currentTime;
    this.voices = this.voices.filter((v) => v.end > now);
    const playing = this.voices.filter((v) => !v.stopping);
    while (playing.length >= MAX_VOICES) {
      const oldest = playing.shift(); // cut off the oldest
      oldest.stopping = true;
      oldest.gain.gain.setValueAtTime(oldest.gain.gain.value, now);
      oldest.gain.gain.linearRampToValueAtTime(0, now + FADE_S);
      oldest.end = now + FADE_S;
    }

    const buffer = this.buffers[i];
    const gain = ctx.createGain();
    gain.connect(this.out);
    const source = ctx.createBufferSource();
    source.buffer = buffer;
    source.connect(gain);
    let length = buffer.duration;
    if (slowed) {
      source.playbackRate.value = SLOW;
      const reverb = ctx.createConvolver();
      reverb.buffer = this.impulse;
      const wet = ctx.createGain();
      wet.gain.value = WET;
      source.connect(reverb).connect(wet).connect(gain);
      length = buffer.duration / SLOW + REVERB_S;
    }
    source.start(now);
    this.voices.push({ gain, end: now + length, stopping: false });
    return result;
  }
}

/** A synthetic hall: decaying noise, a bit different in each ear, darker as it rings. */
function makeImpulse(ctx) {
  const rate = ctx.sampleRate;
  const preDelay = Math.round(rate * 0.025);
  const n = Math.round(rate * REVERB_S);
  const ir = ctx.createBuffer(2, preDelay + n, rate);
  const k = 1 - Math.exp((-2 * Math.PI * 3500) / rate); // one-pole low-pass at 3.5 kHz
  for (let ch = 0; ch < 2; ch++) {
    const data = ir.getChannelData(ch);
    let lp = 0;
    for (let i = 0; i < n; i++) {
      const noise = Math.random() * 2 - 1;
      lp += k * (noise - lp);
      data[preDelay + i] = lp * Math.exp((-6.9 * i) / n); // 60 dB quieter by the end
    }
  }
  return ir;
}
