"""Explicit one-time setup. No videos or other user data are sent."""
import hashlib
from pathlib import Path
import subprocess
import sys
import urllib.request

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tools.meme_studio.matting import MODEL, DIGEST

URL = 'https://github.com/PeterL1n/RobustVideoMatting/releases/download/v1.0.0/' + MODEL.name

if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser(description='Install optional local human matting (RVM, GPL-3.0).')
    parser.add_argument('--directml', action='store_true', help='Use DirectML on compatible Windows GPUs')
    args = parser.parse_args()
    runtime = 'onnxruntime-directml' if args.directml else 'onnxruntime'
    subprocess.run([sys.executable,'-m','pip','install','--only-binary=:all:',
                    'numpy>=1.26','av>=14',runtime], check=True)
    if not MODEL.exists() or hashlib.sha256(MODEL.read_bytes()).hexdigest() != DIGEST:
        print('Downloading Robust Video Matting MobileNetV3 from the official release…')
        with urllib.request.urlopen(URL, timeout=90) as response:
            weights = response.read(16*1024*1024)
        if hashlib.sha256(weights).hexdigest() != DIGEST:
            raise ValueError('The downloaded model failed verification.')
        MODEL.parent.mkdir(exist_ok=True, parents=True)
        temp = MODEL.with_suffix('.part')
        temp.write_bytes(weights)
        temp.replace(MODEL)
    from tools.meme_studio.matting import session
    print('Local AI ready:', session('auto').get_providers())
