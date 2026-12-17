# HUSS HUSS tracker

Raise your hands and swipe one sideways across your face. Fast enough and far
enough and it's a HUSS: a word pops on screen and a sound plays. Several in a
row build a combo (HUSS HUSS, HUSS x3, ...).

It runs MediaPipe pose tracking on your webcam. Each wrist's speed is measured
relative to your shoulders and in shoulder widths per second, so leaning,
walking and how far you stand from the camera don't matter.

## Run it

```powershell
uv run huss_tracker.py
```

The first run downloads Google's pose model (a few MB) into `models/`.
Stand back far enough that your shoulders and both arms are in view.

| Option | What it does |
| --- | --- |
| `--camera 1` | use another webcam |
| `--threshold 5` | how fast a swipe must be, in shoulder widths/s (default 4; raise it if HUSSes fire too easily) |
| `--model full` | slower but more accurate pose model (`lite`, `full`, `heavy`) |
| `--save clip.mp4` | record the screen, overlay included |
| `--video in.mp4` | run on a video file instead of the webcam (add `--headless` for no window) |
| `--mute`, `--no-mirror`, `--width 1600` | |

Keys: **Q** or **Esc** quits, **R** resets the count, **M** mutes.

## Your own HUSS sound

HUSSes play `sounds/huss_1.wav`, `huss_2.wav`, `huss_3.wav` in order, then
start over. They're the three husses cut out of the myinstants "huss huss huss"
clip, which is kept in `sounds/original/` and not played. One HUSS in five, at
random, plays its huss slowed + reverb instead (`SLOWED_CHANCE`, `SLOW`,
`REVERB_S` and `WET` in `sounds.py`). Sounds overlap, two
at most: a third HUSS while two are playing cuts off the older one.

Add more `.mp3`, `.wav`, `.ogg` or `.flac` files to `sounds/` and they join the
cycle in filename order. With no clips in `sounds/`, a breathy "huss" is
synthesized instead. The two-at-once limit is `MAX_VOICES` in `sounds.py`.

## Tuning

The numbers live at the top of `huss_tracker.py`: `HUSS_DIST` (how far a swipe
travels, in shoulder widths), `MAX_SWEEP_S`, `COOLDOWN_S`, `COMBO_S`, and
`RETURN_DIST` / `RETURN_S` (after a HUSS, moving the hand back into place
doesn't count). Check changes with the detection tests:

```powershell
uv run python -m unittest
```
