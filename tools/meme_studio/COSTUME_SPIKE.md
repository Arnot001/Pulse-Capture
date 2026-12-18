# Issue #26: local garment replacement spike

This is an isolated CLI experiment, not an application feature or an AI model.
It reconstructs pastel-blue fabric, garment seams, and a stained bib inside a
manually traced garment region. It does not paste an image on top of a tuxedo.
All pixels outside the traced region and inside explicit protection polygons
remain unchanged. A trace can be wrong; inspect the output at the neck and
shoulders. No automatic mask tracking, hand segmentation or motion validation
is included.

Run from the repository with the existing background-remover Python containing
NumPy, plus FFmpeg and FFprobe on PATH. Nothing is installed by this tool.

`python -B tools/meme_studio/costume_spike.py SOURCE.mp4 KEYFRAMES.json NEW_OUTPUT_DIR`

Supply a JSON array of three or more increasing `time` values in seconds.
Each object has `garment` (polygon of [x,y] points on a normalized 260-by-260
grid), `neck` ([x,y,tilt], where tilt is horizontal movement per vertical unit),
and optional `protect` (array of polygons for foreground occluders). Output
contains one lossless PNG per time, a before/after contact sheet, and metrics.
The source and application settings are read-only. The output folder must be new.

Real Windows trial: 398 × 398; source samples at 2, 7 and 12 seconds. Re-rendered
56,444, 51,949 and 56,015 pixels respectively; exact preservation measured
outside the masks, not inferred for all foreground features. The three stills
took 1.51 s wall time including FFmpeg, 0.83 s Python CPU time, no GPU. The
proof is stylized with visible neckline transitions. No hands in these three
samples. There is no rendered video or audio verification; do not ship an
automatic costume editor from this prototype. Footage, traces and renders
are deliberately not committed.

Existing RVM is person/background matting, not a garment-mask generator.
SwiftTry is garment-conditional video inpainting and needs more than the
existing Windows dependencies. MagicTryOn uses a 14B model; local viability on
3 GB was not assumed or tested. No model downloads or remote rendering were
performed. The next quality milestone is a local clothing-specific edit plus
tested temporal tracking and hand/neck occlusion, not an overlay fallback.
