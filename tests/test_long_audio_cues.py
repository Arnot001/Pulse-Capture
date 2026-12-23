"""Regression coverage for full-length user-provided audio cues."""
from array import array
from pathlib import Path
import os
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch
import wave

from editor.reaction_library import ReactionLibrary
from editor.reactions import SoundCue, add_sounds, validate_cues


@unittest.skipUnless(shutil.which('ffmpeg') and shutil.which('ffprobe'), 'Requires FFmpeg')
class LongAudioTests(unittest.TestCase):
    def run_ff(self, *args):
        return subprocess.run([shutil.which('ffmpeg'), '-v', 'error', *args],
                              check=True, capture_output=True, timeout=120).stdout

    def test_long_mp3_import_full_duration_trim_and_mix(self):
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, PULSE_REACTION_LIBRARY=directory):
            folder = Path(directory)
            source = folder/'long.mp3'
            self.run_ff('-f', 'lavfi', '-i', 'sine=frequency=640:duration=45', str(source))
            library = ReactionLibrary()
            result = library.import_many([source], 'sfx', shutil.which('ffmpeg'), shutil.which('ffprobe'))
            self.assertEqual(result['errors'], [])
            key = result['added'][0]
            self.assertAlmostEqual(library.metadata(key)['duration'], 45, delta=.1)
            with wave.open(str(library.resolve(key)), 'rb') as audio:
                self.assertAlmostEqual(audio.getnframes()/audio.getframerate(), 45, delta=.1)
            cue = SoundCue(key, 0, duration=40)
            validate_cues((cue,), (), 45)
            self.assertAlmostEqual(cue.length(), 40)
            self.assertAlmostEqual(SoundCue(key, 0).length(), 45, delta=.1)
            for invalid in (float('nan'), float('inf'), 0, -1, True):
                with self.assertRaises(ValueError): SoundCue(key, 0, duration=invalid).validate()
            # The old twenty-second cutoff must not silence the back half.
            inputs, graph = [], []
            label = add_sounds(inputs, graph, None, (cue,), 5, offset=30)
            pcm = self.run_ff(*inputs, '-filter_complex', ';'.join(graph), '-map', f'[{label}]',
                              '-ac', '1', '-f', 's16le', '-')
            samples = array('h', pcm)
            self.assertGreater(max(abs(v) for v in samples[48000:96000]), 100)
            inputs, graph = [], []
            label = add_sounds(inputs, graph, None, (cue,), 45)
            pcm = self.run_ff(*inputs, '-filter_complex', ';'.join(graph), '-map', f'[{label}]',
                              '-ac', '1', '-f', 's16le', '-')
            samples = array('h', pcm)
            self.assertGreater(max(abs(v) for v in samples[30*48000:31*48000]), 100)
            self.assertLess(max(abs(v) for v in samples[41*48000:42*48000]), 100)
            self.assertEqual(library.import_file(source, 'sfx', shutil.which('ffmpeg'), shutil.which('ffprobe')), key)

    def test_audio_larger_than_old_twenty_megabyte_limit(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            source = folder/'long.wav'
            self.run_ff('-f', 'lavfi', '-i', 'sine=frequency=440:duration=115:r=48000',
                        '-ac', '2', '-c:a', 'pcm_s16le', str(source))
            self.assertGreater(source.stat().st_size, 20*1024*1024)
            library = ReactionLibrary(folder/'library')
            key = library.import_file(source, 'sfx', shutil.which('ffmpeg'), shutil.which('ffprobe'))
            self.assertAlmostEqual(library.metadata(key)['duration'], 115, delta=.1)
            self.assertGreater(library.resolve(key).stat().st_size, 20*1024*1024)
            with wave.open(str(library.resolve(key)), 'rb') as audio:
                self.assertAlmostEqual(audio.getnframes()/audio.getframerate(), 115, delta=.1)
                audio.setpos(110*48000)
                self.assertGreater(max(abs(v) for v in array('h', audio.readframes(48000))), 100)


if __name__ == '__main__':
    unittest.main()
