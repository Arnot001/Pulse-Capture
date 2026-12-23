"""Independent clip framing, save/reopen, source preview and actual output."""
from dataclasses import replace
from pathlib import Path
import shutil
import json
import subprocess
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from editor.cuts import CutPlan
from editor.edit_history import EditHistory, EditSnapshot
from editor.ffmpeg_export import build_export_command
from editor.media import probe_media
from editor.models import TrimRange
from editor.preview import preview_command
from editor.playback_preview import playback_command
from editor.project_file import load_project, save_project
from editor.sequence import SourceClip, project_media, split_clip
from editor.transforms import Crop, EditOptions


class ClipFramingCallbackTests(unittest.TestCase):
    def setup_window(self):
        from editor.editor_window import EditorWindow
        from editor.models import MediaInfo
        from editor.transforms import SHORTS_FORMAT
        original=SourceClip.from_media(MediaInfo(Path('source.mp4'),2,640,360,30,False))
        seq,_=split_clip((original,),0,1)
        media=project_media(seq)
        edits=replace(EditOptions().with_format(media,SHORTS_FORMAT),sequence=seq)
        w=SimpleNamespace(media=media,edits=edits,trim=TrimRange(0,2),cuts=CutPlan(),position=.5,
                          exporter=SimpleNamespace(busy=False),closing=False,stop_play=Mock(),
                          sequence_ui=Mock(),refresh_crop_guide=Mock(),update_timeline=Mock(),
                          overlay_tools=Mock(),polish_tools=Mock(),note=Mock())
        return w,EditorWindow.crop_changed

    def test_editor_callback_changes_only_clip_at_playhead(self):
        w,change=self.setup_window()
        left=Crop(0,20,180,320)
        right=Crop(450,60,144,256)
        change(w,left);w.position=1.5;change(w,right)
        self.assertEqual(tuple(c.framing for c in w.edits.sequence),(left,right))
        self.assertEqual(w.sequence_ui.record.call_count,2)
        w.note.configure.assert_not_called()

    def test_legacy_moving_crop_remains_editable_in_split_project(self):
        w,change=self.setup_window()
        first=w.edits.crop
        motion=w.edits.crop_motion.at(w.media,first,0)
        w.edits=replace(w.edits,crop_motion=motion)
        moved=first.moved(w.media,0,0)
        change(w,moved)
        self.assertEqual(w.edits.crop_motion.keyframes[-1].x,moved.x)
        self.assertFalse(w.edits.independently_framed)
        w.note.configure.assert_not_called()

@unittest.skipUnless(shutil.which('ffmpeg') and shutil.which('ffprobe'), 'FFmpeg required')
class ClipFramingTests(unittest.TestCase):
    def test_split_two_subjects(self):
        ffmpeg=shutil.which('ffmpeg')
        def run(cmd):
            result=subprocess.run(cmd,capture_output=True,timeout=60)
            self.assertEqual(result.returncode,0,result.stderr.decode(errors='replace'))
            return result.stdout
        with tempfile.TemporaryDirectory() as directory:
            folder=Path(directory)
            source=folder/'two subjects.mp4'
            run([ffmpeg,'-v','error','-f','lavfi','-i',
                 'color=red:s=320x180:r=30,drawbox=x=160:y=0:w=160:h=180:c=blue:t=fill',
                 '-f','lavfi','-i','sine=440','-t','2','-threads','1','-c:v','libx264','-c:a','aac',str(source)])
            original=SourceClip.from_media(probe_media(shutil.which('ffprobe'),source))
            left=Crop(0,10,160,160)
            right=Crop(200,30,100,100)
            split,_=split_clip((replace(original,framing=left),),0,1)
            self.assertEqual([c.framing for c in split],[left,left])
            media=project_media(split)
            edits=replace(EditOptions(sequence=split).with_format(media,'1:1 Square'),sequence=split)
            trim=TrimRange(0,media.duration)
            before=EditSnapshot(trim,CutPlan(),edits)
            edits=edits.with_clip_crop(media,1,right)
            after=replace(before,edits=edits)
            history=EditHistory(before);history.record(after)
            self.assertEqual(history.undo(),before)
            self.assertEqual(history.redo(),after)
            self.assertEqual(edits.crop_at(media,.5),left)
            self.assertEqual(edits.crop_at(media,1),right)
            self.assertEqual(edits.sequence[0].framing,left)
            path=folder/'project.json';save_project(path,media,after)
            self.assertEqual(load_project(path),(media,after))
            output=folder/'switch.mp4'
            run(build_export_command(ffmpeg,media,trim,output,edits))
            rendered=probe_media(shutil.which('ffprobe'),output)
            self.assertTrue(rendered.has_audio)
            self.assertAlmostEqual(rendered.duration,2,delta=.08)
            def dominant(rgb,channel):
                self.assertGreater(rgb[channel],max(rgb[(channel+1)%3],rgb[(channel+2)%3])+50)
            for at,channel in ((.5,0),(1.5,2)):
                ppm=run(preview_command(ffmpeg,media,at,32,32,edits,False,trim=trim,cuts=CutPlan()))
                size=32*32*3
                dominant(ppm[-size:][(16*32+16)*3:(16*32+17)*3],channel)
                rgb=run([ffmpeg,'-v','error','-ss',str(at),'-i',str(output),'-frames:v','1',
                         '-vf','scale=32:32','-pix_fmt','rgb24','-f','rawvideo','pipe:1'])
                dominant(rgb[(16*32+16)*3:(16*32+17)*3],channel)
            # Continuous playback uses the same framing even across the split.
            frames=run(playback_command(ffmpeg,media,0,2,trim,CutPlan(),edits,32,32,None))
            n=32*32*3
            for index,channel in ((15,0),(45,2)):
                pos=index*n+(16*32+16)*3
                dominant(frames[pos:pos+3],channel)
            # Older project files did not contain per-clip framing.
            legacy=replace(after,edits=replace(edits,sequence=tuple(replace(c,framing=None) for c in split)))
            save_project(path,media,legacy)
            data=json.loads(path.read_text())
            for item in data['state']['values']['edits']['values']['sequence']:
                del item['values']['framing']
            path.write_text(json.dumps(data))
            self.assertEqual(load_project(path),(media,legacy))
            # Crop-tool preview must still show the whole source canvas.
            raw=run(preview_command(ffmpeg,media,1.5,320,180,edits,True))
            self.assertIn(b'320 180',raw[:32])

    def test_shorts_switch_with_timed_caption_and_picture_overlay(self):
        from editor.transforms import SHORTS_FORMAT
        from editor.text_overlay import Caption, TextOverlay, TextResources, resolve_font
        from editor.imported_media import create_clip
        from editor.typography import CaptionStyle
        try: resolve_font()
        except ValueError: self.skipTest('Text render test requires a usable font')
        ffmpeg=shutil.which('ffmpeg')
        ffprobe=shutil.which('ffprobe')
        def run(cmd):
            result=subprocess.run(cmd,capture_output=True,timeout=90)
            self.assertEqual(result.returncode,0,result.stderr.decode(errors='replace')[-2500:])
            return result.stdout
        with tempfile.TemporaryDirectory() as directory:
            folder=Path(directory)
            source=folder/'speakers.mp4'
            run([ffmpeg,'-v','error','-f','lavfi','-i',
                 'color=red:s=640x360:r=30,drawbox=x=320:y=0:w=320:h=360:c=blue:t=fill',
                 '-f','lavfi','-i','sine=440','-t','2','-threads','1','-c:v','libx264','-c:a','aac',str(source)])
            original=SourceClip.from_media(probe_media(ffprobe,source))
            seq,_=split_clip((original,),0,1)
            media=project_media(seq)
            edits=replace(EditOptions().with_format(media,SHORTS_FORMAT),sequence=seq)
            edits=edits.with_clip_crop(media,.5,Crop(0,20,180,320))
            edits=edits.with_clip_crop(media,1.5,Crop(450,60,144,256))
            photo=folder/'overlay.png'
            run([ffmpeg,'-v','error','-f','lavfi','-i','color=lime:s=64x64:r=1',
                 '-frames:v','1','-threads','1',str(photo)])
            overlay=replace(create_clip(ffprobe,photo,1,2,'Picture in picture'),scale=.18)
            edits=replace(edits,text=TextOverlay(captions=(Caption(.1,.8,'LEFT',style=CaptionStyle(font_size=144,animation='none')),Caption(1.1,1.8,'RIGHT',style=CaptionStyle(font_size=144,animation='none')))),
                          media_clips=(overlay,))
            trim=TrimRange(0,2)
            output=folder/'short.mp4'
            with TextResources(edits.text) as resources:
                run(build_export_command(ffmpeg,media,trim,output,edits,text_resources=resources))
                for at,channel in ((.5,0),(1.5,2)):
                    ppm=run(preview_command(ffmpeg,media,at,90,160,edits,False,resources,trim,CutPlan()))
                    still=ppm[-90*160*3:]
                    rgb=run([ffmpeg,'-v','error','-ss',str(at),'-i',str(output),'-frames:v','1',
                             '-vf','scale=90:160','-pix_fmt','rgb24','-f','rawvideo','pipe:1'])
                    for pixels in (still,rgb):
                        mid=(80*90+45)*3
                        self.assertGreater(pixels[mid+channel],200)
                        # The caption persists near the bottom of the portrait canvas.
                        bottom=pixels[120*90*3:]
                        self.assertTrue(any(min(bottom[i:i+3])>145 for i in range(0,len(bottom),3)), (at, max(min(bottom[i:i+3]) for i in range(0,len(bottom),3))))
                        corner=(7*90+84)*3
                        if at>1:self.assertGreater(pixels[corner+1],150)
                        else:self.assertGreater(pixels[corner],200)
            result=probe_media(ffprobe,output)
            self.assertEqual((result.width,result.height),(1080,1920))
            self.assertTrue(result.has_audio)


if __name__=='__main__':
    unittest.main()
