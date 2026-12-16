# Meme Studio background removal

## Directly inside Quick Edit

Click **Remove BG** in Quick Edit's left tool rail. The currently selected
VIDEO clip or the clip under the playhead is loaded automatically at the
current frame; if you select a MEDIA overlay instead, that overlay is loaded.
Pick the screen colour, adjust tolerance/softness/spill, or draw erase
rectangles. Scrub to inspect individual frames on the transparent checkerboard;
optional local AI people removal is available for video.

Click **Remove & Replace Video** (or **Remove & Replace Overlay**). The
transparent master is saved into the meme library with audio and the active
clip is replaced without disturbing project timing, cuts, captions or music.
Normal Quick Edit playback and MP4 exports show black behind transparent
primary video; the saved WebM/MOV retains genuine alpha. **Choose Another File**
is optional if you want to add a different photo/video as a new overlay
instead. Ctrl+Z restores the previous clip. Source files are never overwritten.

## Standalone background removal

Click **Background Remover** on the main Pulse Capture dashboard; no project
is needed. This standalone workflow runs in your default browser. Keep
Capture open until the export completes. Meme Studio also has a **Background
Remover** button on its gallery, local clip and editor screens.

1. Choose a library clip or import an MP4, MOV, WebM or MKV up to 4 GB, or a still PNG, JPEG or WebP image up to 50 MB / 50 megapixels. The import makes a local copy.
2. Choose **Pick from video** and click the background, or use the colour swatch. Increase tolerance to remove more shades. Increase softness for smoother edges and spill removal for reflected colour. Scrub, play or compare with **Show original**. The checkerboard represents transparency.
3. For ordinary footage of people, choose **Local AI · people** after the optional setup below. Scrub for a single-frame estimate. The export uses previous frames to stabilise the mask. It may miss fine hair, objects or people far from the camera.
4. Select **WebM · VP9** for smaller video overlays or **MOV · ProRes 4444** for a larger video master. Still images are saved as transparent PNG. Choose **Remove background & save**. When the video is ready, its filename and exact library location appear with **Save As…** (on browsers that support the file picker), **Download video**, and **Open saved folder**. The result is saved locally regardless of whether you download an extra copy.
5. In **Photo / Video**, click **Add Latest Cutout** to insert the most recently saved cutout at the playhead, or choose **Memes** to select an older one. Drag or resize it on the preview. Adjust its timeline duration as usual. Imported video audio plays in Quick Edit and exports by default. Select the clip in Photo / Video and use **OVERLAY SOUND ON** and **VOLUME %** to adjust it; click **Apply Changes**. The standalone transparent file keeps audio, encoded as Opus for WebM or PCM for MOV.

The library is at `%LOCALAPPDATA%\PulseMemeStudio\Library`. The remover works on the source image or full source clip, independent of the existing flattened meme canvas, captions or background. An exported cutout can appear black in players that ignore alpha. Use Capture to check it against your footage. Browser playback depends on browser codec support. Scrubbing uses FFmpeg or local AI even for ProRes. During chroma playback the browser approximates the key at preview size and plays source audio by default if supported. The Sound button toggles preview audio only; exports always retain the source audio. Paused frames use FFmpeg. Exports use the original dimensions and frame timestamps. Container and audio codec rounding can add a few milliseconds.

## Erase captions and selected areas

1. Choose **Erase areas only** if you want to keep the rest of the original media. Alternatively, remain in **Chroma key** or video **Local AI · people** to combine background removal with selected erase areas.
2. Click **Draw erase area**, then drag a rectangle directly over a caption or other area of your own or authorised media.
3. Draw more boxes if needed (up to 20). Use **Undo area**, **Clear areas**, or **Finish drawing** / Escape. The guides are never part of the exported image.
4. Scrub or play to check the mask. Each selection stays in the same position for the entire video. **Show original** compares the unedited media without changing the export settings.
5. Click **Erase areas & save** (or **Remove background & save** when combining with chroma/AI). Image cutouts export as PNG; video cutouts remain WebM or MOV with source audio. The **Add Latest Cutout** button accepts both PNG and video.

Erase areas set their alpha to zero. They do not reconstruct pixels hidden by text, track moving objects, or remove separately editable caption layers from an original project. A caption over an opaque subject will leave a transparent hole. Photo processing currently supports chroma key and manual areas; local AI people matting remains video-only.

## Windows update

Close Capture and standalone Studio. Run each command separately. Stop on any error. If Git lists changed files, keep those edits safe before switching.

```powershell
Set-Location -LiteralPath 'C:\Users\lenno\Desktop\Pulse-Capture'
```

```powershell
git status --short --branch
```

```powershell
git fetch origin feature/meme-background-remover-20261215
```

```powershell
git switch --track origin/feature/meme-background-remover-20261215
```

For subsequent updates on this feature branch use `git pull --ff-only`. Launch Capture with the usual Python environment.

```powershell
python .\pulse_capture.py
```

To run just the existing standalone Meme Studio, use the following command.

```powershell
python .\tools\meme_studio\studio.py
```

## Optional AI setup

Chroma key uses Capture's FFmpeg and FFprobe. The Windows build tested here includes prores_ks, libvpx-vp9, libopus, colorkey, despill and alphamerge. AI additionally needs NumPy, PyAV and ONNX Runtime. Close the app and use the same Python environment you launch it with. The following one-time setup downloads the packages and verifies the official model's SHA-256 before saving it locally.

```powershell
python .\tools\meme_studio\setup_ai.py
```

For a compatible Windows GPU, choose `python .\tools\meme_studio\setup_ai.py --directml` instead in an environment without another ONNX Runtime distribution. Automatic mode prefers an installed CUDA or DirectML provider and falls back to CPU. Select CPU explicitly if necessary. Relaunch Capture or Studio. Setup needs internet access. The remover itself sends no video or frames off the PC. Existing online gallery search remains separate.

The optional [Robust Video Matting MobileNetV3 model](https://github.com/PeterL1n/RobustVideoMatting/releases/tag/v1.0.0) comes from the [upstream GPL-3.0 project](https://github.com/PeterL1n/RobustVideoMatting/blob/master/LICENSE). Its weights and test footage are not bundled. Inference works at up to 1280 pixels on the longer side. FFmpeg applies the timestamped mask to the original video. Leave space for a temporary lossless mask and the output. Cancellation waits for the current inference step.

## Verification

- Tested a [real green-screen hair clip](https://github.com/kaltura/chroma-key-video/blob/main/test/assets/greenscreen-hair.mp4) at 1280 × 720, 24 fps, 4 seconds. Both outputs retained dimensions, rate and duration. Decoded alpha at 0.5 s was 0 in the background and 255 on the subject. Both had over 3,000 intermediate alpha pixels. Quick Edit preview and rendered MP4 showed the underlying blue video through both cutouts.
- Tested offline CPU matting on [ordinary indoor footage](https://github.com/kishan3113/Aether/blob/main/fall_example_4.mp4) at 1280 × 720 and 30 fps. All 90 output frames had both foreground and background. Also checked AI WebM with audio. GPU execution was not tested.
- Browser checks covered picking colour from the original, checkerboard display, progress, cancellation, restarting and saving a library copy. Automated tests also check alternate key colours, decoded audio, fractional frame rate, source preservation and reuse in Capture.
- Set `PULSE_RUN_FFMPEG_TESTS=1` and `PULSE_RUN_UI_TESTS=1` to run integration checks. The optional CPU test uses `PULSE_PERSON_VIDEO` pointing to the indoor MP4 and the installed local model. Run `python -m pytest tests/test_meme_removal.py tests/test_meme_removal_ui.py -q`.
