"""Alpha must survive actual encoding, decoding and reuse in Quick Edit."""
from dataclasses import replace
import io
import os
from pathlib import Path
import shutil
import subprocess
import time

import pytest
from editor.cuts import CutPlan
from editor.ffmpeg_export import build_export_command
from editor.imported_media import create_clip
from editor.models import TrimRange
from editor.preview import preview_command
from editor.transforms import EditOptions
from tools.meme_studio import removal as bg

KEY = dict(mode='colour', colour='#00ff00', tolerance=18, softness=12, spill=50, time=.2)


@pytest.mark.parametrize('change', [
    {'colour':'#ffffoo'}, {'colour':'red,format=rgb24'}, {'softness':float('nan')},
    {'spill':-1}, {'tolerance':101},
])
def test_invalid_filter_inputs(change):
    with pytest.raises(ValueError):
        bg.key_filter({**KEY, **change})


def test_only_library_files_and_complete_imports(tmp_path):
    library = tmp_path/'library'
    library.mkdir()
    (tmp_path/'outside.mp4').write_bytes(b'video')
    for path in ('../outside.mp4', str(tmp_path/'outside.mp4'), 'missing.mp4', 'x:stream.mp4'):
        with pytest.raises(ValueError):
            bg.source(library,path)
    with pytest.raises(ValueError):
        bg.import_video(library,'test.mp4',io.BytesIO(b'0000ftyp'),20)
    assert not list(library.iterdir())


def run(args):
    return subprocess.check_output(args, timeout=50)


@pytest.fixture
def footage(tmp_path,monkeypatch):
    if os.environ.get('PULSE_RUN_FFMPEG_TESTS') != '1':
        pytest.skip('Opt-in FFmpeg')
    from capture.ffmpeg_backend import Backend
    ff,fp = shutil.which('ffmpeg'),shutil.which('ffprobe')
    assert ff and fp
    monkeypatch.setattr(bg,'backend',lambda:Backend(ff,fp,False))
    src = tmp_path/'source.mp4'
    run([ff,'-v','error','-f','lavfi','-i','color=lime:s=192x108:r=30000/1001:d=1',
         '-f','lavfi','-i','sine=frequency=520:duration=1','-vf',
         'drawbox=x=56:y=20:w=80:h=68:color=red:t=fill','-c:v','libx264','-c:a','aac',str(src)])
    return src,ff,fp


@pytest.mark.parametrize('ext,colour', [('mov','#00ff00'),('webm','#00ff00'),('mov','#ff0000')])
def test_key_export_and_capture_overlay(footage,ext,colour):
    src,ff,fp = footage
    original = src.read_bytes()
    with src.open('rb') as stream:
        copy = bg.import_video(src.parent,src.name,stream,len(original))
    assert copy != src.name and (src.parent/copy).read_bytes()==original
    job = bg.Job()
    job.run(src,dict(KEY,format=ext,colour=colour))
    assert job.info['state']=='done',job.info
    result = src.parent/job.info['name']
    info = bg.probe_media(fp,result)
    assert (info.width,info.height)==(192,108)
    assert abs(info.fps-30000/1001)<.01 and abs(info.duration-1)<.05
    pcm = run([ff,'-v','error','-i',str(result),'-map','0:a:0','-ar','8000','-ac','1','-f','s16le','pipe:1'])
    assert abs(len(pcm)-16000)<600 and len(set(pcm))>50
    alpha = run([*bg.inputs(result),'-i',str(result),'-vf','alphaextract','-pix_fmt','gray','-f','rawvideo','pipe:1'])
    assert len(alpha)==30*192*108
    keyed,solid = (0,54*192+96) if colour=='#00ff00' else (54*192+96,0)
    for pos in range(0,len(alpha),192*108):
        assert alpha[pos+keyed]<8 and alpha[pos+solid]>245
    base = src.parent/'base.mp4'
    run([ff,'-v','error','-f','lavfi','-i','color=blue:s=192x108:r=30:d=1',str(base)])
    media = bg.probe_media(fp,base)
    layer = replace(create_clip(fp,result,0,1,'Picture in picture'),scale=1)
    opts = EditOptions(media_clips=(layer,))
    trim = TrimRange(0,1)
    export = src.parent/'composite.mp4'
    run(build_export_command(ff,media,trim,export,opts))
    preview = run(preview_command(ff,media,.3,192,108,opts,False,None,trim,CutPlan())).split(b'\n',3)[3]
    rendered = run([ff,'-v','error','-ss','0.3','-i',str(export),'-frames:v','1','-pix_fmt','rgb24','-f','rawvideo','pipe:1'])
    for frame in (preview,rendered):
        assert frame[3*keyed+2]>210 and frame[3*solid+2]<50
    assert src.read_bytes()==original


def test_cancel_does_not_publish_a_partial_video(footage):
    src,_,_ = footage
    job = bg.Job()
    job.start(src,dict(KEY,format='webm'))
    job.cancel()
    deadline = time.monotonic()+15
    while job.info['state']=='running' and time.monotonic()<deadline:
        time.sleep(.02)
    assert job.info['state']=='cancelled'
    assert list(src.parent.iterdir())==[src]


@pytest.mark.skipif(not os.getenv('PULSE_PERSON_VIDEO'), reason='Optional local AI and a human test clip')
def test_person_matting_preserves_source_frames(tmp_path):
    src = tmp_path/'person.mp4'
    shutil.copyfile(os.environ['PULSE_PERSON_VIDEO'],src)
    info = bg.probe_media(bg.backend().ffprobe,src)
    data = dict(mode='ai',device='cpu',format='mov',time=.5)
    assert bg.preview(src,data).startswith(b'\x89PNG')
    job = bg.Job()
    job.run(src,data)
    assert job.info['state']=='done',job.info
    dest = tmp_path/job.info['name']
    result = bg.probe_media(bg.backend().ffprobe,dest)
    assert (result.width,result.height,result.has_audio)==(info.width,info.height,info.has_audio)
    assert abs(result.fps-info.fps)<.01 and abs(result.duration-info.duration)<.08
    frames = run([*bg.inputs(dest),'-i',str(dest),'-vf','alphaextract,scale=96:54',
                  '-pix_fmt','gray','-f','rawvideo','pipe:1'])
    size = 96*54
    assert len(frames)//size == round(info.fps*info.duration)
    for offset in range(0,len(frames),size):
        values = frames[offset:offset+size]
        assert min(values)<15 and max(values)>230
