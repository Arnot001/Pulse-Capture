"""Prepare a still image as a normal, reusable Quick Edit video source."""
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import time

from capture.ffmpeg_backend import process_options
from .imported_media import PHOTO_EXTENSIONS
from .media import probe_media

FPS = 30
MAX_SIDE = 3840
MIN_SECONDS = .5
MAX_SECONDS = 600.0


class ImagePreparationCancelled(Exception):
    pass


def image_project_command(ffmpeg, image, destination, seconds):
    if type(seconds) not in (int,float) or not math.isfinite(seconds) or not MIN_SECONDS <= seconds <= MAX_SECONDS:
        raise ValueError(f'Choose a duration between {MIN_SECONDS:g} and {MAX_SECONDS:g} seconds.')
    image = Path(image)
    if image.suffix.lower() not in PHOTO_EXTENSIONS or not image.is_file():
        raise ValueError('Choose an existing PNG, JPG, JPEG or WebP image.')
    frames = round(seconds*FPS)
    # Decode the still once, preserve its aspect ratio, composite any alpha
    # onto black (MP4 is opaque), and repeat that frame on the existing clock.
    filters = (f"scale=w='min(iw,{MAX_SIDE})':h='min(ih,{MAX_SIDE})':force_original_aspect_ratio=decrease,"
               "format=gbrap,premultiply=inplace=1,format=rgb24,"
               "pad=ceil(iw/2)*2:ceil(ih/2)*2:color=black,setsar=1,format=yuv420p,"
               f"loop=loop=-1:size=1:start=0,setpts=N/({FPS}*TB)")
    return [str(ffmpeg),'-hide_banner','-loglevel','error','-nostdin',
            '-protocol_whitelist','file,pipe','-i',str(image),'-map','0:v:0',
            '-an','-vf',filters,'-frames:v',str(frames),'-r',str(FPS),
            '-c:v','libx264','-preset','ultrafast','-tune','stillimage',
            '-crf','18','-pix_fmt','yuv420p','-movflags','+faststart',
            '-n',str(destination)]


def prepare_image(backend, image, seconds, folder, cancel=None):
    """Create a private project source. Publish only after verifying the MP4."""
    image = Path(image).resolve()
    folder = Path(folder)

    def check_cancel():
        if cancel is not None and cancel.is_set():
            raise ImagePreparationCancelled()

    check_cancel()
    # Validate the request before creating anything.
    image_project_command(backend.ffmpeg,image,folder/'unused.mp4',seconds)
    folder.mkdir(parents=True,exist_ok=True)
    project = Path(tempfile.mkdtemp(prefix='image-',dir=folder))
    partial = project/'preparing.mp4'
    stem = re.sub(r'[<>:"/\\|?*\x00-\x1f]','_',image.stem)[:90].rstrip(' .') or 'Image'
    final = project/(stem+'.mp4')
    if final == partial:
        final = project/'image-source.mp4'
    if getattr(os.path,'isreserved',lambda name:Path(name).is_reserved())(final.name):
        final = project/'image-source.mp4'
    process = None
    success = False
    try:
        with tempfile.TemporaryFile() as log:
            process = subprocess.Popen(image_project_command(backend.ffmpeg,image,partial,seconds),
                                       stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,
                                       stderr=log,**process_options())
            while process.poll() is None:
                check_cancel()
                time.sleep(.05)
            check_cancel()
            if process.returncode:
                log.seek(0)
                raise ValueError('Could not prepare this image. '+log.read().decode(errors='replace')[-500:])
        media = probe_media(backend.ffprobe,partial)
        if (media.has_audio or abs(media.fps-FPS) > .01 or
                abs(media.duration-round(seconds*FPS)/FPS) > 1/FPS or
                max(media.width,media.height) > MAX_SIDE or media.width%2 or media.height%2):
            raise ValueError('The image timeline did not match the requested duration or dimensions.')
        check_cancel()
        partial.replace(final)
        success = True
        return final
    finally:
        if process is not None and process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=3)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=3)
        if not success:
            shutil.rmtree(project,ignore_errors=True)
