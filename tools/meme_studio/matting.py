"""Optional, offline recurrent person matting. Never download a model at runtime."""
from functools import lru_cache
import hashlib
import os
from pathlib import Path
import subprocess
import threading

from capture.ffmpeg_backend import process_options

MODEL = Path(os.environ.get('LOCALAPPDATA', Path.home())) / 'PulseMemeStudio' / 'Models' / 'rvm_mobilenetv3_fp32.onnx'
DIGEST = '88d4531297118f595bf2fd60f6f566aec2e559393802d1f436c380f0cbbd2828'
SETUP = 'For local AI, run python tools/meme_studio/setup_ai.py, then restart Meme Studio with the same Python.'
lock = threading.Lock()


@lru_cache(maxsize=2)
def session(device):
    if device not in ('auto','cpu'):
        raise ValueError('Choose CPU or automatic acceleration.')
    try:
        import av
        import numpy as np
        import onnxruntime as ort
    except (ImportError,OSError) as exc:
        raise ValueError(SETUP) from exc
    if not MODEL.is_file() or hashlib.sha256(MODEL.read_bytes()).hexdigest() != DIGEST:
        raise ValueError(SETUP)
    opts = ort.SessionOptions()
    opts.intra_op_num_threads = min(6, os.cpu_count() or 2)
    opts.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
    opts.enable_mem_pattern = False
    providers = ['CPUExecutionProvider']
    if device == 'auto':
        providers = [p for p in ('CUDAExecutionProvider','DmlExecutionProvider')
                     if p in ort.get_available_providers()] + providers
    try:
        return ort.InferenceSession(str(MODEL), opts, providers=providers)
    except Exception:
        if len(providers) == 1:
            raise
        return session('cpu')


class Matte:
    def __init__(self, device):
        with lock:
            self.model = session(device)
        import numpy as np
        self.states = [np.zeros((1,1,1,1), dtype=np.float32)] * 4

    def frame(self, frame):
        import numpy as np
        # Limit inference memory. Only the mask is resampled for final encoding.
        scale = min(1, 1280 / max(frame.width, frame.height))
        width,height = [max(2,round(x*scale)) for x in (frame.width,frame.height)]
        rgb = frame.reformat(width=width,height=height,format='rgb24').to_ndarray()
        rgb = np.rot90(rgb, round(getattr(frame,'rotation',0)/90))
        src = rgb.transpose(2,0,1)[None].astype(np.float32)/255
        ratio = np.array([min(1,512/max(width,height))],dtype=np.float32)
        inputs = {'src':src,'downsample_ratio':ratio}
        inputs.update({f'r{i}i':state for i,state in enumerate(self.states,1)})
        with lock:
            try:
                out = self.model.run(None, inputs)
            except Exception:
                if self.model.get_providers()[0] == 'CPUExecutionProvider':
                    raise
                self.model = session('cpu')
                out = self.model.run(None, inputs)
        self.states = out[2:]
        return rgb, np.clip(out[1][0,0]*255,0,255).astype(np.uint8)


def preview(path, at, device, ffmpeg):
    matte = Matte(device)
    import av
    import numpy as np
    with av.open(str(path), options={'protocol_whitelist':'file,pipe'}) as clip:
        video = clip.streams.video[0]
        start = video.start_time or 0
        if at:
            clip.seek(start + int(at/video.time_base), stream=video)
        for frame in clip.decode(video):
            if frame.pts is None or (frame.pts-start)*video.time_base >= at-.0005:
                break
        else:
            raise ValueError('Try an earlier frame.')
        rgb, alpha = matte.frame(frame)
    h,w = alpha.shape
    return subprocess.run([ffmpeg,'-v','error','-f','rawvideo','-pix_fmt','rgba','-s',f'{w}x{h}',
                           '-i','pipe:0','-frames:v','1','-c:v','png','-f','image2pipe','pipe:1'],
                          input=np.dstack((rgb,alpha)).tobytes(), capture_output=True,
                          check=True,timeout=30,**process_options()).stdout


def mask_video(path, output, device, job, duration):
    """One lossless, timestamped mask per decoded frame, including variable rates."""
    matte = Matte(device)
    import av
    with av.open(str(path), options={'protocol_whitelist':'file,pipe'}) as clip, av.open(str(output),'w') as masks:
        video = clip.streams.video[0]
        stream = None
        for frame in clip.decode(video):
            job.check()
            if frame.pts is None:
                raise ValueError('This video has missing frame timestamps.')
            _, mask = matte.frame(frame)
            if stream is None:
                start = frame.pts
                stream = masks.add_stream('ffv1',rate=video.average_rate or 30)
                stream.codec_context.width,stream.codec_context.height = mask.shape[1],mask.shape[0]
                stream.codec_context.pix_fmt = 'gray'
                stream.codec_context.time_base = video.time_base
                stream.time_base = video.time_base
            layer = av.VideoFrame.from_ndarray(mask,format='gray')
            layer.pts = frame.pts - start
            layer.time_base = video.time_base
            for packet in stream.encode(layer):
                masks.mux(packet)
            device_name = matte.model.get_providers()[0].replace('ExecutionProvider','')
            job.info.update(phase='Isolating people · '+device_name,
                            progress=min(79,int(80*float(layer.pts*video.time_base)/duration)))
        if stream is None:
            raise ValueError('No readable video frames.')
        for packet in stream.encode():
            masks.mux(packet)
    job.check()
