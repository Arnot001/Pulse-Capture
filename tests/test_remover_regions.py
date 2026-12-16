"""Region erasing uses the same normalised coordinates in preview and export."""
import io
import os
from pathlib import Path
import shutil
import struct
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from capture.ffmpeg_backend import Backend
from editor.imported_media_ui import latest_cutout
from tools.meme_studio import removal as bg


class RegionTests(unittest.TestCase):
    def test_rejects_invalid_regions(self):
        for value in (None, {}, [[0, 0, 1, 2]], [[0, 0, 0, 1]], [[.8, 0, .2, 1]],
                      [[0, 0, float('nan'), 1]], [[0, True, 1, 1]],
                      [[0, 0, 1, '1']], [[0, 0, 1, 1]]*21):
            with self.subTest(value=value), self.assertRaises(ValueError):
                bg.region_filter({'regions':value})

    def test_legacy_filter_is_unchanged_without_regions(self):
        self.assertEqual(bg.region_filter({}), '')
        self.assertEqual(bg.apply_regions('format=rgba', {}), 'format=rgba')
        self.assertEqual(bg.region_filter({'regions':[]}), '')

    def test_image_path_stays_in_library(self):
        with TemporaryDirectory() as folder:
            library = Path(folder)
            image = library/'cutout.png'
            image.write_bytes(b'png')
            self.assertEqual(bg.source(library,'cutout.png',include_images=True),image)
            with self.assertRaises(ValueError):
                bg.source(library,'cutout.png')
            with self.assertRaises(ValueError):
                bg.source(library,'../cutout.png',include_images=True)


@unittest.skipUnless(os.environ.get('PULSE_RUN_FFMPEG_TESTS')=='1', 'Opt-in FFmpeg')
class RegionRenderTests(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.folder = Path(self.tmp.name)
        self.ff, self.fp = shutil.which('ffmpeg'), shutil.which('ffprobe')
        self.assertTrue(self.ff and self.fp)
        self.enterContext(patch.object(bg,'backend',return_value=Backend(self.ff,self.fp,False)))
        self.src = self.folder/'source.mp4'
        self.run_ff(self.ff,'-v','error','-f','lavfi','-i','color=lime:s=192x108:r=30:d=1',
                    '-f','lavfi','-i','sine=frequency=520:duration=1','-vf',
                    'drawbox=x=56:y=20:w=80:h=68:color=red:t=fill',
                    '-c:v','libx264','-c:a','aac',str(self.src))

    def run_ff(self,*args,input=None):
        result = subprocess.run(args,input=input,capture_output=True,timeout=40)
        self.assertEqual(result.returncode,0,result.stderr.decode(errors='replace'))
        return result.stdout

    def check_alpha(self, raw, width, height, *, keyed):
        # The rectangle covers the left part of the red foreground.
        self.assertLess(raw[int(.5*height)*width+int(.32*width)],8)
        # Another portion of the red foreground must remain fully opaque.
        self.assertGreater(raw[int(.5*height)*width+int(.62*width)],245)
        if keyed:
            self.assertLess(raw[0],8)
        else:
            self.assertGreater(raw[0],245)

    def test_preview_fits_small_and_maximised_viewports(self):
        # Real vertical footage, with the same mask at both viewport sizes.
        portrait=self.folder/'portrait.mp4'
        self.run_ff(self.ff,'-v','error','-i',str(self.src),'-vf','transpose=1',
                    '-c:v','libx264','-an',str(portrait))
        data=dict(mode='colour',time=.2,colour='#00ff00',tolerance=18,softness=12,
                  spill=50,regions=[[.2,.2,.5,.5]])
        for size in ((650,440),(1450,820)):
            frame=bg.preview(portrait,data,size=size)
            w,h=struct.unpack('>II',frame[16:24])
            self.assertEqual(h,size[1])
            self.assertAlmostEqual(w/h,108/192,delta=.005)
            alpha=self.run_ff(self.ff,'-v','error','-i','pipe:0','-vf','alphaextract',
                              '-pix_fmt','gray','-f','rawvideo','pipe:1',input=frame)
            self.assertLess(alpha[0],8)
            self.assertLess(alpha[int(.4*h)*w+int(.4*w)],8)
            self.assertGreater(alpha[int(.55*h)*w+int(.55*w)],245)
        # Existing browser default remains unchanged.
        self.assertEqual(struct.unpack('>II',bg.preview(portrait,data)[16:24]),(360,640))

    def test_trim_and_key_in_one_job(self):
        from editor.background_remover_ui import cutout_ranges
        from editor.sequence import SourceClip
        from editor.models import TrimRange
        from editor.cuts import CutPlan,CutRange
        from types import SimpleNamespace
        clip=SourceClip('source',bg.probe_media(self.fp,self.src),.1,.9)
        w=SimpleNamespace(sequence_ui=SimpleNamespace(clips=lambda:(clip,)),
                          trim=TrimRange(.1,.7),cuts=CutPlan())
        for ext in ('webm','mov'):
            if ext=='mov':w.cuts=CutPlan((CutRange(.3,.5),))
            ranges=cutout_ranges(w,(0,clip))
            self.assertAlmostEqual(ranges[0][0],.2)
            self.assertAlmostEqual(ranges[-1][1],.8)
            folder=self.folder/ext
            job=bg.Job()
            job.run(self.src,dict(mode='colour',format=ext,colour='#00ff00',
                    tolerance=18,softness=12,spill=50,regions=[[.25,.2,.5,.6]]),folder,ranges)
            self.assertEqual(job.info['state'],'done',job.info)
            dest=latest_cutout(folder)
            self.assertEqual(list(folder.iterdir()),[dest])
            self.assertAlmostEqual(bg.media_info(dest)['duration'],.6 if ext=='webm' else .4,delta=.04)
            self.assertTrue(bg.media_info(dest)['audio'])
            alpha=self.run_ff(*bg.inputs(dest),'-i',str(dest),'-frames:v','1','-vf','alphaextract',
                              '-pix_fmt','gray','-f','rawvideo','pipe:1')
            self.check_alpha(alpha,192,108,keyed=True)
            if ext=='webm':
                job.run(dest,dict(mode='region',format=ext),folder,((.1,.4),))
                self.assertEqual(job.info['state'],'done',job.info)
                alpha=self.run_ff(*bg.inputs(latest_cutout(folder)),'-i',str(latest_cutout(folder)),
                                  '-frames:v','1','-vf','alphaextract','-pix_fmt','gray','-f','rawvideo','pipe:1')
                self.check_alpha(alpha,192,108,keyed=True)

    def test_masks_in_both_video_formats_and_preserves_audio(self):
        source_bytes = self.src.read_bytes()
        for ext, mode in [('webm','colour'),('mov','region')]:
            data = dict(mode=mode,format=ext,time=.2,colour='#00ff00',tolerance=18,
                        softness=12,spill=50,regions=[[.25,.2,.5,.6]])
            job = bg.Job()
            job.run(self.src,data)
            self.assertEqual(job.info['state'],'done',job.info)
            dest = self.folder/job.info['name']
            self.assertEqual(latest_cutout(self.folder),dest)
            self.assertTrue(bg.media_info(dest)['audio'])
            pcm = self.run_ff(self.ff,'-v','error','-i',str(dest),'-map','0:a:0','-ar','8000',
                              '-ac','1','-f','s16le','pipe:1')
            self.assertGreater(len(set(pcm)),50)
            alpha = self.run_ff(*bg.inputs(dest),'-i',str(dest),'-frames:v','1','-vf','alphaextract',
                                '-pix_fmt','gray','-f','rawvideo','pipe:1')
            self.check_alpha(alpha,192,108,keyed=mode=='colour')
            preview = bg.preview(self.src,data)
            # Scale the preview to the source dimensions for equivalent sampling.
            alpha_preview = self.run_ff(self.ff,'-v','error','-i','pipe:0','-vf',
                                        'format=rgba,alphaextract,scale=192:108','-pix_fmt','gray',
                                        '-f','rawvideo','pipe:1',input=preview)
            self.check_alpha(alpha_preview,192,108,keyed=mode=='colour')
        self.assertEqual(self.src.read_bytes(),source_bytes)

    def test_erase_existing_transparency_without_restoring_background(self):
        keyed = bg.Job()
        keyed.run(self.src,dict(mode='colour',format='webm',time=0,colour='#00ff00',
                                tolerance=18,softness=12,spill=50))
        self.assertEqual(keyed.info['state'],'done',keyed.info)
        cutout = self.folder/keyed.info['name']
        before = cutout.read_bytes()
        erased = bg.Job()
        erased.run(cutout,dict(mode='region',format='webm',
                               regions=[[.25,.2,.5,.6],[.5,.2,.55,.4]]))
        self.assertEqual(erased.info['state'],'done',erased.info)
        dest = self.folder/erased.info['name']
        self.assertEqual(cutout.read_bytes(),before)
        alpha = self.run_ff(*bg.inputs(dest),'-i',str(dest),'-frames:v','1','-vf','alphaextract',
                            '-pix_fmt','gray','-f','rawvideo','pipe:1')
        self.check_alpha(alpha,192,108,keyed=True)
        self.assertLess(alpha[int(.3*108)*192+int(.52*192)],8)

    def test_still_image_import_export_and_original_preview(self):
        png = self.folder/'picture.png'
        self.run_ff(self.ff,'-v','error','-i',str(self.src),'-frames:v','1',str(png))
        payload = png.read_bytes()
        name = bg.import_asset(self.folder,png.name,io.BytesIO(payload),len(payload))
        imported = self.folder/name
        self.assertEqual(imported.read_bytes(),payload)
        info = bg.media_info(imported)
        self.assertEqual((info['kind'],info['width'],info['height']),('image',192,108))
        data = dict(mode='region',format='png',time=0,regions=[[.25,.2,.5,.6]])
        job = bg.Job()
        job.run(imported,data)
        self.assertEqual(job.info['state'],'done',job.info)
        dest = self.folder/job.info['name']
        self.assertEqual(latest_cutout(self.folder),dest)
        alpha = self.run_ff(self.ff,'-v','error','-i',str(dest),'-vf','alphaextract','-pix_fmt',
                            'gray','-f','rawvideo','pipe:1')
        self.check_alpha(alpha,192,108,keyed=False)
        original = bg.preview(imported,dict(data,mode='original'))
        original_alpha = self.run_ff(self.ff,'-v','error','-i','pipe:0','-vf','alphaextract',
                                     '-pix_fmt','gray','-f','rawvideo','pipe:1',input=original)
        self.assertGreater(min(original_alpha),245)
        self.assertEqual(png.read_bytes(),payload)


if __name__ == '__main__':
    unittest.main()
