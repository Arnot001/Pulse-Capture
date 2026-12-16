from dataclasses import replace
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from editor.imported_media import create_clip
from editor.overlay_crop import find_bars, FULL, detect_edges
from editor.project_file import encode,decode
from editor.media import probe_media
from editor.models import TrimRange
from editor.cuts import CutPlan
from editor.transforms import EditOptions
from editor.preview import preview_command
from editor.playback_preview import playback_command
from editor.ffmpeg_export import build_export_command

class BarTest(unittest.TestCase):
    def test_no_false_crop(self):
        for alpha in (0,255):
            self.assertEqual(detect_edges(bytes([0,0,0,alpha])*100,10,10),(0,0,0,0))

    @unittest.skipUnless(shutil.which('ffmpeg') and shutil.which('ffprobe'),'FFmpeg required')
    def test_webm_on_blue(self):
        with tempfile.TemporaryDirectory() as folder:
            src=Path(folder)/'bars.webm'
            base=Path(folder)/'blue.mp4'
            out=Path(folder)/'out.mp4'
            def run(*args):
                result=subprocess.run(args,capture_output=True,timeout=30)
                self.assertEqual(result.returncode,0,result.stderr[-800:])
                return result.stdout
            run('ffmpeg','-v','error','-f','lavfi','-i','color=black@0:s=320x180:d=1,format=rgba,drawbox=0:0:70:180:black:t=fill:replace=1,drawbox=250:0:70:180:black:t=fill:replace=1,drawbox=120:30:80:100:red:t=fill:replace=1',
                '-f','lavfi','-i','sine=d=1','-c:v','libvpx-vp9','-pix_fmt','yuva420p','-c:a','libopus',str(src))
            run('ffmpeg','-v','error','-f','lavfi','-i','color=blue:s=320x180:d=1',str(base))
            media=probe_media('ffprobe',base)
            clip=replace(create_clip('ffprobe',src,0,1,'Picture in picture'),scale=1)
            crop=find_bars('ffmpeg',clip)
            self.assertAlmostEqual(crop[0],70/320,delta=.005)
            self.assertAlmostEqual(crop[2],250/320,delta=.005)
            clip=replace(clip,crop_rect=crop)
            self.assertEqual(decode(encode(clip)),clip)
            edits=EditOptions(media_clips=(clip,))
            trim=TrimRange(0,1)
            def check(raw):
                for x in (20,90,290):
                    i=(90*320+x)*3
                    self.assertGreater(raw[i+2],200)
                self.assertGreater(raw[(90*320+160)*3],200)
            check(run(*preview_command('ffmpeg',media,.2,320,180,edits,False,trim=trim,cuts=CutPlan())).split(b'\n',3)[3])
            check(run(*playback_command('ffmpeg',media,.2,.5,trim,CutPlan(),edits,320,180,None)))
            run(*build_export_command('ffmpeg',media,trim,out,edits))
            self.assertTrue(probe_media('ffprobe',out).has_audio)
            check(run('ffmpeg','-v','error','-ss','0.2','-i',str(out),'-frames:v','1','-pix_fmt','rgb24','-f','rawvideo','pipe:1'))

            # Full-width landscape cutout moved left on a portrait background.
            from editor.imported_media import with_media_position
            portrait=Path(folder)/'portrait.mp4'
            run('ffmpeg','-v','error','-f','lavfi','-i','color=blue:s=180x320:d=1',str(portrait))
            media=probe_media('ffprobe',portrait)
            moved=with_media_position(clip,-50,90,180,320)
            edits=EditOptions(media_clips=(moved,))
            def driver(raw):
                self.assertGreater(raw[(140*180+40)*3],200)
                self.assertGreater(raw[(140*180+90)*3+2],200)
            driver(run(*preview_command('ffmpeg',media,.2,180,320,edits,False,trim=trim,cuts=CutPlan())).split(b'\n',3)[3])
            driver(run(*playback_command('ffmpeg',media,.2,.5,trim,CutPlan(),edits,180,320,None)))
            result=Path(folder)/'driver.mp4'
            run(*build_export_command('ffmpeg',media,trim,result,edits))
            driver(run('ffmpeg','-v','error','-ss','0.2','-i',str(result),'-frames:v','1','-pix_fmt','rgb24','-f','rawvideo','pipe:1'))
