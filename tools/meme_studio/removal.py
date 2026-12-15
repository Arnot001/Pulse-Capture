"""Local, source-sized alpha exports for the Meme Studio library."""
from functools import lru_cache
import math
import os
from pathlib import Path
import re
import subprocess
import tempfile
import threading
import uuid

from capture.ffmpeg_backend import discover, process_options
from editor.media import probe_media
from editor.imported_media import alpha_decoder

FORMATS = {'.mp4': 'video/mp4', '.mov': 'video/quicktime',
           '.webm': 'video/webm', '.mkv': 'video/x-matroska'}
backend = lru_cache(maxsize=1)(discover)
preview_slot = threading.BoundedSemaphore(2)


def source(folder, name):
    if (not isinstance(name, str) or Path(name).name != name or
            re.search(r'[\\/:*\x00-\x1f]', name) or Path(name).suffix.lower() not in FORMATS):
        raise ValueError('Choose a video in your local library.')
    path = folder / name
    if not path.is_file() or path.is_symlink() or path.resolve().parent != folder.resolve():
        raise ValueError('Library video unavailable.')
    return path


def import_video(folder, name, stream, size):
    if size > 4 * 1024**3:
        raise ValueError('Import videos up to 4 GB.')
    ext = Path(name).suffix.lower()
    if ext not in FORMATS:
        raise ValueError('Choose MP4, MOV, WebM or MKV.')
    stem = re.sub(r'[^\w .()-]', '_', Path(name).stem).strip(' .')[:90] or 'video'
    temp = folder / (uuid.uuid4().hex + '.part')
    try:
        with temp.open('xb') as out:
            remaining = size
            while remaining:
                chunk = stream.read(min(1024*1024, remaining))
                if not chunk:
                    raise ValueError('Incomplete import.')
                if remaining == size:
                    valid = (chunk[:4] == b'\x1a\x45\xdf\xa3' if ext in ('.webm','.mkv')
                             else chunk[4:8] in (b'ftyp',b'moov',b'wide',b'mdat',b'free'))
                    if not valid:
                        raise ValueError('File contents do not match this video format.')
                out.write(chunk)
                remaining -= len(chunk)
        probe_media(backend().ffprobe, temp)
        path = folder / (stem + ext)
        if getattr(os.path, 'isreserved', lambda s: Path(s).is_reserved())(path.name):
            path = folder / ('video-' + uuid.uuid4().hex[:8] + ext)
        if path.exists():
            path = folder / f'{stem}-{uuid.uuid4().hex[:8]}{ext}'
        temp.rename(path)
        return path.name
    finally:
        temp.unlink(missing_ok=True)


def number(data, key, maximum=100):
    value = float(data[key])
    if not math.isfinite(value) or not 0 <= value <= maximum:
        raise ValueError(f'Invalid {key}.')
    return value


def key_filter(data):
    key = data['colour']
    if not re.fullmatch(r'#[0-9a-fA-F]{6}', key):
        raise ValueError('Pick a screen colour.')
    tolerance = max(.01, number(data, 'tolerance') / 100)
    softness = number(data, 'softness') / 100
    spill = number(data, 'spill') / 100
    filters = f'format=rgba,colorkey=0x{key[1:]}:{tolerance:.6f}:{softness:.6f}'
    if spill:
        red, green, blue = (int(key[i:i+2],16) for i in (1,3,5))
        if green > max(red, blue) + 50:
            return filters + f',despill=green:green=-{spill:.5f}'
        if blue > max(red, green) + 50:
            return filters + f',despill=blue:green=0:blue=-{spill:.5f}'
        # Estimate the foreground by subtracting the chosen screen contribution.
        # Bound the gain at wispy edges. Fully opaque pixels stay untouched.
        channels = []
        for channel, offset in zip('rgb', (1,3,5)):
            value = f'{channel}(X,Y)'
            screen = int(key[offset:offset+2],16)
            channels.append(f"{channel}='clip({value}+({value}-{screen})*{spill:.5f}*"
                            "(255-alpha(X,Y))/max(64,alpha(X,Y)),0,255)'")
        filters += ",format=gbrap,geq=" + ':'.join(channels) + ":a='alpha(X,Y)':i=nearest"
    return filters


def inputs(path):
    return [backend().ffmpeg, '-hide_banner', '-loglevel', 'error', '-nostdin',
            '-protocol_whitelist','file,pipe', *alpha_decoder(path)]


def preview(path, data):
    with preview_slot:
        at = number(data, 'time', 86400*7)
        if data['mode'] == 'ai':
            from . import matting
            return matting.preview(path, at, data['device'], backend().ffmpeg)
        filters = "scale=960:640:force_original_aspect_ratio=decrease:flags=bilinear,format=rgba"
        if data['mode'] == 'colour':
            filters += ',' + key_filter(data)
        elif data['mode'] != 'original':
            raise ValueError('Choose a preview mode.')
        command = [*inputs(path), '-ss', str(at), '-i', str(path), '-map','0:v:0',
                   '-frames:v','1','-vf',filters,'-c:v','png','-pix_fmt','rgba','-f','image2pipe','pipe:1']
        result = subprocess.run(command, capture_output=True, timeout=40, **process_options())
        if result.returncode or not result.stdout:
            raise ValueError('Cannot preview this frame. Try an earlier time.')
        return result.stdout


def encoding(ext):
    if ext == 'mov':
        return ['-c:v','prores_ks','-profile:v','4444','-alpha_bits','16',
                '-pix_fmt','yuva444p10le','-c:a','pcm_s24le']
    if ext == 'webm':
        return ['-c:v','libvpx-vp9','-pix_fmt','yuva420p','-auto-alt-ref','0',
                '-row-mt','1','-cpu-used','4','-crf','20','-b:v','0','-c:a','libopus','-b:a','160k']
    raise ValueError('Select MOV or WebM.')


class Cancelled(Exception):
    pass


class Job:
    def __init__(self):
        self.lock = threading.Lock()
        self.info = {'state':'idle'}
        self.process = None
        self.stopping = threading.Event()

    def start(self, path, data):
        with self.lock:
            if self.info['state'] == 'running':
                raise ValueError('An export is already running.')
            self.stopping.clear()
            self.info = {'state':'running','progress':0,'name':path.name,'phase':'Preparing'}
            threading.Thread(target=self.run, args=(path,data), daemon=True).start()
            return self.info.copy()

    def cancel(self):
        with self.lock:
            self.stopping.set()
            if self.process and self.process.poll() is None:
                self.process.kill()
            return self.info.copy()

    def check(self):
        if self.stopping.is_set():
            raise Cancelled()

    def encode(self, command, duration, start=0):
        with tempfile.TemporaryFile() as log:
            with self.lock:
                self.check()
                self.process = process = subprocess.Popen(command, stdout=subprocess.PIPE,
                                                         stderr=log, **process_options())
            try:
                for line in process.stdout:
                    if line.startswith(b'out_time_us='):
                        value = line.partition(b'=')[2].strip()
                        if value.isdigit():
                            percent = start + (100-start)*int(value)/1e6/duration
                            self.info.update(progress=min(99,int(percent)),phase='Encoding')
                code = process.wait()
                self.check()
                if code:
                    log.seek(0)
                    raise ValueError(log.read().decode(errors='replace')[-650:] or 'Encoding failed.')
            finally:
                process.stdout.close()
                if process.poll() is None:
                    process.kill()
                    process.wait()
                self.process = None

    def run(self, path, data):
        try:
            media = probe_media(backend().ffprobe, path)
            ext = data['format']
            options = encoding(ext)
            target = path.with_name(f'{path.stem[:80]}-cutout-{uuid.uuid4().hex[:8]}.{ext}')
            with tempfile.TemporaryDirectory(dir=path.parent, prefix='.render-') as temp:
                output = Path(temp) / ('render.' + ext)
                command = [*inputs(path), '-i',str(path)]
                start = 0
                if data['mode'] == 'ai':
                    from . import matting
                    mask = Path(temp) / 'mask.nut'
                    self.info.update(phase='Loading local AI')
                    matting.mask_video(path, mask, data['device'], self, media.duration)
                    start = 80
                    command += ['-i',str(mask),'-filter_complex',
                                '[0:v:0]split[video][ref];[1:v:0][ref]scale=rw:rh:flags=bicubic[mask];'
                                '[video][mask]alphamerge[out]', '-map','[out]']
                elif data['mode'] == 'colour':
                    command += ['-vf',key_filter(data),'-map','0:v:0']
                else:
                    raise ValueError('Choose a removal mode.')
                command += ['-map','0:a?', '-fps_mode','passthrough', *options,
                            '-progress','pipe:1','-nostats',str(output)]
                self.encode(command, media.duration, start)
                result = probe_media(backend().ffprobe, output)
                if (sorted((result.width,result.height)) != sorted((media.width,media.height)) or
                        result.has_audio != media.has_audio or
                        abs(result.duration-media.duration) > max(.15,2/media.fps)):
                    raise ValueError('Export did not preserve the source dimensions, duration or audio.')
                with self.lock:
                    self.check()
                    output.rename(target)
                    self.info = {'state':'done','progress':100,'name':target.name}
        except Cancelled:
            self.info = {'state':'cancelled'}
        except Exception as exc:
            self.info = {'state':'error','error':str(exc)}


job = Job()
