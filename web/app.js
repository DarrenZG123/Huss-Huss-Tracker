// HUSS HUSS tracker in the browser: the camera, pose tracking, HUD and pops.
// Detection lives in detector.js and the sound in sounds.js.
import {
  FilesetResolver,
  PoseLandmarker,
} from "https://cdn.jsdelivr.net/npm/@mediapipe/tasks-vision@1.4.0/vision_bundle.mjs";
import { Hand, COMBO_S, SHOULDER_M } from "./detector.js";
import { HussSound } from "./sounds.js";

const WASM = "https://cdn.jsdelivr.net/npm/@mediapipe/tasks-vision@1.4.0/wasm";
const MODEL =
  "https://storage.googleapis.com/mediapipe-models/pose_landmarker/pose_landmarker_lite/float16/latest/pose_landmarker_lite.task";

const METER_MAX = 10;
const POP_LIFE_S = 1.0;
// How sure the model must be that a shoulder or wrist is in view. Kept low:
// close to a phone, swipes run right to the edge of the frame.
const MIN_VISIBLE = 0.3;
const L_SHOULDER = 11;
const R_SHOULDER = 12;
const HAND_POINTS = { Left: [15, 17, 19, 21], Right: [16, 18, 20, 22] }; // wrist, pinky, index, thumb
const HAND_COLORS = { Left: "#54dea0", Right: "#b084fa" };
const POP_COLORS = ["#5ce8a8", "#46acf0", "#fac82a", "#ff78be"];
const OUTLINE = "#1a2230";

// ?src=clip.mp4 runs on a video file instead of the camera (for testing).
const params = new URLSearchParams(location.search);
const testSource = params.get("src");
// How hard a HUSS is: wrist speed (shoulder widths/s) and how far the swipe
// travels (shoulder widths). Phones default to Easy: you're closer, the frame
// is narrow and swipes run off its edges.
const LEVELS = {
  EASY: { threshold: 3.0, dist: 0.55 },
  NORMAL: { threshold: 4.0, dist: 0.8 },
  HARD: { threshold: 5.5, dist: 1.0 },
};
const SAVED = "huss.sensitivity";
const onPhone = matchMedia("(pointer: coarse)").matches;
let level = readSaved() || (onPhone ? "EASY" : "NORMAL");
const urlThreshold = Number(params.get("threshold")) || 0;
const setting = () => ({ ...LEVELS[level], ...(urlThreshold && { threshold: urlThreshold }) });

const $ = (id) => document.getElementById(id);
const video = $("video");
const canvas = $("canvas");
const ctx = canvas.getContext("2d");
const sound = new HussSound(["sounds/huss_1.wav", "sounds/huss_2.wav", "sounds/huss_3.wav"]);

const hands = {};
function makeHands() {
  const { threshold, dist } = setting();
  for (const name of ["Left", "Right"]) hands[name] = new Hand(name, threshold, dist);
  $("tick").style.left = `${(threshold / METER_MAX) * 100}%`;
  $("level").textContent = level;
}
makeHands();
const state = {
  total: 0,
  combo: 0,
  best: 0,
  lastHuss: -9,
  meter: 0,
  fps: 0,
  lastDetect: 0,
  lastVideoTime: -1,
  boxes: [], // what to draw for each hand: {name, points, shoulder}
  pops: [],
  tracking: false,
};

let landmarker = null;
// Start loading the model straight away, while the start screen is up.
const landmarkerReady = loadLandmarker().catch((err) => {
  console.error(err);
  showError("Couldn't load the pose model. Check your connection and reload.");
});

async function loadLandmarker() {
  const files = await FilesetResolver.forVisionTasks(WASM);
  const options = (delegate) => ({
    baseOptions: { modelAssetPath: MODEL, delegate },
    runningMode: "VIDEO",
    numPoses: 1,
    minPoseDetectionConfidence: 0.5,
    minTrackingConfidence: 0.5,
  });
  try {
    landmarker = await PoseLandmarker.createFromOptions(files, options("GPU"));
  } catch {
    landmarker = await PoseLandmarker.createFromOptions(files, options("CPU"));
  }
}

// ---------------------------------------------------------------- start

$("go").addEventListener("click", start);

async function start() {
  const go = $("go");
  go.disabled = true;
  go.textContent = "Starting...";
  sound.unlock(); // must happen inside this tap, before any await
  sound.start().catch((err) => console.error("Sound is off:", err));
  try {
    if (testSource) {
      video.src = testSource;
      video.loop = true;
    } else {
      video.srcObject = await navigator.mediaDevices.getUserMedia({
        video: {
          facingMode: "user",
          width: { ideal: 1280 },
          height: { ideal: 720 },
          frameRate: { ideal: 30 },
        },
        audio: false,
      });
    }
    await video.play();
    sound.resume(); // starting the camera can pause audio on iPhones
  } catch (err) {
    console.error(err);
    go.disabled = false;
    go.textContent = "Try again";
    showError(
      err.name === "NotAllowedError"
        ? "Camera access was blocked. Allow it in your browser's site settings, then try again."
        : "Couldn't start the camera. Is another app using it?",
    );
    return;
  }
  go.textContent = "Loading pose model...";
  await landmarkerReady;
  if (!landmarker) return;
  $("start").hidden = true;
  $("hud").hidden = false;
  requestAnimationFrame(frame);
}

function showError(text) {
  const note = $("note");
  note.textContent = text;
  note.style.color = "#ffbe78";
}

// ---------------------------------------------------------------- the loop

function frame() {
  requestAnimationFrame(frame);
  if (video.readyState < 2) return;
  const now = performance.now() / 1000;
  fitCanvas();
  const view = coverTransform();

  if (video.currentTime !== state.lastVideoTime) {
    state.lastVideoTime = video.currentTime;
    const result = landmarker.detectForVideo(video, performance.now());
    track(result, now, view);
    const dt = now - state.lastDetect;
    if (state.lastDetect && dt > 0) state.fps = state.fps ? state.fps * 0.9 + (1 / dt) * 0.1 : 1 / dt;
    state.lastDetect = now;
  }

  const speedNow = Math.max(hands.Left.speed, hands.Right.speed);
  state.meter = Math.max(speedNow, state.meter * 0.85); // falls back smoothly

  draw(now, view);
  updateHud(now);
}

function fitCanvas() {
  const dpr = Math.min(window.devicePixelRatio || 1, 2);
  const w = Math.round(window.innerWidth * dpr);
  const h = Math.round(window.innerHeight * dpr);
  if (canvas.width !== w || canvas.height !== h) {
    canvas.width = w;
    canvas.height = h;
  }
}

/** Where the video sits on the canvas when it covers it, mirrored like a selfie. */
function coverTransform() {
  const vw = video.videoWidth;
  const vh = video.videoHeight;
  const scale = Math.max(canvas.width / vw, canvas.height / vh);
  return {
    vw,
    vh,
    scale,
    dx: (canvas.width - vw * scale) / 2,
    dy: (canvas.height - vh * scale) / 2,
    // A landmark (0..1 of the video) to canvas pixels, mirrored.
    toCanvas: (lm) => [
      (canvas.width - vw * scale) / 2 + (1 - lm.x) * vw * scale,
      (canvas.height - vh * scale) / 2 + lm.y * vh * scale,
    ],
  };
}

function track(result, now, view) {
  state.boxes = [];
  state.tracking = false;
  const lms = result.landmarks?.[0];
  if (lms) {
    // In video pixels (mirrored) so shoulder widths come out the same any size.
    const px = (i) => [(1 - lms[i].x) * view.vw, lms[i].y * view.vh];
    const vis = (i) => lms[i].visibility ?? 1;
    const ls = px(L_SHOULDER);
    const rs = px(R_SHOULDER);
    const shoulder = Math.hypot(ls[0] - rs[0], ls[1] - rs[1]);
    if (Math.min(vis(L_SHOULDER), vis(R_SHOULDER)) > MIN_VISIBLE && shoulder > 20) {
      state.tracking = true;
      const mid = [(ls[0] + rs[0]) / 2, (ls[1] + rs[1]) / 2];
      for (const [name, idx] of Object.entries(HAND_POINTS)) {
        const hand = hands[name];
        if (vis(idx[0]) < MIN_VISIBLE) {
          hand.reset(); // can't see this wrist clearly
          continue;
        }
        // Relative to the shoulders and in shoulder widths,
        // so leaning and distance don't matter.
        const wrist = px(idx[0]);
        const x = (wrist[0] - mid[0]) / shoulder;
        const y = (wrist[1] - mid[1]) / shoulder;
        const raised = y < 1.3; // roughly chest height or above
        const shoulderOnCanvas = shoulder * view.scale;
        state.boxes.push({ name, points: idx.map((i) => view.toCanvas(lms[i])), shoulder: shoulderOnCanvas });
        const hit = hand.update(now, x, raised);
        if (hit) huss(name, hit, view.toCanvas(lms[idx[0]]), shoulderOnCanvas, now);
      }
    }
  }
  if (!state.tracking) for (const hand of Object.values(hands)) hand.reset();
}

function huss(name, { speed, direction }, wrist, shoulder, now) {
  state.total += 1;
  state.combo = now - state.lastHuss < COMBO_S ? state.combo + 1 : 1;
  state.lastHuss = now;
  state.best = Math.max(state.best, speed);
  const { slowed } = sound.play();

  const side = direction > 0 ? "right" : "left";
  let line = `#${state.total} ${name.toUpperCase()} HAND, ${side.toUpperCase()} SWIPE / ${speed.toFixed(1)} SHOULDERS/S / ~${(speed * SHOULDER_M).toFixed(1)} M/S`;
  if (slowed) line += " / SLOWED + REVERB";
  $("last").textContent = line;
  $("last").hidden = false;

  const combo = state.combo;
  const word = combo < 2 ? "HUSS" : combo === 2 ? "HUSS HUSS" : `HUSS x${combo}`;
  const x = clamp(wrist[0] + direction * shoulder * 0.9, canvas.width * 0.15, canvas.width * 0.85);
  const y = clamp(wrist[1] - shoulder * 0.3, canvas.height * 0.2, canvas.height * 0.75);
  state.pops.push({
    word,
    x,
    y,
    start: now,
    color: POP_COLORS[Math.floor(Math.random() * POP_COLORS.length)],
    angle: ((Math.random() * 36 - 18) * Math.PI) / 180,
    size: Math.min(canvas.width, canvas.height) * (combo < 3 ? 0.11 : 0.13),
  });
}

// ---------------------------------------------------------------- drawing

function draw(now, view) {
  ctx.save();
  ctx.translate(canvas.width, 0);
  ctx.scale(-1, 1); // mirrored like a selfie
  ctx.drawImage(video, canvas.width - view.dx - view.vw * view.scale, view.dy, view.vw * view.scale, view.vh * view.scale);
  ctx.restore();

  const unit = Math.min(canvas.width, canvas.height) / 720; // scale lines and labels with the screen
  for (const box of state.boxes) drawHandBox(box, unit);
  drawPops(now);
}

/** A labelled box around each hand (wrist, pinky, index and thumb points). */
function drawHandBox({ name, points, shoulder }, unit) {
  const color = HAND_COLORS[name];
  const cx = points.reduce((s, p) => s + p[0], 0) / points.length;
  const cy = points.reduce((s, p) => s + p[1], 0) / points.length;
  const spread = Math.max(...points.map((p) => Math.max(Math.abs(p[0] - cx), Math.abs(p[1] - cy))));
  const half = Math.max(spread * 1.5, shoulder * 0.33);
  const [x0, y0, x1, y1] = [cx - half, cy - half, cx + half, cy + half];

  ctx.strokeStyle = color;
  ctx.lineWidth = Math.max(1, unit);
  ctx.strokeRect(x0, y0, x1 - x0, y1 - y0);
  const arm = Math.max(10 * unit, half * 0.28);
  ctx.lineWidth = 3 * unit;
  ctx.lineCap = "round";
  for (const [x, y, dx, dy] of [[x0, y0, 1, 1], [x1, y0, -1, 1], [x0, y1, 1, -1], [x1, y1, -1, -1]]) {
    ctx.beginPath();
    ctx.moveTo(x + dx * arm, y);
    ctx.lineTo(x, y);
    ctx.lineTo(x, y + dy * arm);
    ctx.stroke();
  }

  const font = Math.round(13 * unit);
  ctx.font = `500 ${font}px ui-monospace, "SF Mono", Consolas, monospace`;
  const pad = 6 * unit;
  const tw = ctx.measureText(name).width;
  ctx.fillStyle = "rgba(20, 22, 24, 0.8)";
  ctx.fillRect(x0, y0 - font - pad * 2 - 2 * unit, tw + pad * 2, font + pad * 2);
  ctx.fillStyle = "#f5f5f5";
  ctx.textBaseline = "top";
  ctx.fillText(name, x0 + pad, y0 - font - pad - 2 * unit);
}

/** Each HUSS pops in, floats up and fades out over a second. */
function drawPops(now) {
  state.pops = state.pops.filter((p) => now - p.start < POP_LIFE_S);
  const unit = Math.min(canvas.width, canvas.height) / 720;
  for (const p of state.pops) {
    const age = (now - p.start) / POP_LIFE_S;
    const grow = Math.min(1, 0.55 + age * 4);
    const opacity = age < 0.55 ? 1 : 1 - (age - 0.55) / 0.45;
    ctx.save();
    ctx.globalAlpha = opacity;
    ctx.translate(p.x, p.y - age * 90 * unit);
    ctx.rotate(p.angle);
    ctx.scale(grow, grow);
    ctx.font = `900 ${p.size}px "Arial Black", Impact, system-ui, sans-serif`;
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    ctx.lineJoin = "round";
    ctx.lineWidth = p.size * 0.22;
    ctx.strokeStyle = OUTLINE;
    ctx.strokeText(p.word, 0, 0);
    ctx.fillStyle = p.color;
    ctx.fillText(p.word, 0, 0);
    ctx.restore();
  }
}

function updateHud(now) {
  const combo = now - state.lastHuss < COMBO_S ? state.combo : 0;
  $("stats").textContent = `HUSS ${String(state.total).padStart(2, "0")} / COMBO ${combo} / BEST ${state.best.toFixed(1)} SHOULDERS/S`;
  $("fps").textContent = `${state.fps.toFixed(1)} FPS`;
  $("meter").style.width = `${Math.min(state.meter / METER_MAX, 1) * 100}%`;
  const status = $("status");
  status.textContent = state.tracking ? "READY" : "STEP BACK: SHOW SHOULDERS + ARMS";
  status.classList.toggle("warn", !state.tracking);
  updateSoundButton();
}

// ---------------------------------------------------------------- controls

function toggleMute() {
  if (!sound.muted && !sound.running) {
    sound.unlock(); // "TAP FOR SOUND": this tap turns it on
    return;
  }
  sound.muted = !sound.muted;
  $("mute").setAttribute("aria-pressed", String(sound.muted));
}

function updateSoundButton() {
  const label = sound.muted ? "MUTED" : sound.running ? "SOUND ON" : "TAP FOR SOUND";
  const button = $("mute");
  if (button.textContent !== label) button.textContent = label;
  button.classList.toggle("attention", label === "TAP FOR SOUND");
}

// Phones pause audio when the camera starts, after calls, when the tab is
// hidden... Any tap, or coming back to the tab, tries to wake it again.
window.addEventListener("pointerdown", () => sound.resume());
document.addEventListener("visibilitychange", () => {
  if (!document.hidden) sound.resume();
});

function resetCount() {
  Object.assign(state, { total: 0, combo: 0, best: 0, lastHuss: -9 });
  $("last").hidden = true;
}

$("mute").addEventListener("click", toggleMute);
$("reset").addEventListener("click", resetCount);
$("level").addEventListener("click", () => {
  const names = Object.keys(LEVELS);
  level = names[(names.indexOf(level) + 1) % names.length];
  try {
    localStorage.setItem(SAVED, level);
  } catch {}
  makeHands();
});

function readSaved() {
  try {
    const saved = localStorage.getItem(SAVED);
    return saved in LEVELS ? saved : null;
  } catch {
    return null;
  }
}
window.addEventListener("keydown", (e) => {
  if (e.key === "m" || e.key === "M") toggleMute();
  if (e.key === "r" || e.key === "R") resetCount();
});

function clamp(v, lo, hi) {
  return Math.min(hi, Math.max(lo, v));
}
