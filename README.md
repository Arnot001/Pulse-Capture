# PULSE // CAPTURE v0.5.0

A small Windows screen recorder with a dark Pulse interface. Choose a source,
record, edit in Quick Edit, and export a local MP4. Optional Pulse watermark;
no account or cloud.

## Run

Requires Windows 10/11 and Python 3.11+ with Tcl/Tk. The base recorder has no
third-party Python runtime dependencies; system playback recording optionally
uses PyAudioWPatch. Install FFmpeg and FFprobe from a Windows build
with `gdigrab`, `dshow`, `libx264`, AAC, `drawtext`, and `gblur` support. Both binaries must be on PATH
or in this project's `vendor` folder. FFmpeg 9.0.2 was verified on the build PC.

```powershell
python -m pip install -r requirements.txt
python pulse_capture.py
```

For explicit binary locations, set `PULSE_FFMPEG` and optionally `PULSE_FFPROBE`
to absolute executable paths. FFprobe is otherwise found beside FFmpeg or on PATH.
Missing or incompatible binaries produce a visible error and disable recording.

## Capture

1. Choose **Full screen**, **Window**, or **Area**. Full screen records the entire
   virtual desktop. Window lists visible windows (including minimized apps labelled “restore first”) and records the
   selected handle. Area opens a desktop overlay: drag a rectangle, or press Esc
   to cancel. Reverse drags and monitors with negative coordinates are supported.
2. Select microphone/input and system-audio devices when available. For
   Windows playback recording, first run **setup-audio.ps1** once to install
   the optional PyAudioWPatch package, restart Pulse Capture and **Refresh devices**.
   System audio then captures the currently selected Windows speaker/headphone
   output (including browser or game sound). Select **ON** for System audio.
   Microphone capture remains optional; both selected inputs are mixed into
   the exported stereo AAC track. Uncheck both inputs for silent capture.
3. Choose Standard (H.264 CRF 23) or High (CRF 18), and 30 or 60 FPS.
4. Optionally enable the **Pulse watermark** and choose one of four corners. It is
   off by default and is burned directly into the saved MP4 when enabled.
5. Press **Start recording**. “Starting” means FFmpeg is opening devices;
   “Recording” appears only after FFmpeg reports encoded frames.
6. Press **Stop recording**. Pulse waits for FFmpeg to finalize the MP4, checks
   video frames, duration, and requested audio, then shows **Saved**.
7. After saving, choose **Quick Edit** to trim the recording, or **Open folder** to view it in Explorer.

Recordings default to `%USERPROFILE%\Videos\Pulse Capture`.
Preferences are stored at `%LOCALAPPDATA%\Pulse Capture\settings.json`.
An advanced `output_folder` preference can set a different directory.
The optional global **Ctrl+Shift+R** shortcut works while Pulse is in the
background. A conflict with another app is shown explicitly; the shortcut is
off by default. Closing Pulse during capture requests a clean stop first.

## Development branch: CUT, Privacy Tracks and Music

`codex/cut-sections-v06` extends the released v0.5.0 app. The visible version
remains v0.5.0 until release approval. CUT removes multiple source-time sections:
set Start/End, Remove Section, Restore or Undo Last. Playback skips removed
sections and export joins their video/audio before applying the remaining edits.

Privacy now supports multiple independent Blur/Pixelate boxes with source-time
Start/End values. The Music panel adds original Pulse instrumentals or an
imported MP3/WAV, with separate soundtrack/source volume, looping and soundtrack
fades. The built-ins are synthesized locally from Pulse-owned recipes and use no
third-party audio samples. The workflow below describes this development branch.
See `V06_PRIVACY_VERIFICATION.md` for Privacy verification and limits.

## Commentary Studio — microphone and local Voice Alternator (development)

In Quick Edit, select **+ ADD → Record Commentary**. Select an actual
microphone (not a loopback), and choose **RECORD + PLAY**. Pulse begins capturing
PCM WAV before starting the video preview. Use headphones so playback does not
bleed into the recording. **STOP & SAVE** finishes a new immutable original in
`%LOCALAPPDATA%\\Pulse Capture\\voiceovers` and places a VOICE block at the
output playhead. If the video cannot play, the original WAV is still retained.
Requires the optional `PyAudioWPatch` installation (`py -3.13 -m pip install
-r requirements-audio.txt`); recording never uses a paid API. Every retake
creates a different file.

- Click the recorded take to view its waveform and adjust **start/end**,
  **source in** and **fade in/out**. The Audio Mixer provides separate percentage
  sliders for **Commentary Volume** (0–200%; selected take only) and
  **Original Video Audio** (0–100%; entire video, including when Music is off).
  Enable **Auto Duck While I Speak** to reduce the existing background mix only
  during the selected take; its separate Background During Commentary slider
  sets that level (0–100%). Leave Auto Duck off for steady gameplay sound.
  Click **APPLY CHANGES** to update both playback and exported MP4s. Changes are
  undoable; all original recordings remain unchanged.
- Put the editor playhead inside the take and click **SPLIT AT PLAYHEAD** for two
  independently editable clips. VOICE blocks also support timeline dragging,
  edge trimming, right-click Delete and Ctrl+Z/Ctrl+Y undo. Deleting removes
  only the timeline reference, not your WAV.
- Use **CURRENT VOICE** / **ORIGINAL VOICE** and the large
  **PLAY TAKE / PAUSE / STOP** buttons to audition only your selected recording.
  **RESTORE ORIGINAL** changes which voice is used in the final video without
  deleting either saved WAV.
- **PITCH / SPEED ONLY** runs a local FFmpeg voice effect (requires a build with
  the `rubberband` audio filter for pitch/tempo changes). This is not neural
  voice identity conversion.
- **CONVERT · OPENVOICE** uses the existing *optional, local* OpenVoice V2
  converter and saved authorised speaker catalogue. Install it separately and
  explicitly with `py -3.13 setup-voice-studio.py` if necessary. That setup
  downloads free models and a separate CPU runtime, which can be large/slow;
  nothing downloads from the editor itself. Conversion runs locally with no
  OpenAI API charge and depends on a completed pinned runtime. The model's
  speaker labels do not guarantee any accent or expressive result.
- Edited commentary is mixed into audible preview and exported MP4s on the
  output clock after trims/cuts/speed. Optional Auto Duck attenuates the
  background mix (game audio, music and other bed sounds) only while the
  selected take plays; it does not modify the original video file. The global
  video-audio slider is shared with the Music panel's **ORIGINAL** level, so
  either screen uses the same volume setting. Source-file edits,
  playback speed changes *after* recording, and audio-device latency should be
  manually checked for sync before publishing; real device timing varies.
- No automatic transcript, word-level editing or voice-cloning import panel is
  included in this first pass. The original recording and converted WAVs remain
  separately available in the Pulse voiceover library. Keep that library when
  moving between computers; Git does not transfer private voice recordings.

Focused tests: `python -m unittest tests.test_commentary tests.test_commentary_recording
-v`. The optional Windows Tk test is `$env:PULSE_RUN_UI_TESTS = '1';
py -3.13 -m unittest tests.test_commentary_ui -v`. FFmpeg render checks use
`python -m unittest tests.test_commentary_render -v`.

## Photo and video Media track (Phase A)

Quick Edit now has a **PHOTOS / VIDEO** button and a dedicated **MEDIA**
lane between Video and Captions. Use **ADD PHOTO** (PNG, JPG, WEBP) or
**ADD VIDEO** (MP4, MOV, MKV, WEBM). Imported files stay in their original
locations and are never edited, moved, or uploaded.

- New clips appear at the current output-time playhead, defaulting to a
  five-second duration (or shorter if the source/output ends).
- Drag a media block to move it, or drag either edge to change its timeline
  start/end. Open **PHOTOS / VIDEO** for numeric start, duration and
  video source start. Duration cannot exceed the remaining video source.
- **Cutaway** fills the output area (letterboxing as necessary);
  **Picture in picture** places a smaller video/photo in the upper right.
- Pause at a time where the media is visible, then click it on the **preview
  frame**. Drag it to move; drag a cyan corner to resize while preserving its
  aspect ratio. Dragging a full-frame Cutaway turns it into a movable picture
  layer. Press Esc during dragging to cancel; Ctrl+Z/Ctrl+Y supports timeline
  undo/redo. These editing guides never appear in the exported video.
- **Delete on the timeline:** right-click a photo/video, caption, emoji/GIF,
  sound effect, music or motion block to open **Delete from timeline**.
  Or left-click to select it, then press **Delete** or **Backspace** while the
  timeline has focus. Use **Ctrl+Z** to undo and **Ctrl+Y** to redo.
  Original video/cut markers cannot be deleted this way; imported files,
  recording and saved assets are never removed from disk. The command is
  disabled during export. Right-clicking an empty track does nothing.
- The Photos / Video inspector also supports precise **X POSITION %**,
  **Y POSITION %** (0–100% of available travel) and **SIZE %** (5–100%).
  Placement applies to picture-in-picture mode; Cutaway always fills the
  canvas. When editing crop, motion or privacy rectangles, use those tools
  separately so mouse gestures cannot conflict.
- The edited preview, continuous playback and MP4 export share the same
  compositor. Times follow the output after trim, cuts and speed changes.
- Imported video clips play their own audio by default, including transparent
  WebM/MOV memes on still-image projects. Select a clip in Photos / Video to
  change **OVERLAY SOUND ON** or **VOLUME %** (0–200%), then Apply Changes.
  Sound follows the clip's start, duration and source-in point and mixes with
  source audio, music and other audio layers in preview and MP4 export.
- Avoid more than a few simultaneous videos on a low-spec laptop. A maximum
  of 16 imported clips is enforced. Keep imported files at their current
  paths until export finishes.
- To test: `python -m unittest tests.test_imported_media tests.test_timeline_drag -v`
  then `python -m unittest discover -q`.

## Quick Edit

Click **Quick Edit · Image / Video** once the recording engine is ready. Choose
a video or a PNG, JPEG or WebP photo directly. For a still image, enter the
duration (10 seconds by default, 0.5–600 seconds). Capture automatically
prepares a silent 30 fps timeline without changing the photo. It keeps the
image's aspect ratio, pads odd dimensions if needed and limits very large
photos to a 3840-pixel longest edge. Transparent pixels sit on a black canvas.

The prepared video is kept in the recording folder's **Image Project Sources**
subfolder so saved editing projects can reopen it; keep that source file with
your project. The finished edit exports to the normal recording folder by
default, not to that subfolder. You can add memes, text, music and media in
Quick Edit as usual. Click **Remove BG** on the tool rail to open the current
VIDEO clip directly (or a selected MEDIA overlay) at the current frame.
Adjust the removal and click **Remove & Replace Video** to apply the transparent
cutout without disturbing your edit timing. **Choose Another File** is optional
for adding new movable media instead. The native tool saves a reusable
transparent master to the meme library and retains audio. Normal Quick Edit
MP4 and edited preview use black behind a transparent primary video; the saved
WebM/MOV master retains genuine alpha. Ctrl+Z restores the original source.

1. Click the timeline to scrub through the recording. The white line is the
   playhead; cyan handles mark the section to keep.
2. Drag the cyan handles, enter **Start** and **End**, or choose **Use playhead**.
   Times accept seconds (`12.5`), minutes (`1:23.500`), or hours (`1:02:03`).
   **Reset** restores the full clip. Invalid ranges display a clear explanation.
   Drag timeline clip edges to see a pink guide and snap to nearby caption,
   media, audio or other clip boundaries. Hold Shift to bypass snapping. The
   source trim ruler converts cue times through cuts and speed; a looping
   soundtrack has no independent ending. A non-looping track shows its finite
   audio duration.
3. Use **Play / Pause / Stop** to preview the selection. Pause freezes the
   position; Play resumes; Stop returns to trim start. **SOUND ON** previews
   source audio, imported video sound and your selected soundtrack through Windows speakers/headphones.
   **MUTED** silences just editor playback, not export. Preview audio follows
   Trim, Cut, clip speed and the Music volume settings. Requires optional
   PyAudioWPatch (install via setup-audio.ps1); video frames remain sampled,
   and fades/sync may differ slightly from the full export.
4. Choose **Format**: **Original**, **16:9 Horizontal**,
   **YouTube Shorts (9:16)**, or **1:1 Square**. There is one vertical option,
   not a duplicated 9:16 preset. Shorts exports an H.264 MP4 at
   **1080 × 1920**. Other formats keep source-sized pixels without stretching
   or upscaling.
5. Choose **Crop** to see the full source with a cyan crop frame. **Drag inside**
   the frame to reposition it; arrow keys fine-tune after clicking it. **Drag
   any of the four cyan corner handles** to make the crop larger or smaller.
   The selected aspect ratio stays locked (16:9, 9:16 or 1:1) and the crop
   cannot extend beyond the recorded frame. **Centre** recentres without
   changing your chosen crop size. **View Result** shows the finished
   composition. Selecting a different format resets to its largest centred
   crop; **Original** restores the full frame. Changing the trim does not
   change the crop.

   **Move the crop during a YouTube Short:** select **YouTube Shorts (9:16)**,
   seek to the first important moment and drag the cyan crop into place.
   Click **ADD KEY** to save that position. Seek to the next moment and drag
   the frame again; the next keyframe is created automatically. Keep adding
   positions where the action changes. Playback and **View Result** show
   smooth movement between those times. Cyan diamonds on the timeline mark
   saved keyframes; **◀ KEY / KEY ▶** jump between them, **DELETE KEY** removes
   the one under the playhead, and **CLEAR KEYS** returns to a stationary crop.
   The original file is never altered. Keyframes stay anchored to source time
   across trim changes and removed sections, and the crop moves appropriately
   when video is joined after cuts. Changing away from YouTube Shorts clears
   the moving-crop keyframes. Resizing the crop changes its dimensions
   throughout the clip while preserving the source positions tracked by the
   existing keyframes. For privacy, moving crop and source-anchored blur/
   pixelate masks cannot be combined; keep a static crop or remove masks.
   This is manual keyframing, not automatic subject detection.
6. Optionally choose **Brand**, switch **On**, and pick a corner and
   **Small / Medium / Large**. The rendered preview shows the new Pulse logo.
   Branding starts **Off** in every editor session. It adds a new overlay;
   a logo already burned into a recording cannot be removed or repositioned.
7. Choose **Text** to open the full text/style editor directly. Type your
   text, select font, size, colour and position, and click **Add Text to Video**
   (or **Update Text**). This enables the text and closes the dialog; there is
   no separate On switch. **Remove Text** removes whole-video text. Choose
   **Timed Captions** in the editor or + Add menu for independently timed text;
   selecting a caption block before opening Text edits that caption.
8. Choose **Privacy**, then **Blur** or **Pixelate**. Draw a box, set **Start**
   and **End** (or **Use Playhead** for each), and click **Add Privacy Mask**.
   Drawing and timing can happen in either order. **New** starts a fresh draft.
   Select a saved row to edit its box/mode/times, then **Update**; it replaces
   that row without adding a duplicate. **Remove** deletes the selected mask;
   **Clear All** removes all masks. Draw/move/resize and arrow-key nudging work
   on the cyan editing guide. Draft feedback is live; export asks you to Add or
   Update an unfinished draft, or use New to discard it.
   Only active masks affect each preview frame. Other active masks have subtle
   outlines. The selected cyan guide remains editable even outside its time
   range; the guide is not an effect and is never exported. Privacy editing
   temporarily omits zoom and fades so the box stays easy to position; other
   tools show the saved rendered result. Check the whole video before sharing.
9. Choose **Motion** for **Static** zoom or animated **Zoom In**, with amounts
   **1.25x / 1.5x / 2x**. Click or drag the cyan target to choose the focus.
   **View Zoom Result** shows the zoom; **Edit Zoom Focus** returns to the
   unzoomed framing without changing your settings. Animated result view starts
   playback at trim start and works with Play / Pause / Stop and scrubbing.
10. Zoom In uses smooth easing: **Fast 0.6s**, **Medium 1.5s**, **Slow 3.5s**,
    or **Full Clip**. These timings use output time. Full Clip spans the entire
    trimmed output: a 12-second trim at 3x gives a 4-second zoom. Fixed presets
    shorten safely for very short clips. The curve begins at 1x and reaches the
    selected amount at its end; encoded frames sample that curve.
11. **Clip Speed** offers **0.5x / 1x / 1.5x / 2x / 3x / 4x**. Audio changes
    tempo while retaining pitch; silent sources stay silent.
12. Choose **Music** to add a soundtrack. Built-in choices are **Pulse // Night,
    Drive, Focus, Lift, Horizon,** and **Circuit**. Set soundtrack volume and
    original-audio volume independently, choose Loop and soundtrack Fade In /
    Fade Out, or import your own MP3/WAV. Built-in tracks are generated locally
    the first time they are needed and contain no third-party audio samples.
    The editor can preview audio audibly when optional audio support is installed;
    the soundtrack is also mixed into export.
    Music runs in final output time: CUT removes video/source-audio time without
    punching gaps into the soundtrack, and Clip Speed does not retime the music.
13. Choose **Finish** for **Fade In / Fade Out**. Each lasts up to 0.5 output
    seconds, shortened for tiny clips, and also fades source audio.
    **Pulse Promo** applies a centred 9:16 crop, Medium Pulse branding at
    bottom right, both fades, 1x speed and Zoom Off. It keeps trim, text,
    privacy and music; you can adjust its settings afterward.
14. Click **Export video**. Rendering runs in the background with real progress
   and a **Cancel export** action. The MP4 is validated before “Exported” appears.
15. **Open folder** opens the exported file's location. **Change folder** chooses
   another destination for this editor session.

Exports use `original-name_trimmed.mp4`, then `_001`, `_002`, and so on. The
original and existing exports are never overwritten. By default the new copy
is saved beside the source. Cancelling removes this export's temporary file;
closing the editor or application cancels an active export before closing.

Original keeps the source dimensions (padding an odd edge by one pixel where
H.264 requires it). The other formats crop to the largest exact-ratio rectangle
with even dimensions. YouTube Shorts then scales its vertical crop to
1080 × 1920 using Lanczos, retaining the original audio when present. This
can upscale and cannot recover detail missing from a landscape recording;
source footage recorded vertically gives the best clarity. All other presets
keep their cropped source resolution without stretching or upscaling.
Crops move in two-pixel steps and resize in exact ratio-preserving, even-pixel
increments. Making the selected crop smaller means enlarging fewer original
pixels at export, so very tight crops can look softer.
All formats keep the first audio track when present; speed defaults to 1x.
Exports re-encode to H.264/AAC for cuts between keyframes; cut boundaries are
limited by the source frame spacing. Processing order is trim, remove cuts and join, crop, even-edge
padding, privacy blur/pixelation, zoom, text, Pulse branding, speed, then fades.
Source audio follows CUT joins and clip speed. When Music is enabled, source
volume and soundtrack volume are applied independently and mixed to AAC; silent
source videos gain an audio track from the soundtrack. Preview and export share
the same visual filters; Quick Edit preview audio can be enabled with the optional audio dependency.

Brand sizes are proportional to the shorter output edge (12%, 18%, 25%) with a
small inset and subtle opacity. The recorder and editor share the existing
bundled Pulse asset path, including in PyInstaller builds. There is no reliable
recording metadata for burned-in branding, so Quick Edit never enables a second
logo automatically. Existing source branding stays in the source pixels and may
be partly or fully cropped out by an aspect change.

Only the selected tool panel is shown. Preview remains a lightweight, silent,
low-frame-rate preview; Crop displays the source and framing guide, while Trim,
Format, Brand, Text and Finish show the rendered result. Motion has
separate focus and result views. Privacy shows a selection outline and resize
handles on its unzoomed editing view; guides are not exported. All ten panels fit the 760 × 700 minimum
window layout with the full timeline height.

Privacy rectangles are stored in original source pixels. After a format change
or a moved crop, the renderer intersects that rectangle with the visible crop
and subtracts the crop origin. The same mapping positions the preview guide.
The box therefore remains over the same original content. If entirely outside
the current crop it is not rendered; the Privacy panel explains this. Restore
Original to see it again, or draw a new box in the current crop to replace it.
Moving/resizing a partly clipped box edits its visible portion.

Privacy intervals stay in source time when trim/cuts change. Export intersects
each interval with kept source sections and maps the surviving pieces onto the
joined timeline, then applies clip speed. Example: cut 10–15 and a mask at
20–25 becomes 15–20 in kept time, or 5–6.667 output seconds at 3x. A mask at
8–18 across that cut becomes 8–13 in kept time. No removed-time gap remains.
Fully excluded masks are kept in the editor but do not affect export. Overlaps
render in list order; masks are not silently merged. Thin cyan timeline strips
indicate source privacy ranges; CUT markings remain red.

Text applies throughout the exported trim. Text uses a temporary
UTF-8 file with literal expansion disabled, not interpolated shell/filter text.
Arguments remain separate subprocess arguments. Temporary text is removed after
preview/export, errors, and cancellation. Standard Windows Segoe UI is resolved
from the system Fonts folder, with Arial/Tahoma fallbacks; no fonts are copied
or bundled. Unicode input is accepted; available glyphs depend on the selected
system font (some emoji/CJK glyphs may be unavailable). A missing font produces
an actionable error; Text Off keeps the rest of the editor usable.

Deferred: timed/multiple text overlays, moving/tracked masks, automatic
privacy detection, face detection, subtitles, transcription, animation
keyframes, zoom out, live soundtrack audition, ducking, music automation and
transitions.

## Audio sync investigation (13 November 2026)

An actual edited MP4 had 30.93 seconds of video but only 18.77 seconds of
audio. Both tracks started at timestamp zero, so this was not just a constant
offset. That export must **not** be considered synchronized.

This investigation branch preserves gaps when Windows WASAPI loopback
blocks during silence. A new unedited capture on 15 November showed **32.333s
video versus 31.433s audio** and dialogue audibly ahead of the picture. The
previous recorder estimated video startup from FFmpeg's delayed progress
message and could discard too much audio at the start. It now derives the
initial audio pre-roll from the **measured WAV and video durations**. Both
streams receive the same Stop request, so this provides a more dependable
shared end reference than an asynchronous startup callback. A duration
difference over 300ms now fails validation instead of being marked saved.

On 15 November another 32.20s recording failed with a 31.60s AAC stream:
the app then kept only the video-only partial and removed the attempted
combined MP4 and Windows WAV. This was a second defect. The merge now uses
audio filters that **pad actual silent PCM samples** for late audio or trim
early pre-roll, producing a zero-start-time AAC track spanning the video's
duration. It no longer uses input `-itsoffset` (which changed PTS without
creating samples). Validation compares `start_time + duration` for each stream,
not duration alone, and reports audio that starts late separately from audio
that ends early. On merge/validation failure, Pulse preserves the WAV and
attempted mixed MP4, with their paths displayed for recovery; original video
partials remain available too. Failed recordings can consume more disk space.

The revised merge has passed four local synthetic FFmpeg checks (early/late
audio, microphone on/off) with matching video/audio stream start time 0 and
end times. These changes are **still a Windows hardware test candidate**, not
verified final lip sync. Equal stream lengths cannot alone prove that spoken
words and frames are aligned. Compare an untouched MP4's audible/visible cue
before editing.

Quick Edit uses the audio playback clock to schedule its frame preview when
SOUND ON is selected. Because each displayed frame requires a separate FFmpeg
decode, Quick Edit now measures frame-decoding time and requests the picture
expected *when that frame will actually appear* rather than one already
outdated by the decoder. This is preview-only: it does not modify recording
or exported media timestamps. Preview remains sampled, not a 30 fps player.
Test a visible/audible event in the **untouched MP4 using a regular player**
first, then in Quick Edit, then in the exported copy. If the original MP4 is
out of sync too, preview timing is not the root cause.

### Desktop shortcut for the audio test

Use a stable sibling Git worktree, such as
`Pulse-Capture-source\Pulse-Capture-AudioSync-Test`. From that folder run
`.\setup-audio-test-shortcut.ps1` to create **Pulse Capture (Audio Sync Test)**
on the desktop. This does not change any existing shortcut. The test window
title reads `PULSE // CAPTURE — AUDIO SYNC TEST`.

Once the new build is verified, running
`.\setup-audio-test-shortcut.ps1 -ReplaceExisting` backs up the existing
`Pulse Capture.lnk` and points it at this stable worktree. The backup shortcut
remains on the desktop for immediate rollback.

## Audio availability

Pulse supports native **Windows WASAPI loopback** for the current Windows
default speakers or headphones. It does **not** require Stereo Mix, a virtual
audio cable, a driver change, or an audio API service. WASAPI capture is entirely
local. On Windows, install the optional dependency once:

```powershell
.\setup-audio.ps1
# Equivalent: python -m pip install -r requirements-audio.txt
```

Close/reopen Pulse Capture and select **REFRESH DEVICES**. The System Audio
dropdown should list **Windows default** and individual WASAPI playback
endpoints. Choose the speakers/headphones actually playing the video or game
and switch System Audio to **ON** before recording. Play a YouTube video or a game
with clearly audible sound, record about 10 seconds, then stop and play the
saved MP4 to verify. If the loopback endpoint is unavailable, the UI explains
why rather than claiming it was found. Protected/DRM audio may not be captured.

Regular microphones use FFmpeg DirectShow. The optional Windows playback
stream is recorded to a temporary local PCM WAV file and merged into the MP4
only after capture stops; video is copied without re-encoding. If microphone
and system audio are selected, they are mixed into one stereo AAC track, not
yet independently adjustable editor tracks. The initial implementation has
approximate rather than sample-accurate synchronisation; verify spoken words
against the picture and report noticeable delays. Long captures require
extra temporary disk space for PCM audio.

A near-silent WASAPI recording is now flagged as an error (rather than
publishing an apparently successful AAC track with no audible content).
If intentional silence is being recorded, turn System Audio off. Selecting
an individual playback device instead of the default can resolve wrong-output
captures. An unavailable or interrupted requested audio input fails visibly
rather than publishing a video falsely marked as a successful audio recording.
Temporary PCM files are removed on completion or failure. A recording with
no requested audio remains silent. A DirectShow Stereo Mix source can still
be used where installed; unknown virtual inputs are not automatically
classified as system audio.

FFmpeg enumerates DirectShow audio inputs, while PyAudioWPatch enumerates
the current default Windows playback loopback. Device enumeration alone
does not prove audible content was recorded. Check Windows microphone
privacy permissions if a microphone fails to open.

## Recording behavior and limits

- The optional watermark uses the bundled Pulse branding asset at a subtle opacity
  and small fixed size, with a 24 px edge inset. The setting and corner are remembered.
- The cursor is included. The recorder itself is visible in full-screen capture;
  minimize it and use the optional shortcut when needed.
- Keep a target window restored and visible. GDI capture is not guaranteed for
  minimized, protected, hardware-overlay, or exclusive full-screen content.
  A window may produce stale/black images for these surfaces. Validation checks
  media structure, not whether every captured pixel matches the intended app.
- 60 FPS is the requested output rate; actual smoothness depends on CPU load,
  desktop size, and GDI performance. Odd dimensions are padded by one pixel
  where needed for H.264 compatibility. HDR/color-managed capture is not supported.
- Filename format: `PulseCapture_2026-10-07_181245.mp4`, then `_001`, `_002`, etc.
  Atomic lock files reserve names across running instances. FFmpeg uses no-
  overwrite mode; final publishing also refuses to replace existing files.
- In-progress recordings use `.partial.mp4`. Failed or interrupted nonempty files
  are retained for inspection; they may be unplayable. They are never labeled
  saved. A forced app/process termination can leave a `.lock`; subsequent
  recordings skip it. Delete stale locks only when no recording uses them.
- Normal stop has a 30-second finalization timeout; a stalled process is terminated
  and its partial file retained. Long recordings or slow drives can need more time;
  `Recorder` accepts a configurable timeout for embedding/custom builds.
- Settings writes are atomic. Invalid settings fall back to safe defaults.

## Project structure

```text
pulse_capture.py              Entry point / DPI setup
branding.py                   Shared source / packaged branding paths
settings.py                   Settings and destination defaults
ui/theme.py                   Reusable Pulse design system
ui/app.py                     App shell and Screen 1
ui/region_overlay.py          Interactive Tk area selector
capture/models.py             UI-independent recording configuration
capture/ffmpeg_backend.py     Discovery, command construction, validation
capture/audio_devices.py      DirectShow and WASAPI enumeration
capture/wasapi_loopback.py    Optional Windows playback audio recording
capture/system_audio_mux.py   Validated stereo AAC merge after recording
capture/recorder.py            Threaded process lifecycle and state events
capture/filenames.py           Collision-safe reservations and publication
capture/window_picker.py      Native Windows/DPI helpers and enumeration
capture/region_picker.py      Pure region geometry
capture/hotkey.py              Optional global Windows shortcut
editor/models.py              Editing state and time validation
editor/transforms.py          Combined edit state and shared filter graph
editor/text_overlay.py        Text validation, sizing, font and UTF-8 resources
editor/privacy.py             Source-anchored mask geometry and privacy filters
editor/privacy_preview.py     Visual mask drawing, moving, and resizing
editor/overlay_tools.py       Text panel and privacy-panel integration
editor/privacy_tools.py       Timed-mask list, source times and draft editing
editor/music.py               Original Pulse soundtrack recipes, cache and state
editor/music_tools.py         Music dropdown, volumes, loop/fades and import UI
editor/polish.py              Zoom timing/geometry, speed and fade helpers
editor/polish_tools.py        Motion, focus/result, Finish and Promo controls
editor/crop_preview.py        Visual crop overlay and source-coordinate dragging
editor/media.py               Local video metadata loading
editor/preview.py             Background, bounded-size frame previews
editor/timeline.py            Trim handles and playhead
editor/editor_window.py       Separate Quick Edit interface
editor/ffmpeg_export.py       Combined trim / crop / overlays command construction
editor/export_job.py          Progress, cancellation, and validated export
editor/filenames.py           Non-overwriting edited-copy reservations
tests/                        Pure logic, real FFmpeg and opt-in Tk tests
assets/branding/               Pulse icon and design notes
assets/music/                  Original soundtrack provenance notes
vendor/                       Optional FFmpeg/FFprobe binaries
```

The capture layer never imports Tkinter. UI changes do not require altering
FFmpeg command construction or recording orchestration. Worker threads communicate
through queues; only the main thread manipulates Tk widgets.

The editor uses independent state and background services. The recorder UI passes
only the saved path and backend executables to the editor. Neither preview nor
export logic imports Tkinter; the editor UI alone renders frames on the main thread.

## Test and build

```powershell
python -m unittest discover -v
.\build.ps1 -InstallBuildTools
```

Optional real FFmpeg tests export all formats with audio/silence, render every
watermark corner and size, render literal Unicode text, check privacy pixels
after every crop, compare preview/export, verify temporary text cleanup and
cancellation, decode results, and verify source preservation:

```powershell
$env:PULSE_RUN_FFMPEG_TESTS = '1'
python -m unittest discover -v
```

For the actual Tk editor checks (opens test windows on Windows):

```powershell
$env:PULSE_RUN_UI_TESTS = '1'
python -m unittest discover -v
```

For the complete release suite, enable both opt-ins together:

```powershell
$env:PULSE_RUN_UI_TESTS = '1'
$env:PULSE_RUN_FFMPEG_TESTS = '1'
python -m unittest discover -v
```

See [v0.5.0 release verification](V05_RELEASE_VERIFICATION.md),
[Motion checks](V05_MOTION_VERIFICATION.md) and
[focus/result checks](V05_ZOOM_VERIFICATION.md). Earlier recorder and overlay
reports remain in `VERIFICATION.md` and `EDITOR_VERIFICATION.md`.

The application is produced at `dist\Pulse Capture\Pulse Capture.exe`.
Keep its complete folder together, including `_internal`. This windowed build
opens without a terminal. The default build uses locally installed FFmpeg.

To include your own binaries:

```powershell
.\build.ps1 -BundleFFmpeg -FFmpegDirectory 'C:\Tools\ffmpeg\bin'
```

The build runs tests first and stops on failure. See `THIRD_PARTY_NOTICES.md`
before distributing a build containing third-party binaries.

Automated tests cover command construction, invalid options, audio parsing,
settings recovery, concurrent filename reservations, and process success/failure
transitions. Actual hardware/desktop checks must be performed on Windows.

Manual acceptance: try each capture source, reverse-drag an area, cancel the
overlay, move between differently scaled monitors, restore/minimize target
windows, test each audio source and both together where available, unplug a
device, enable the shortcut, close during recording, and play the saved MP4.

Technical references: [FFmpeg capture devices](https://ffmpeg.org/ffmpeg-devices.html),
[FFmpeg command/progress options](https://ffmpeg.org/ffmpeg.html).
