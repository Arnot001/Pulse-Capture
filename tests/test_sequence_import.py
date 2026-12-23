"""Add Clip selection, mixed input handling and real sequence export."""
from pathlib import Path
from queue import Queue
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import Mock, patch
import os
import shutil
import subprocess
import unittest

from capture.ffmpeg_backend import Backend
from editor.cuts import CutPlan
from editor.ffmpeg_export import build_export_command
from editor.models import MediaInfo, TrimRange
from editor.media import probe_media
from editor.project_file import load_project, save_project
from editor.edit_history import EditSnapshot
from editor.sequence import SourceClip, project_media
from editor.sequence_import import CLIP_FILE_TYPES, IMAGE_CLIP_SECONDS, import_sequence_clips
from editor.sequence_ui import SequenceControls
from editor.transforms import EditOptions

class AddClipUITests(unittest.TestCase):
    def test_picker_accepts_mixed_selection_and_reports_failure(self):
        controls=object.__new__(SequenceControls)
        controls.w=SimpleNamespace(media=object(),exporter=SimpleNamespace(busy=False),
                                   closing=False,closed=False,backend=object(),note=Mock(),
                                   output_folder=Path('.'),after=Mock())
        controls.loading=False
        controls.results=Queue()
        controls.clips=Mock(return_value=('old',))
        controls.change=Mock()
        with patch('editor.sequence_ui.filedialog.askopenfilenames',return_value=('one.mp4','two.PNG','bad.xyz')) as picker, \
             patch('editor.sequence_ui.import_sequence_clips',return_value=(('new1','new2'),('bad.xyz: unsupported',))) as importer, \
             patch('editor.sequence_ui.threading.Thread') as thread, \
             patch('editor.sequence_ui.messagebox.showwarning') as warning:
            controls.add()
            self.assertEqual(picker.call_args.kwargs['filetypes'],CLIP_FILE_TYPES)
            for ext in ('mp4','mov','webm','mkv','avi','png','jpg','webp'):
                self.assertIn('*.'+ext,CLIP_FILE_TYPES[0][1])
            thread.call_args.kwargs['target']()
            controls.poll_import()
            self.assertEqual(importer.call_args.args[1],('one.mp4','two.PNG','bad.xyz'))
            self.assertEqual(controls.change.call_args.args[0],('old','new1','new2'))
            self.assertIn('bad.xyz',warning.call_args.args[1])
            self.assertFalse(controls.loading)

    def test_all_invalid_does_not_change_existing_project(self):
        controls=object.__new__(SequenceControls)
        controls.w=SimpleNamespace(closed=False,closing=False,note=Mock())
        controls.loading=True
        controls.results=Queue()
        controls.results.put(((),('bad.avi: unreadable',)))
        controls.change=Mock()
        with patch('editor.sequence_ui.messagebox.showwarning') as warning:
            controls.poll_import()
        controls.change.assert_not_called()
        self.assertIn('bad.avi',warning.call_args.args[1])
        self.assertFalse(controls.loading)

@unittest.skipUnless(os.environ.get('PULSE_RUN_FFMPEG_TESTS')=='1','Opt-in FFmpeg')
class MixedSequenceTests(unittest.TestCase):
    def test_mixed_formats_reuse_invalid_files_and_saved_export(self):
        ffmpeg,ffprobe=shutil.which('ffmpeg'),shutil.which('ffprobe')
        self.assertTrue(ffmpeg and ffprobe)
        backend=Backend(ffmpeg,ffprobe,False)
        def run(*args):
            p=subprocess.run(args,capture_output=True,timeout=90)
            self.assertEqual(p.returncode,0,p.stderr.decode(errors='replace')[-3000:])
            return p.stdout
        with TemporaryDirectory() as folder:
            root=Path(folder)
            videos=[]
            for ext,codec in (('mp4','libx264'),('mov','libx264'),('webm','libvpx-vp9'),
                              ('mkv','libx264'),('avi','mpeg4')):
                path=root/('video.'+ext)
                run(ffmpeg,'-v','error','-f','lavfi','-i','color=red:s=160x90:r=30:d=0.5',
                    '-c:v',codec,'-threads','1','-pix_fmt','yuv420p',str(path))
                videos.append(path)
            images=[]
            for ext in ('png','jpg','webp'):
                path=root/('image.'+ext)
                run(ffmpeg,'-v','error','-f','lavfi','-i','color=blue:s=160x90:r=1:d=1',
                    '-frames:v','1','-threads','1',str(path))
                images.append(path)
            invalid=root/'corrupt.jpg';invalid.write_bytes(b'not image data')
            unsupported=root/'unknown.txt';unsupported.write_bytes(b'not video data')
            corrupt=root/'corrupt.mp4';corrupt.write_bytes(b'not video data')
            paths=videos+images+[videos[0],invalid,unsupported,corrupt]
            originals={p:p.read_bytes() for p in paths}
            clips,errors=import_sequence_clips(backend,paths,root/'Image Project Sources')
            self.assertEqual(len(clips),9,errors)
            self.assertEqual(len(errors),3,errors)
            for name in ('corrupt.jpg','corrupt.mp4','unknown.txt'):
                self.assertTrue(any(name in e for e in errors))
            self.assertEqual(len(set(c.id for c in clips)),9)
            self.assertEqual(clips[0].media.path,clips[-1].media.path)
            self.assertTrue(all(c.duration==IMAGE_CLIP_SECONDS for c in clips[5:8]))
            self.assertTrue(all(c.media.path.is_file() for c in clips))
            # Use every selected container on the actual timeline; trim the
            # generated stills to a half second to keep test export bounded.
            from dataclasses import replace
            seq=tuple(replace(c,end=min(.5,c.end)) for c in clips)
            media=project_media(seq)
            edits=EditOptions(sequence=seq)
            state=EditSnapshot(TrimRange(0,media.duration),CutPlan(),edits)
            project=root/'mixed.pulse.json'
            save_project(project,media,state)
            loaded_media,loaded=load_project(project)
            self.assertEqual((loaded_media,loaded),(media,state))
            output=root/'mixed.mp4'
            run(*build_export_command(ffmpeg,loaded_media,loaded.trim,output,loaded.edits,cuts=loaded.cuts))
            result=probe_media(ffprobe,output)
            self.assertAlmostEqual(result.duration,4.5,delta=.08)
            for i in range(len(seq)):
                rgb=run(ffmpeg,'-v','error','-ss',str(i*.5+.2),'-i',str(output),
                        '-frames:v','1','-vf','scale=2:2','-pix_fmt','rgb24','-f','rawvideo','pipe:1')
                channel=2 if 5<=i<=7 else 0
                self.assertGreater(rgb[channel],200,(i,rgb))
                self.assertLess(rgb[2-channel],50,(i,rgb))
            self.assertEqual({p:p.read_bytes() for p in paths},originals)
