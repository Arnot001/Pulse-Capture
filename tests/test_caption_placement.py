from dataclasses import replace
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch
from editor.preview import preview_command
from editor.playback_preview import playback_command
from editor.ffmpeg_export import build_export_command
from editor.media import probe_media
from editor.models import TrimRange
from editor.cuts import CutPlan
from editor.text_overlay import TextOverlay,TextResources,Caption
from editor.typography import CaptionStyle,caption_layout
from editor.imported_media import create_clip
from editor.transforms import EditOptions
from tests.test_live_caption_wrap import TEXT

class Placement(unittest.TestCase):
    def test_wrap(self):
        style=CaptionStyle(font_size=96,box_width=100,max_lines=4)
        size,lines=caption_layout(1080,1920,TEXT,style)
        self.assertEqual(len(lines),4)
        self.assertEqual(' '.join(lines),TEXT)
        self.assertLess(size,96)
        replace(style,free_position=True,x_offset=-.5,y_offset=.5).validate()

    @unittest.skipUnless(shutil.which('ffmpeg') and shutil.which('ffprobe'),'requires ffmpeg')
    def test_caption_on_top(self):
        def run(*cmd):
            p=subprocess.run(cmd,capture_output=True,timeout=25)
            self.assertEqual(p.returncode,0,p.stderr[-700:])
            return p.stdout
        with tempfile.TemporaryDirectory() as folder:
            base,overlay,out=[Path(folder)/name for name in ('base.mp4','overlay.mp4','out.mp4')]
            for path,colour in ((base,'blue'),(overlay,'red')):
                run('ffmpeg','-v','error','-f','lavfi','-i',f'color={colour}:s=360x640:r=30:d=2',str(path))
            media=probe_media('ffprobe',base)
            clip=create_clip('ffprobe',overlay,0,1,'Cutaway')
            trim=TrimRange(0,2)
            style=CaptionStyle(font_size=96,free_position=True,y_offset=.45,animation='none')
            text=TextOverlay(True,'BONNET',position='Centre',style=style,
                captions=(Caption(.4,1.2,'TIMED','Centre',replace(style,y_offset=0)),))
            edits=EditOptions(text=text,media_clips=(clip,),speed=2.)
            def check(raw,active=True):
                def white(a,b):
                    return sum(min(raw[i:i+3])>180 for i in range(a*1080,b*1080,3))
                self.assertGreater(raw[0],180)
                self.assertGreater(white(592,630),50)
                self.assertEqual(white(290,350)>50,active)
            with patch('editor.text_overlay.resolve_font',return_value=Path('unused')),TextResources(text) as res:
                check(run(*preview_command('ffmpeg',media,.6,360,640,edits,False,res,trim,CutPlan())).split(b'\n',3)[3])
                check(run(*playback_command('ffmpeg',media,.6,1.,trim,CutPlan(),edits,360,640,res)))
                run(*build_export_command('ffmpeg',media,trim,out,edits,text_resources=res))
                for at,active in [('0.3',True),('0.8',False)]:
                    check(run('ffmpeg','-v','error','-ss',at,'-i',str(out),'-frames:v','1','-pix_fmt','rgb24','-f','rawvideo','pipe:1'),active)
