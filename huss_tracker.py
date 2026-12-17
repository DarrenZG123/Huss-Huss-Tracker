"""HUSS HUSS tracker.

Point a webcam at yourself, raise your hands and swipe one sideways across your
face. Fast enough and far enough, and that's a HUSS: it pops on screen and plays
a sound. Speeds are measured in shoulder widths per second, so it works the same
whether you stand close to the camera or far away.

    uv run huss_tracker.py                 # webcam 0
    uv run huss_tracker.py --camera 1      # another webcam
    uv run huss_tracker.py --video clip.mp4 --save out.mp4

Keys: Q or Esc quits, R resets the count, M mutes.
"""

import argparse
import random
import sys
import time
import urllib.request
from collections import deque
from dataclasses import dataclass
from pathlib import Path

import cv2
import mediapipe as mp
import numpy as np
from mediapipe.tasks.python import BaseOptions, vision

from sounds import HussSound

HERE = Path(__file__).parent
WINDOW = "HUSS HUSS Tracker"
MODEL_URL = (
    "https://storage.googleapis.com/mediapipe-models/pose_landmarker/"
    "pose_landmarker_{0}/float16/latest/pose_landmarker_{0}.task"
)

# Tuning. Distances are in shoulder widths, speeds in shoulder widths per second.
SHOULDER_M = 0.35  # a typical shoulder width, only for the rough m/s readout
MOVING = 1.5  # slower than this and a hand isn't sweeping
HUSS_DIST = 0.8  # how far a sweep has to travel
MAX_SWEEP_S = 0.6  # a sweep slower than this is a wave, not a HUSS
COOLDOWN_S = 0.3  # stops one jittery sweep counting twice
# After a HUSS the hand has to come back. Moving the other way doesn't count
# until it has come back this far from the furthest point it reached...
RETURN_DIST = 0.4
RETURN_S = 2.0  # ...or this long has passed
COMBO_S = 0.9  # HUSSes closer together than this build a combo
GLITCH = 22.0  # faster than this is the tracker losing the wrist, not a swipe
METER_MAX = 10.0
POP_LIFE_S = 1.0

# Pose landmark indices (MediaPipe's numbering).
NOSE, L_SHOULDER, R_SHOULDER = 0, 11, 12
HAND_POINTS = {"Left": (15, 17, 19, 21), "Right": (16, 18, 20, 22)}  # wrist, pinky, index, thumb

# Colors are BGR.
WHITE = (245, 245, 245)
PANEL = (24, 22, 20)
BORDER = (95, 92, 90)
HAND_COLORS = {"Left": (160, 222, 84), "Right": (250, 132, 176)}
METER = (44, 190, 250)
POP_COLORS = [(168, 232, 92), (240, 172, 70), (42, 200, 250), (190, 120, 255)]
FONT = cv2.FONT_HERSHEY_SIMPLEX


# ---------------------------------------------------------------- detection


class Hand:
    """Follows one wrist and decides when it has made a HUSS."""

    def __init__(self, name, threshold):
        self.name = name
        self.threshold = threshold
        self.history = deque(maxlen=6)  # (time, sideways position)
        self.speed = 0.0
        self.last_huss = -9.0
        # The way back after a HUSS: its direction (0 when not returning),
        # the furthest point the HUSS reached, and when we stop waiting.
        # Kept through reset(), since a hand that drops out of view after
        # a HUSS usually comes back in on its way back.
        self.return_dir = 0
        self.out_x = self.return_until = 0.0
        self._end_sweep()

    def _end_sweep(self):
        self.direction = 0
        self.start_x = self.start_t = self.peak = 0.0
        self.counted = False

    def reset(self):
        self.history.clear()
        self.speed = 0.0
        self._end_sweep()

    def update(self, t, x, raised):
        """Feed the wrist's sideways position; returns (speed, direction) on a HUSS."""
        self.history.append((t, x))
        if len(self.history) < 3:
            return None
        # Measured across two frames to smooth out jitter.
        t0, x0 = self.history[-3]
        if t <= t0:
            return None
        velocity = (x - x0) / (t - t0)
        if abs(velocity) > GLITCH:  # the tracker jumped, nobody moves that fast
            self.reset()
            return None
        self.speed = abs(velocity)

        if self.speed >= MOVING:
            direction = 1 if velocity > 0 else -1
            if direction != self.direction:
                self._end_sweep()
                self.direction, self.start_x, self.start_t = direction, x0, t0
            self.peak = max(self.peak, self.speed)
        else:
            self._end_sweep()

        if self.return_dir:
            out = -self.return_dir  # the direction the HUSS went
            if t > self.return_until:
                self.return_dir = 0
            else:
                self.out_x = out * max(out * self.out_x, out * x)
                if self.direction == self.return_dir:
                    self.counted = True  # the way back never counts
                if (self.out_x - x) * out >= RETURN_DIST:
                    self.return_dir = 0  # back in place, ready for the next one

        if (
            self.direction
            and not self.counted
            and raised
            and abs(x - self.start_x) >= HUSS_DIST
            and self.peak >= self.threshold
            and t - self.start_t <= MAX_SWEEP_S
            and t - self.last_huss >= COOLDOWN_S
        ):
            self.counted = True
            self.last_huss = t
            self.return_dir, self.out_x, self.return_until = -self.direction, x, t + RETURN_S
            return self.peak, self.direction
        return None


# ---------------------------------------------------------------- drawing


def blend_rect(img, x0, y0, x1, y1, color, alpha):
    h, w = img.shape[:2]
    x0, y0, x1, y1 = max(0, x0), max(0, y0), min(w, x1), min(h, y1)
    if x1 <= x0 or y1 <= y0:
        return
    roi = img[y0:y1, x0:x1]
    roi[:] = (roi * (1 - alpha) + np.array(color) * alpha).astype(np.uint8)


def tag(img, x, y, text, scale=0.45, color=WHITE, anchor="left"):
    """A small dark label with a hairline border, like a HUD readout."""
    (tw, th), _ = cv2.getTextSize(text, FONT, scale, 1)
    pad_x, pad_y = 9, 7
    if anchor == "right":
        x -= tw + pad_x * 2
    blend_rect(img, x, y, x + tw + pad_x * 2, y + th + pad_y * 2, PANEL, 0.78)
    cv2.rectangle(img, (x, y), (x + tw + pad_x * 2, y + th + pad_y * 2), BORDER, 1)
    cv2.putText(img, text, (x + pad_x, y + th + pad_y), FONT, scale, color, 1, cv2.LINE_AA)
    return x, y + th + pad_y * 2


def draw_hand_box(img, name, points, shoulder_px):
    """A labelled box around each hand (wrist, pinky, index and thumb points)."""
    color = HAND_COLORS[name]
    center = points.mean(axis=0)
    half = max(np.abs(points - center).max() * 1.5, shoulder_px * 0.33)
    x0, y0 = (center - half).astype(int)
    x1, y1 = (center + half).astype(int)
    cv2.rectangle(img, (x0, y0), (x1, y1), color, 1, cv2.LINE_AA)
    arm = max(10, int(half * 0.28))
    for cx, cy, dx, dy in ((x0, y0, 1, 1), (x1, y0, -1, 1), (x0, y1, 1, -1), (x1, y1, -1, -1)):
        cv2.line(img, (cx, cy), (cx + dx * arm, cy), color, 3, cv2.LINE_AA)
        cv2.line(img, (cx, cy), (cx, cy + dy * arm), color, 3, cv2.LINE_AA)
    (tw, th), _ = cv2.getTextSize(name, FONT, 0.42, 1)
    blend_rect(img, x0, y0 - th - 14, x0 + tw + 14, y0 - 2, PANEL, 0.8)
    cv2.putText(img, name, (x0 + 7, y0 - 8), FONT, 0.42, WHITE, 1, cv2.LINE_AA)


def draw_meter(img, x, y, speed, threshold, w=240, h=12):
    """The wrist speed bar, with a tick where a HUSS starts."""
    tag(img, x, y - 30, "WRIST SPEED", 0.4)
    blend_rect(img, x, y, x + w, y + h, PANEL, 0.75)
    fill = int(w * min(speed / METER_MAX, 1))
    if fill:
        blend_rect(img, x, y, x + fill, y + h, METER, 0.95)
    mark = x + int(w * threshold / METER_MAX)
    cv2.line(img, (mark, y - 4), (mark, y + h + 4), WHITE, 2)
    cv2.rectangle(img, (x, y), (x + w, y + h), BORDER, 1)


@dataclass
class Pop:
    """One HUSS: floats up and fades out over a second."""

    sprite: np.ndarray
    mask: np.ndarray
    x: float
    y: float
    start: float


def render_word(text, color, angle, size=2.4):
    """Chunky outlined text, rotated, as an image plus a 0..1 mask."""
    thick = max(3, int(size * 2.2))
    outline = thick + int(size * 4)
    (tw, th), base = cv2.getTextSize(text, cv2.FONT_HERSHEY_DUPLEX, size, outline)
    pad = outline * 2
    w, h = tw + pad * 2, th + base + pad * 2
    side = int(np.hypot(w, h))  # room to rotate without clipping
    sprite = np.zeros((side, side, 3), np.uint8)
    mask = np.zeros((side, side), np.uint8)
    org = ((side - tw) // 2, (side + th) // 2)
    for target, outline_color, fill_color in ((sprite, (48, 34, 26), color), (mask, 255, 255)):
        cv2.putText(target, text, org, cv2.FONT_HERSHEY_DUPLEX, size, outline_color, outline, cv2.LINE_AA)
        cv2.putText(target, text, org, cv2.FONT_HERSHEY_DUPLEX, size, fill_color, thick, cv2.LINE_AA)
    turn = cv2.getRotationMatrix2D((side / 2, side / 2), angle, 1)
    sprite = cv2.warpAffine(sprite, turn, (side, side))
    mask = cv2.warpAffine(mask, turn, (side, side)).astype(np.float32) / 255
    return sprite, mask


def paste(img, sprite, mask, cx, cy, opacity):
    sh, sw = mask.shape
    x0, y0 = int(cx - sw / 2), int(cy - sh / 2)
    h, w = img.shape[:2]
    ix0, iy0, ix1, iy1 = max(0, x0), max(0, y0), min(w, x0 + sw), min(h, y0 + sh)
    if ix1 <= ix0 or iy1 <= iy0:
        return
    s = sprite[iy0 - y0 : iy1 - y0, ix0 - x0 : ix1 - x0]
    a = mask[iy0 - y0 : iy1 - y0, ix0 - x0 : ix1 - x0, None] * opacity
    roi = img[iy0:iy1, ix0:ix1]
    roi[:] = (roi * (1 - a) + s * a).astype(np.uint8)


def draw_pops(img, pops, now):
    pops[:] = [p for p in pops if now - p.start < POP_LIFE_S]
    for p in pops:
        age = (now - p.start) / POP_LIFE_S
        grow = min(1.0, 0.55 + age * 4)  # quick pop-in
        sprite, mask = p.sprite, p.mask
        if grow < 1:
            size = (int(mask.shape[1] * grow), int(mask.shape[0] * grow))
            sprite, mask = cv2.resize(sprite, size), cv2.resize(mask, size)
        opacity = 1.0 if age < 0.55 else 1 - (age - 0.55) / 0.45
        paste(img, sprite, mask, p.x, p.y - age * 90, opacity)


# ---------------------------------------------------------------- the app


def load_model(kind):
    path = HERE / "models" / f"pose_landmarker_{kind}.task"
    if not path.exists():
        path.parent.mkdir(exist_ok=True)
        print(f"Downloading the {kind} pose model (one time)...")
        tmp = path.with_suffix(".part")
        urllib.request.urlretrieve(MODEL_URL.format(kind), tmp)
        tmp.replace(path)
    options = vision.PoseLandmarkerOptions(
        base_options=BaseOptions(model_asset_path=str(path)),
        running_mode=vision.RunningMode.VIDEO,
        min_pose_detection_confidence=0.5,
        min_tracking_confidence=0.5,
    )
    return vision.PoseLandmarker.create_from_options(options)


def open_source(args):
    if args.video:
        cap = cv2.VideoCapture(args.video)
    else:
        # On Windows, Media Foundation gives 30 fps at 720p. DirectShow often
        # falls back to the webcam's uncompressed mode, which manages about 4.
        backends = [cv2.CAP_MSMF, cv2.CAP_DSHOW] if sys.platform == "win32" else [cv2.CAP_ANY]
        for backend in backends:
            cap = cv2.VideoCapture(args.camera, backend)
            if cap.isOpened():
                break
        cap.set(cv2.CAP_PROP_FRAME_WIDTH, 1280)
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 720)
        cap.set(cv2.CAP_PROP_FPS, 30)
    if not cap.isOpened():
        what = args.video or f"camera {args.camera}"
        sys.exit(f"Couldn't open {what}. Try --camera 1, or check camera permissions.")
    return cap


def main():
    parser = argparse.ArgumentParser(description="Swipe a hand across your face. HUSS.")
    parser.add_argument("--camera", type=int, default=0, help="webcam index (default 0)")
    parser.add_argument("--video", help="run on a video file instead of the webcam")
    parser.add_argument("--save", help="also record the overlay to this .mp4")
    parser.add_argument("--model", choices=("lite", "full", "heavy"), default="lite",
                        help="pose model: lite is fastest, heavy is most accurate")
    parser.add_argument("--threshold", type=float, default=4.0,
                        help="wrist speed for a HUSS, in shoulder widths/s (default 4)")
    parser.add_argument("--width", type=int, default=1280, help="window width in pixels")
    parser.add_argument("--no-mirror", action="store_true", help="don't flip like a selfie")
    parser.add_argument("--mute", action="store_true", help="no sound")
    parser.add_argument("--headless", action="store_true", help="no window (with --video)")
    args = parser.parse_args()

    cap = open_source(args)
    landmarker = load_model(args.model)
    sound = HussSound(muted=args.mute or args.headless)
    mirror = not args.no_mirror and not args.video
    file_fps = cap.get(cv2.CAP_PROP_FPS) or 30

    hands = {name: Hand(name, args.threshold) for name in HAND_POINTS}
    pops, combo, total, best, last_huss = [], 0, 0, 0.0, -9.0
    fps, last_tick, frame_no, meter = 0.0, time.perf_counter(), 0, 0.0
    started = time.monotonic()
    writer = None

    if not args.headless:
        cv2.namedWindow(WINDOW, cv2.WINDOW_NORMAL)
    print("Raise your hands and swipe across your face. Q or Esc to quit.")
    if sound.custom:
        print(f"Using {len(sound.clips)} sound(s) from sounds/.")

    while True:
        ok, frame = cap.read()
        if not ok:
            if args.video:
                break
            continue
        frame_no += 1
        # Video files keep their own clock so results don't depend on speed.
        now = frame_no / file_fps if args.video else time.monotonic() - started

        rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        result = landmarker.detect_for_video(
            mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb), int(now * 1000)
        )

        if mirror:
            frame = cv2.flip(frame, 1)
        scale = args.width / frame.shape[1]
        img = cv2.resize(frame, None, fx=scale, fy=scale)
        h, w = img.shape[:2]

        tracking = False
        if result.pose_landmarks:
            lms = result.pose_landmarks[0]
            pts = np.array([[lm.x, lm.y] for lm in lms]) * [w, h]
            if mirror:
                pts[:, 0] = w - pts[:, 0]
            vis = np.array([lm.visibility for lm in lms])
            shoulder_px = np.linalg.norm(pts[L_SHOULDER] - pts[R_SHOULDER])
            if min(vis[L_SHOULDER], vis[R_SHOULDER]) > 0.5 and shoulder_px > 20:
                tracking = True
                middle = (pts[L_SHOULDER] + pts[R_SHOULDER]) / 2
                for name, idx in HAND_POINTS.items():
                    hand = hands[name]
                    if vis[idx[0]] < 0.5:  # can't see this wrist clearly
                        hand.reset()
                        continue
                    # Relative to the shoulders and in shoulder widths,
                    # so leaning and distance don't matter.
                    x, y = (pts[idx[0]] - middle) / shoulder_px
                    raised = y < 1.3  # roughly chest height or above
                    draw_hand_box(img, name, pts[list(idx)], shoulder_px)
                    hit = hand.update(now, x, raised)
                    if hit:
                        speed, direction = hit
                        total += 1
                        combo = combo + 1 if now - last_huss < COMBO_S else 1
                        last_huss = now
                        best = max(best, speed)
                        _, slowed = sound.play()
                        side = "right" if direction > 0 else "left"
                        print(f"HUSS #{total}! {name.lower()} hand, {side} swipe  /  "
                              f"{speed:.1f} shoulders/s  /  ~{speed * SHOULDER_M:.1f} m/s"
                              + (f"  /  combo x{combo}" if combo > 1 else "")
                              + ("  /  slowed + reverb" if slowed else ""))
                        word = "HUSS" if combo < 2 else "HUSS HUSS" if combo == 2 else f"HUSS x{combo}"
                        sprite, mask = render_word(
                            word, random.choice(POP_COLORS), random.uniform(-18, 18),
                            size=2.4 if combo < 3 else 2.8,
                        )
                        px = pts[idx[0]][0] + direction * shoulder_px * 0.9
                        px = float(np.clip(px, w * 0.15, w * 0.85))
                        py = float(np.clip(pts[idx[0]][1] - shoulder_px * 0.3, h * 0.2, h * 0.75))
                        pops.append(Pop(sprite, mask, px, py, now))
        if not tracking:
            for hand in hands.values():
                hand.reset()

        speed_now = max(hand.speed for hand in hands.values())
        meter = max(speed_now, meter * 0.85)  # falls back smoothly

        draw_pops(img, pops, now)

        # HUD
        _, y = tag(img, 16, 16, "HUSS TRACKING", 0.48)
        stats = f"HUSS {total:02d}  /  COMBO {combo if now - last_huss < COMBO_S else 0}  /  BEST {best:.1f} SHOULDERS/S"
        tag(img, 16, y + 8, stats, 0.45)
        tick = time.perf_counter()
        fps = fps * 0.9 + (1 / max(tick - last_tick, 1e-6)) * 0.1 if fps else 30.0
        last_tick = tick
        tag(img, w - 16, 16, f"{fps:4.1f} FPS", 0.45, anchor="right")
        draw_meter(img, 16, h - 34, meter, args.threshold)
        status = "READY  /  Q TO EXIT" if tracking else "STEP BACK: SHOW SHOULDERS + ARMS"
        tag(img, 16 + 240 + 14, h - 46, status, 0.42,
            color=WHITE if tracking else (120, 190, 255))

        if args.save:
            if writer is None:
                fourcc = cv2.VideoWriter_fourcc(*"mp4v")
                writer = cv2.VideoWriter(args.save, fourcc, file_fps if args.video else 30, (w, h))
            writer.write(img)

        if args.headless:
            continue
        cv2.imshow(WINDOW, img)
        key = cv2.waitKey(1) & 0xFF
        if key in (ord("q"), 27):
            break
        if key == ord("r"):
            total, best, combo = 0, 0.0, 0
        if key == ord("m"):
            sound.set_muted(not sound.muted)
            print("Muted." if sound.muted else "Sound on.")
        if cv2.getWindowProperty(WINDOW, cv2.WND_PROP_VISIBLE) < 1:
            break

    cap.release()
    if writer:
        writer.release()
    landmarker.close()
    cv2.destroyAllWindows()
    print(f"\n{total} HUSS{'ES' if total != 1 else ''}. Best wrist speed {best:.1f} shoulders/s "
          f"(~{best * SHOULDER_M:.1f} m/s).")


if __name__ == "__main__":
    main()
