import unittest
from pathlib import Path
from unittest.mock import patch
import shutil
import subprocess
from editor.typography import caption_layout,CaptionStyle
from editor.text_overlay import TextOverlay,TextResources,text_filter,Caption

TEXT="it's may, and you finally hear a song on the radio that has nothing to do with fxxkin xmas!"

class LiveWrap(unittest.TestCase):
    def test_portrait_caption(self):
        for size in (40,70):
            style=CaptionStyle(font_size=size,animation='none')
            font,lines=caption_layout(1080,1920,TEXT,style)
            self.assertEqual(font,size)
            self.assertEqual(' '.join(lines),TEXT)
            self.assertGreater(len(lines),3)
            TextOverlay(True,TEXT,style=style).validate()
            Caption(0,2,TEXT,style=style).validate()
            from editor.transforms import EditOptions
            from editor.models import MediaInfo
            media=MediaInfo(Path('portrait.mp4'),4,720,1280,30,False)
            EditOptions(text=TextOverlay(True,TEXT,style=style)).validate(media)
            EditOptions(text=TextOverlay(captions=(Caption(0,2,TEXT,style=style),))).validate(media)
            self.assertEqual(caption_layout(1080,1920,'May\nChristmas',style)[1],['May','Christmas'])

    @unittest.skipUnless(shutil.which('ffmpeg'),'FFmpeg required')
    def test_render_portrait(self):
        for size in (40,70):
            style=CaptionStyle(font_family='Segoe UI',font_size=size,animation='none',
                               bold=False,outline=0,shadow=0,background_enabled=True)
            text=TextOverlay(True,TEXT,style=style)
            with patch('editor.text_overlay.resolve_font',return_value=Path('unused')),TextResources(text) as res:
                vf=text_filter(1080,1920,text,res,source_position=0)
                raw=subprocess.check_output(['ffmpeg','-v','error','-f','lavfi','-i','color=black:s=1080x1920',
                    '-vf',vf+',scale=246:438','-frames:v','1','-f','rawvideo','-pix_fmt','gray','pipe:1'],timeout=15)
                ys=[i//246 for i,v in enumerate(raw) if v>100]
                self.assertGreater(max(ys)-min(ys),22)
                self.assertGreater(min(ys),0)
                self.assertLess(max(ys),437)
