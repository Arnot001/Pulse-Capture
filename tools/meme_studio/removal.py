"""Local, source-sized alpha exports for the Meme Studio library."""
from functools import lru_cache
import math
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import threading
import uuid

from capture.ffmpeg_backend import discover, process_options, run
from editor.media import probe_media
from editor.imported_media import alpha_decoder

FORMATS = {'.mp4': 'video/mp4', '.mov': 'video/quicktime',
           '.webm': 'video/webm', '.mkv': 'video/x-matroska'}
IMAGE_FORMATS = {'.png': 'image/png', '.jpg': 'image/jpeg',
                 '.jpeg': 'image/jpeg', '.webp': 'image/webp'}
ASSET_FORMATS = {**FORMATS, **IMAGE_FORMATS}
MAX_REGIONS = 20
backend = lru_cache(maxsize=1)(discover)
preview_slot = threading.BoundedSemaphore(2)


def source(folder, name, include_images=False):
    if (not isinstance(name, str) or Path(name).name != name or
            re.search(r'[\\/:*\x00-\x1f]', name) or Path(name).suffix.lower() not in (ASSET_FORMATS if include_images else FORMATS)):
        raise ValueError('Choose local media from your library.')
    path = folder / name
    if not path.is_file() or path.is_symlink() or path.resolve().parent != folder.resolve():
        raise ValueError('Library media unavailable.')
    return path


def image_info(path, ext=None):
    ext = ext or path.suffix.lower()
    result = run([backend().ffprobe, '-v','error','-select_streams','v:0',
                  '-show_entries','stream=codec_name,width,height','-of','json',str(path)], 20)
    try:
        stream = json.loads(result.stdout)['streams'][0]
        width, height = int(stream['width']), int(stream['height'])
        expected = {'.png':'png', '.jpg':'mjpeg', '.jpeg':'mjpeg', '.webp':'webp'}[ext]
        if result.returncode or stream['codec_name'] != expected or min(width,height) < 2 or width*height > 50_000_000:
            raise ValueError('Unsupported image.')
    except (KeyError, IndexError, TypeError, ValueError) as exc:
        raise ValueError('Choose a readable PNG, JPEG or WebP still image (up to 50 megapixels).') from exc
    return dict(kind='image',width=width,height=height,fps=0,duration=0,audio=False)


def media_info(path):
    if path.suffix.lower() in IMAGE_FORMATS:
        return image_info(path)
    media = probe_media(backend().ffprobe, path)
    return dict(kind='video',width=media.width,height=media.height,fps=media.fps,
                duration=media.duration,audio=media.has_audio)


def import_video(folder, name, stream, size):
    return import_asset(folder, name, stream, size, include_images=False)


def import_asset(folder, name, stream, size, include_images=True):
    ext = Path(name).suffix.lower()
    image = ext in IMAGE_FORMATS and include_images
    if ext not in (ASSET_FORMATS if include_images else FORMATS):
        raise ValueError('Choose MP4, MOV, WebM, MKV, PNG, JPEG or WebP.' if include_images
                         else 'Choose MP4, MOV, WebM or MKV.')
    if size < 1 or size > (50*1024**2 if image else 4*1024**3):
        raise ValueError('Import images up to 50 MB or videos up to 4 GB.' if image
                         else 'Import videos up to 4 GB.')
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
                    if image:
                        if ext == '.png':
                            valid = chunk.startswith(b'\x89PNG\r\n\x1a\n')
                        elif ext in ('.jpg','.jpeg'):
                            valid = chunk.startswith(b'\xff\xd8\xff')
                        else:
                            valid = chunk.startswith(b'RIFF') and chunk[8:12] == b'WEBP'
                    else:
                        valid = (chunk[:4] == b'\x1a\x45\xdf\xa3' if ext in ('.webm','.mkv')
                                 else chunk[4:8] in (b'ftyp',b'moov',b'wide',b'mdat',b'free'))
                    if not valid:
                        raise ValueError('File contents do not match this media format.')
                out.write(chunk)
                remaining -= len(chunk)
        if image:
            image_info(temp, ext)
        else:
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


def regions(data):
    values = data.get('regions', [])
    if not isinstance(values, list) or len(values) > MAX_REGIONS:
        raise ValueError(f'Choose up to {MAX_REGIONS} erase areas.')
    checked = []
    for rect in values:
        if (not isinstance(rect, list) or len(rect) != 4 or
                any(type(n) not in (int,float) or not math.isfinite(n) or not 0 <= n <= 1 for n in rect)):
            raise ValueError('Invalid erase area.')
        x0,y0,x1,y1 = rect
        if x1-x0 < .000001 or y1-y0 < .000001:
            raise ValueError('Drag a non-empty erase area.')
        checked.append(rect)
    return checked


def region_filter(data):
    boxes = regions(data)
    if not boxes:
        return ''
    return ','.join(['format=rgba'] + [
        f'drawbox=x=floor(iw*{x0:.8f}):y=floor(ih*{y0:.8f}):'
        f'w=ceil(iw*{x1:.8f})-floor(iw*{x0:.8f}):'
        f'h=ceil(ih*{y1:.8f})-floor(ih*{y0:.8f}):color=black@0:t=fill:replace=1'
        for x0,y0,x1,y1 in boxes])


def apply_regions(filters, data):
    mask = region_filter(data)
    return filters + ',' + mask if mask else filters


def inputs(path):
    return [backend().ffmpeg, '-hide_banner', '-loglevel', 'error', '-nostdin',
            '-protocol_whitelist','file,pipe', *alpha_decoder(path)]


def preview(path, data, *, size=None):
    # Native Quick Edit fits previews to its available viewport. Preserve the
    # existing browser preview size and bound memory on very large displays.
    width,height=(960,640) if size is None else tuple(max(2,min(1920,int(x))) for x in size)
    scale=f"scale={width}:{height}:force_original_aspect_ratio=decrease:flags=bilinear,format=rgba"
    with preview_slot:
        at = number(data, 'time', 86400*7)
        image = path.suffix.lower() in IMAGE_FORMATS
        if data['mode'] == 'ai':
            if image:
                raise ValueError('Use chroma key or erase areas for still images.')
            mask = region_filter(data)
            from . import matting
            raw = matting.preview(path, at, data['device'], backend().ffmpeg)
            if not mask and size is None:
                return raw
            filters=apply_regions(scale,data) if size is not None else mask
            command = [backend().ffmpeg,'-v','error','-f','image2pipe','-i','pipe:0',
                       '-frames:v','1','-vf',filters,'-c:v','png','-pix_fmt','rgba','-f','image2pipe','pipe:1']
            result = subprocess.run(command, input=raw, capture_output=True, timeout=40, **process_options())
        else:
            filters = scale
            if data['mode'] == 'colour':
                filters += ',' + key_filter(data)
            elif data['mode'] not in ('original','region'):
                raise ValueError('Choose a preview mode.')
            if data['mode'] != 'original':
                filters = apply_regions(filters,data)
            command = [*inputs(path), '-ss', str(0 if image else at), '-i', str(path), '-map','0:v:0',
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

    def start(self, path, data, *, destination=None, ranges=None):
        with self.lock:
            if self.info['state'] == 'running':
                raise ValueError('An export is already running.')
            self.stopping.clear()
            self.info = {'state':'running','progress':0,'name':path.name,'phase':'Preparing'}
            threading.Thread(target=self.run, args=(path,data,destination,ranges), daemon=True).start()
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

    def run(self, path, data, destination=None, ranges=None):
        try:
            image = path.suffix.lower() in IMAGE_FORMATS
            media = media_info(path)
            ext = data['format']
            boxes = regions(data)
            mode = data['mode']
            duration=media['duration']
            if ranges is not None:
                if image or not ranges:
                    raise ValueError('Select a video range.')
                previous=0
                for a,b in ranges:
                    if not 0<=previous<=a<b<=media['duration']+.15:
                        raise ValueError('Invalid video trim.')
                    previous=b
                duration=sum(b-a for a,b in ranges)
            if mode == 'region' and not boxes and ranges is None:
                raise ValueError('Draw an erase area first.')
            if image and ext != 'png':
                raise ValueError('Save still images as transparent PNG.')
            if image and mode == 'ai':
                raise ValueError('Use chroma key or erase areas for still images.')
            options = ['-frames:v','1','-c:v','png','-pix_fmt','rgba','-update','1'] if image else encoding(ext)
            folder = Path(destination) if destination is not None else path.parent
            folder.mkdir(parents=True,exist_ok=True)
            target = folder / f'{path.stem[:80]}-cutout-{uuid.uuid4().hex[:8]}.{ext}'
            with tempfile.TemporaryDirectory(dir=folder, prefix='.render-') as temp:
                output = Path(temp) / ('render.' + ext)
                command = [*inputs(path), '-i',str(path)]
                start = 0
                if mode == 'ai':
                    from . import matting
                    mask = Path(temp) / 'mask.nut'
                    self.info.update(phase='Loading local AI')
                    matting.mask_video(path, mask, data['device'], self, media['duration'])
                    start = 80
                    graph = apply_regions('[video][mask]alphamerge',data)
                    command += ['-i',str(mask)]
                    graph = ('[0:v:0]split[video][ref];[1:v:0][ref]scale=rw:rh:flags=bicubic[mask];'
                             + graph + '[out]')
                elif mode in ('colour','region'):
                    filters = key_filter(data) if mode == 'colour' else 'format=rgba'
                    graph='[0:v:0]'+apply_regions(filters,data)+'[out]'
                else:
                    raise ValueError('Choose a removal mode.')
                if ranges and len(ranges)>1:
                    # Join kept spans in memory, retaining alpha after keying.
                    streams=[('v','[out]',''),('a','[0:a:0]','a')] if media['audio'] else [('v','[out]','')]
                    maps=[]
                    for kind,source,prefix in streams:
                        graph+=f';{source}{prefix}split={len(ranges)}'+''.join(f'[{kind}{i}]' for i in range(len(ranges)))
                        for i,(a,b) in enumerate(ranges):
                            graph+=f';[{kind}{i}]{prefix}trim=start={a:.9f}:end={b:.9f},{prefix}setpts=PTS-STARTPTS[{kind}t{i}]'
                        graph+=';'+''.join(f'[{kind}t{i}]' for i in range(len(ranges)))
                        graph+=f'concat=n={len(ranges)}:v={int(kind=="v")}:a={int(kind=="a")}[{kind}join]'
                        maps+=['-map',f'[{kind}join]']
                    command+=['-filter_complex',graph,*maps]
                else:
                    command+=['-filter_complex',graph,'-map','[out]']
                    if not image:command+=['-map','0:a?']
                    if ranges:
                        command+=['-ss',f'{ranges[0][0]:.9f}','-t',f'{duration:.9f}']
                if not image:
                    command+=['-fps_mode','passthrough']
                command += [*options,'-progress','pipe:1','-nostats',str(output)]
                self.encode(command, duration or 1, start)
                result = media_info(output)
                if (sorted((result['width'],result['height'])) != sorted((media['width'],media['height'])) or
                        result['audio'] != media['audio'] or
                        (not image and abs(result['duration']-duration) > max(.15,2/media['fps']))):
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
