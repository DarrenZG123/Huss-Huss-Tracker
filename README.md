# HUSS HUSS tracker

Raise your hands and swipe one sideways across your face. Fast enough and far
enough and it's a HUSS: a word pops on screen and a sound plays. Several in a
row build a combo (HUSS HUSS, HUSS x3, ...).

It runs MediaPipe pose tracking on your webcam. Each wrist's speed is measured
relative to your shoulders and in shoulder widths per second, so leaning,
walking and how far you stand from the camera don't matter.

There are two versions: a desktop app in Python, and a web version in `web/`
that runs entirely in the browser, phones too. Try the web version at
**https://darrenzg123.github.io/Huss-Huss-Tracker/**.

## Web version

Plain HTML and JavaScript, no build step: MediaPipe's browser library loads
from a CDN, the camera comes from the browser, and the husses play through Web
Audio. `web/detector.js` and `web/sounds.js` are ports of `Hand` in
`huss_tracker.py` and of `sounds.py`: keep them in step.

```powershell
cd web; python -m http.server 5190     # then open http://localhost:5190
npm test                               # detection tests (from web/)
```

The button bottom right sets how hard a HUSS is: **Easy** (3 shoulder widths/s
over 0.55 of a shoulder width), **Normal** (4 over 0.8, same as the desktop
version) or **Hard** (5.5 over 1). Phones start on Easy, since you're closer to
the camera and swipes run off the edge of a portrait frame. On phones, if the
sound button says TAP FOR SOUND, tap it; on iPhone the page asks for media
playback so the silent switch doesn't mute it (iOS 17+).

Add `?src=clip.mp4` to the URL to run on a video file in `web/` instead of the
camera, and `?threshold=5` to override the HUSS speed. Every push to `main` that
touches `web/` publishes it to GitHub Pages (`.github/workflows/pages.yml`).
`vercel.json` can serve the same folder on Vercel.

## Run it (desktop)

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
