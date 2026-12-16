"""Overlay sound uses the same edited-time clock in preview and export."""
from array import array
from dataclasses import replace
import math
import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
import unittest

from capture.ffmpeg_backend import Backend, validate_audio_coverage, validate_output
from editor.audio_preview import audio_preview_command
from editor.cuts import CutPlan, CutRange
from editor.export_job import ExportJob
from editor.ffmpeg_export import build_export_command
from editor.imported_media import create_clip
from editor.media import probe_media
from editor.models import TrimRange
from editor.music import Music
from editor.project_file import decode, encode
from editor.sequence import SourceClip, project_media
from editor.transforms import EditOptions


@unittest.skipUnless(os.environ.get('PULSE_RUN_FFMPEG_TESTS') == '1', 'Opt-in FFmpeg')
class ImportedAudioTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.ff, self.fp = shutil.which('ffmpeg'), shutil.which('ffprobe')
        self.assertTrue(self.ff and self.fp)
        self.silent = self.folder / 'still.mp4'
        self.meme = self.folder / 'cutout.webm'
        self.source = self.folder / 'source.mp4'
        self.run_ff(self.ff, '-v', 'error', '-f', 'lavfi', '-i',
                    'color=blue:s=160x90:r=30:d=4', '-c:v', 'libx264', '-an', str(self.silent))
        self.run_ff(self.ff, '-v', 'error', '-f', 'lavfi', '-i',
                    'color=blue:s=160x90:r=30:d=4', '-f', 'lavfi', '-i',
                    'sine=f=440:r=48000:d=4', '-c:v', 'libx264', '-c:a', 'aac', str(self.source))
        # Two distinguishable tones check source-in and seek, not just track presence.
        self.run_ff(self.ff, '-v', 'error', '-f', 'lavfi', '-i',
                    'color=red:s=160x90:r=30:d=3', '-f', 'lavfi', '-i',
                    'sine=f=660:r=48000:d=1', '-f', 'lavfi', '-i', 'sine=f=880:r=48000:d=2',
                    '-filter_complex',
                    '[0:v]format=rgba,drawbox=x=0:y=0:w=80:h=90:color=black@0:t=fill:replace=1[v];'
                    '[1:a][2:a]concat=n=2:v=0:a=1[a]', '-map', '[v]', '-map', '[a]',
                    '-c:v', 'libvpx-vp9', '-pix_fmt', 'yuva420p', '-auto-alt-ref', '0',
                    '-c:a', 'libopus', str(self.meme))
        self.media = probe_media(self.fp, self.silent)
        self.clip = replace(create_clip(self.fp, self.meme, 1, 4, 'Picture in picture'),
                            end=2.5, source_in=1, scale=1)

    def run_ff(self, *args):
        result = subprocess.run(args, capture_output=True, timeout=45)
        self.assertEqual(result.returncode, 0, result.stderr.decode(errors='replace'))
        return result.stdout

    def pcm(self, path):
        return self.run_ff(self.ff, '-v', 'error', '-i', str(path), '-map', '0:a:0',
                           '-ac', '2', '-ar', '48000', '-f', 's16le', 'pipe:1')

    def tone(self, pcm, at, freq):
        samples = array('h', pcm)[::2]
        start = round(at * 48000)
        segment = samples[start:start+4800]
        self.assertEqual(len(segment), 4800)
        cos = sum(x * math.cos(2*math.pi*freq*i/48000) for i,x in enumerate(segment))
        sin = sum(x * math.sin(2*math.pi*freq*i/48000) for i,x in enumerate(segment))
        return 2 * math.hypot(cos, sin) / len(segment)

    def check_overlay(self, pcm):
        self.assertLess(self.tone(pcm, .2, 880), 40)
        self.assertGreater(self.tone(pcm, 1.2, 880), 1000)
        self.assertLess(self.tone(pcm, 1.2, 660), 100)
        self.assertLess(self.tone(pcm, 3.1, 880), 40)

    def test_transparent_overlay_preview_export_and_audio_coverage(self):
        self.assertTrue(self.clip.has_audio)
        edits = EditOptions(media_clips=(self.clip,))
        preview = audio_preview_command(self.ff, self.media, 0, TrimRange(0, 4), edits=edits)
        self.check_overlay(self.run_ff(*preview))
        final = self.folder / 'final.mp4'
        self.run_ff(*build_export_command(self.ff, self.media, TrimRange(0,4), final, edits))
        validate_audio_coverage(validate_output(self.fp, final, True))
        self.check_overlay(self.pcm(final))
        frame = self.run_ff(self.ff, '-v', 'error', '-ss', '1.2', '-i', str(final),
                            '-frames:v', '1', '-pix_fmt', 'rgb24', '-f', 'rawvideo', 'pipe:1')
        self.assertGreater(frame[(45*160+20)*3+2], 200)   # transparent left half
        self.assertGreater(frame[(45*160+120)*3], 200)   # overlay on right

    def test_seek_past_start_or_end_and_volume(self):
        half = replace(self.clip, audio_volume=.5)
        edits = EditOptions(media_clips=(half,))
        preview = audio_preview_command(self.ff, self.media, 1.5, TrimRange(0,4),
                                        edits=edits, seek_input=True)
        pcm = self.run_ff(*preview)
        self.assertGreater(self.tone(pcm,.2,880), 500)
        self.assertLess(self.tone(pcm,.2,880), 1900)
        self.assertLess(self.tone(pcm,1.2,880),40)
        past = self.run_ff(*audio_preview_command(self.ff,self.media,3,TrimRange(0,4),edits=edits))
        self.assertEqual(len(past), 48000*4)
        self.assertLess(max(map(abs,array('h',past))), 10)

    def test_muted_silent_and_legacy_projects(self):
        for clip in (replace(self.clip, audio_enabled=False),
                     replace(self.clip, audio_volume=0),
                     create_clip(self.fp, self.silent, 0,4)):
            edits = EditOptions(media_clips=(clip,))
            self.assertIsNone(audio_preview_command(self.ff,self.media,0,TrimRange(0,4),edits=edits))
            final = self.folder / ('muted-'+str(clip.audio_volume)+'-'+str(clip.has_audio)+'.mp4')
            self.run_ff(*build_export_command(self.ff,self.media,TrimRange(0,4),final,edits))
            self.assertFalse(probe_media(self.fp,final).has_audio)
        old = encode(self.clip)
        for key in ('has_audio','audio_enabled','audio_volume'):
            del old['values'][key]
        legacy = decode(old)
        self.check_overlay(self.run_ff(*audio_preview_command(
            self.ff,self.media,0,TrimRange(0,4),edits=EditOptions(media_clips=(legacy,)))))

    def test_mix_with_source_audio_after_cuts_and_speed(self):
        media = probe_media(self.fp, self.source)
        cuts = CutPlan((CutRange(1,1.5),))
        trim = TrimRange(0,4)
        clip = replace(self.clip,start=.5,end=1.25)
        edits = EditOptions(speed=2, media_clips=(clip,))
        final = self.folder / 'mixed.mp4'
        self.run_ff(*build_export_command(self.ff,media,trim,final,edits,cuts=cuts))
        pcm = self.pcm(final)
        for data in (pcm, self.run_ff(*audio_preview_command(self.ff,media,0,trim,cuts,edits))):
            self.assertGreater(self.tone(data,.1,440), 1000)
            self.assertGreater(self.tone(data,.7,440), 1000)
            self.assertGreater(self.tone(data,.7,880), 1000)
            self.assertLess(self.tone(data,1.45,880), 50)

    def test_mov_with_music_and_overlapping_imported_audio(self):
        mov = self.folder / 'cutout.mov'
        self.run_ff(self.ff, '-v', 'error', '-c:v', 'libvpx-vp9', '-i', str(self.meme),
                    '-c:v', 'prores_ks', '-profile:v', '4', '-pix_fmt', 'yuva444p10le',
                    '-c:a', 'pcm_s16le', str(mov))
        clip = replace(create_clip(self.fp, mov, 1, 4, 'Picture in picture'),
                       end=2.5, source_in=1, scale=1)
        second = replace(self.clip, start=1.5, end=2.5, source_in=0)
        music = self.folder / 'music.wav'
        self.run_ff(self.ff,'-v','error','-f','lavfi','-i','sine=f=220:r=48000:d=4',str(music))
        edits = EditOptions(media_clips=(clip,second), music=Music(True))
        final = self.folder / 'mov-mixed.mp4'
        self.run_ff(*build_export_command(self.ff,self.media,TrimRange(0,4),final,edits,music_path=music))
        for data in (self.pcm(final), self.run_ff(*audio_preview_command(
                self.ff,self.media,0,TrimRange(0,4),edits=edits,music_path=music))):
            self.assertGreater(self.tone(data,.1,220),100)
            self.assertGreater(self.tone(data,1.7,220),100)
            self.assertGreater(self.tone(data,1.7,660),1000)
            self.assertGreater(self.tone(data,1.7,880),1000)
            self.assertLess(self.tone(data,3.1,880),40)

    def test_silent_image_sequence_and_export_job(self):
        parts = (SourceClip.from_media(self.media),)
        media = project_media(parts)
        edits = EditOptions(sequence=parts, media_clips=(self.clip,))
        self.check_overlay(self.run_ff(*audio_preview_command(self.ff,media,0,TrimRange(0,4),edits=edits)))
        job = ExportJob(Backend(self.ff,self.fp,False))
        job.start(media,TrimRange(0,4),self.folder,edits)
        self.assertTrue(job.wait(45))
        events = []
        while not job.events.empty():
            events.append(job.events.get())
        self.assertEqual(events[-1].kind, 'saved', events[-1].message)
        self.check_overlay(self.pcm(events[-1].path))


if __name__ == '__main__':
    unittest.main()
