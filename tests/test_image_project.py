"""Image-first editing uses a real, reusable video source with normal overlays."""
from dataclasses import replace
import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
import threading
import unittest

from capture.ffmpeg_backend import Backend
from editor.ffmpeg_export import build_export_command
from editor.image_project import ImagePreparationCancelled, image_project_command, prepare_image
from editor.imported_media import create_clip
from editor.media import probe_media
from editor.models import TrimRange
from editor.transforms import EditOptions


class ImageProjectTests(unittest.TestCase):
    def test_invalid_duration_and_non_image_are_rejected(self):
        with TemporaryDirectory() as folder:
            image = Path(folder)/'photo.png'
            image.write_bytes(b'fixture')
            for duration in (False,0,-1,float('nan'),601):
                with self.subTest(duration=duration),self.assertRaises(ValueError):
                    image_project_command('ffmpeg',image,Path(folder)/'output.mp4',duration)
            with self.assertRaises(ValueError):
                image_project_command('ffmpeg',Path(folder)/'missing.jpg',Path(folder)/'output.mp4',10)

    def test_cancel_before_start_leaves_no_project_folder(self):
        with TemporaryDirectory() as folder:
            image = Path(folder)/'photo.png'
            image.write_bytes(b'fixture')
            dest = Path(folder)/'sources'
            cancelled = threading.Event()
            cancelled.set()
            with self.assertRaises(ImagePreparationCancelled):
                prepare_image(Backend('ffmpeg','ffprobe',False),image,10,dest,cancelled)
            self.assertFalse(dest.exists())


@unittest.skipUnless(os.environ.get('PULSE_RUN_FFMPEG_TESTS')=='1', 'Opt-in FFmpeg')
class ImageProjectRenderTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.folder = Path(self.temp.name)
        self.ff,self.fp = shutil.which('ffmpeg'),shutil.which('ffprobe')
        self.assertTrue(self.ff and self.fp)
        self.backend = Backend(self.ff,self.fp,False)
        self.sources = self.folder/'Image Project Sources'

    def run_ff(self,*args):
        result = subprocess.run(args,capture_output=True,timeout=45)
        self.assertEqual(result.returncode,0,result.stderr.decode(errors='replace'))
        return result.stdout

    def frame(self,path,at=.2):
        return self.run_ff(self.ff,'-v','error','-ss',str(at),'-i',str(path),'-frames:v','1',
                           '-pix_fmt','rgb24','-f','rawvideo','pipe:1')

    def test_png_jpeg_webp_duration_and_original_bytes(self):
        for ext in ('png','jpg','webp'):
            image = self.folder/('photo.'+ext)
            self.run_ff(self.ff,'-v','error','-f','lavfi','-i','color=blue:s=192x108:r=1:d=1',
                        '-frames:v','1',str(image))
            before = image.read_bytes()
            prepared = prepare_image(self.backend,image,2.5,self.sources)
            info = probe_media(self.fp,prepared)
            self.assertEqual((info.width,info.height,info.fps,info.has_audio),(192,108,30,False))
            self.assertAlmostEqual(info.duration,2.5,places=3)
            self.assertEqual(image.read_bytes(),before)
            self.assertGreater(self.frame(prepared,2.4)[2],230)
            self.assertEqual(prepared.parent.parent,self.sources)
        self.assertEqual(len(list(self.sources.glob('image-*/photo.mp4'))),3)

    def test_odd_dimensions_are_padded_not_cropped(self):
        image = self.folder/'odd.png'
        self.run_ff(self.ff,'-v','error','-f','lavfi','-i','testsrc=s=101x77:r=1:d=1',
                    '-frames:v','1',str(image))
        result = prepare_image(self.backend,image,1,self.sources)
        info = probe_media(self.fp,result)
        self.assertEqual((info.width,info.height),(102,78))

    def test_transparent_photo_becomes_an_opaque_black_canvas(self):
        image = self.folder/'transparent.png'
        self.run_ff(self.ff,'-v','error','-f','lavfi','-i','color=red@0.0:s=192x108:r=1:d=1,format=rgba',
                    '-frames:v','1',str(image))
        result = prepare_image(self.backend,image,1,self.sources)
        self.assertLess(max(self.frame(result,.5)),12)

    def test_photo_project_exports_with_transparent_video_overlay(self):
        image = self.folder/'background.png'
        self.run_ff(self.ff,'-v','error','-f','lavfi','-i','color=blue:s=192x108:r=1:d=1',
                    '-frames:v','1',str(image))
        source = prepare_image(self.backend,image,2,self.sources)
        media = probe_media(self.fp,source)
        meme = self.folder/'meme.webm'
        self.run_ff(self.ff,'-v','error','-f','lavfi','-i','color=red:s=192x108:r=30:d=1',
                    '-vf','format=rgba,drawbox=x=0:y=0:w=96:h=108:color=black@0:t=fill:replace=1',
                    '-c:v','libvpx-vp9','-pix_fmt','yuva420p','-auto-alt-ref','0',str(meme))
        overlay = replace(create_clip(self.fp,meme,0,media.duration,'Picture in picture'),scale=1)
        final = self.folder/'final.mp4'
        self.run_ff(*build_export_command(self.ff,media,TrimRange(0,2),final,
                                          EditOptions(media_clips=(overlay,))))
        frame = self.frame(final,.5)
        left = (54*192+32)*3
        right = (54*192+150)*3
        self.assertGreater(frame[left+2],220)
        self.assertGreater(frame[right],220)
        self.assertLess(frame[right+2],40)
        self.assertGreater(self.frame(final,1.5)[2],220)


if __name__=='__main__':
    unittest.main()
