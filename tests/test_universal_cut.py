"""A timeline cut preserves the chosen audio source and other tracks."""
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
import os
import shutil
import subprocess
import unittest
from array import array
from unittest.mock import patch
from types import SimpleNamespace

from editor.audio_preview import audio_preview_command
from editor.cuts import CutPlan, CutRange
from editor.edit_history import EditSnapshot, EditHistory
from editor.ffmpeg_export import build_export_command
from editor.imported_media import MediaClip
from editor.media import probe_media
from editor.models import MediaInfo, TrimRange
from editor.music import Music, IMPORT_LABEL
from editor.narration import Narration
from editor.commentary import CommentaryClip
from editor.reactions import SoundCue, VisualCue
from editor.text_overlay import Caption, TextOverlay
from editor.timeline_edits import blocks, split_timed_block, remove_blocks, change_timing
from editor.transforms import EditOptions
from editor.project_file import save_project, load_project


class UniversalCutTests(unittest.TestCase):
    def test_media_caption_and_silence_only_cut_selected_track(self):
        with TemporaryDirectory() as folder:
            source=Path(folder)/'video.mp4';source.write_bytes(b'fixture')
            media=MediaInfo(source,10,640,360,30,False)
            video=MediaClip(str(source),'video',1,5,source_in=2,source_duration=10)
            edits=EditOptions(media_clips=(video,),text=TextOverlay(captions=(Caption(0,6,'Hello'),)),
                              sounds=(SoundCue('silence.pause',2,duration=2),))
            state=EditSnapshot(TrimRange(0,10),CutPlan(),edits)
            after,key=split_timed_block(state,('media',0),3,media)
            self.assertEqual(key,('media',1))
            self.assertEqual(after.edits.media_clips[1].source_in,4)
            self.assertEqual(after.edits.text,state.edits.text)
            after,key=split_timed_block(after,('caption',0),2.5,media)
            self.assertEqual(after.edits.text.captions[1].start,2.5)
            after,key=split_timed_block(after,('sound',0),3,media)
            self.assertEqual(key,('sound',1))
            self.assertEqual([c.duration for c in after.edits.sounds],[1,1])
            deleted=remove_blocks(after,[key],media)
            self.assertEqual(len(deleted.edits.sounds),1)
            history=EditHistory(after);history.record(deleted)
            self.assertEqual(history.undo(),after)
            self.assertEqual(state.edits.sounds[0].duration,2)

    def test_music_cut_then_delete_middle_preserves_track_settings(self):
        media=MediaInfo(Path('original.mp4'),10,160,90,30,False)
        music=Music(enabled=True,music_volume=.3,loop=True)
        state=EditSnapshot(TrimRange(0,10),CutPlan(),EditOptions(music=music))
        after,key=split_timed_block(state,('music',0),2,media)
        after,key=split_timed_block(after,key,5,media)
        self.assertEqual(after.edits.music.segments,((0,2),(2,5),(5,10)))
        deleted=remove_blocks(after,[('music',1)],media)
        self.assertEqual(deleted.edits.music.segments,((0,2),(5,10)))
        self.assertEqual(deleted.edits.music.music_volume,.3)
        self.assertEqual([(b.start,b.end) for b in blocks(deleted) if b.kind=='music'],[(0,2),(5,10)])
        disabled=remove_blocks(deleted,[('music',0),('music',1)],media)
        self.assertFalse(disabled.edits.music.enabled)

    def test_cut_here_routes_music_selection_instead_of_video(self):
        from editor.sequence_ui import SequenceControls
        from unittest.mock import Mock
        media=MediaInfo(Path('original.mp4'),10,160,90,30,False)
        edits=EditOptions(music=Music(enabled=True))
        state=EditSnapshot(TrimRange(0,10),CutPlan(),edits)
        timeline=SimpleNamespace(selected_key=('music',0),clip_blocks=blocks(state))
        w=SimpleNamespace(media=media,trim=state.trim,cuts=state.cuts,edits=edits,position=3.,
            timeline=timeline,stop_play=Mock(),update_timeline=Mock(),overlay_tools=Mock(),
            music_tools=Mock(),media_dialog=None,request_frame=Mock(),note=Mock())
        controls=object.__new__(SequenceControls);controls.w=w
        controls.ready=Mock(return_value=True);controls.record=Mock()
        controls.split()
        self.assertEqual(w.edits.music.segments,((0.,3.),(3.,10.)))
        self.assertEqual(w.timeline.selected_key,('music',1))
        self.assertEqual(w.edits.sequence,())
        self.assertEqual(controls.record.call_count,1)

    def test_drag_cut_music_piece_preserves_source_offset_and_other_pieces(self):
        media=MediaInfo(Path('original.mp4'),10,160,90,30,False)
        state=EditSnapshot(TrimRange(0,10),CutPlan(),EditOptions(music=Music(enabled=True)))
        cut,key=split_timed_block(state,('music',0),3,media)
        cut,key=split_timed_block(cut,key,6,media)
        cut=remove_blocks(cut,[('music',1)],media)
        moved=change_timing(cut,('music',1),3,7,media,mode='move')
        self.assertEqual(moved.edits.music.segments,((0,3),(3,7,6)))
        trimmed=change_timing(moved,('music',1),4,7,media,mode='left')
        self.assertEqual(trimmed.edits.music.segments,((0,3),(4,7,7)))
        split,key=split_timed_block(trimmed,('music',1),5,media)
        self.assertEqual(split.edits.music.segments,((0,3),(4,5,7),(5,7,8)))
        history=EditHistory(cut);history.record(moved)
        self.assertEqual(history.undo(),cut)

    def test_editor_drag_uses_original_audio_offset_on_each_mouse_event(self):
        from editor.editor_window import EditorWindow
        from tests.test_timeline_drag import DummyTimeline
        from unittest.mock import Mock
        media=MediaInfo(Path('original.mp4'),30,160,90,30,False)
        state=EditSnapshot(TrimRange(0,30),CutPlan(),
                           EditOptions(music=Music(enabled=True,segments=((0,5),(10,15)))))
        timeline=DummyTimeline()
        w=SimpleNamespace(media=media,trim=state.trim,cuts=state.cuts,edits=state.edits,
            timeline=timeline,exporter=SimpleNamespace(busy=False),closing=False,
            timeline_history=None,stop_play=Mock(),music_tools=Mock(),overlay_tools=Mock(),
            sequence_ui=SimpleNamespace(drag=None),media_dialog=None,request_frame=Mock(),note=Mock())
        def refresh():
            timeline.clip_blocks=blocks(w)
        w.update_timeline=refresh
        refresh()
        timeline.on_clip_begin=lambda key:EditorWindow.begin_clip_drag(w,key)
        timeline.on_clip_change=lambda *args:EditorWindow.change_clip_drag(w,*args)
        timeline.on_clip_end=lambda:EditorWindow.end_clip_drag(w)
        y=timeline.TRACK_TOP+6*timeline.TRACK_HEIGHT+12
        timeline.begin(SimpleNamespace(x=timeline.block_x(12),y=y))
        timeline.move(SimpleNamespace(x=timeline.block_x(8),y=y,state=1))
        timeline.move(SimpleNamespace(x=timeline.block_x(9),y=y,state=1))
        timeline.release(None)
        self.assertEqual(w.edits.music.segments,((0,5),(7,12,10)))
        self.assertEqual(w.timeline_history.undo(),state)

    def test_click_on_audio_and_music_places_the_playhead(self):
        from tests.test_timeline_drag import DummyTimeline
        w=DummyTimeline()
        w.clip_blocks=(SimpleNamespace(kind='sound',key=('sound',0),track=4,start=2,end=5,label='audio'),
                       SimpleNamespace(kind='music',key=('music',0),track=6,start=0,end=10,label='music'))
        calls=[];w.on_output_seek=calls.append
        for track,at in ((4,3.5),(6,7)):
            event=SimpleNamespace(x=w.block_x(at),y=w.TRACK_TOP+track*w.TRACK_HEIGHT+12)
            w.begin(event);w.release(event)
        self.assertEqual(calls,[3.5,7])

@unittest.skipUnless(os.environ.get('PULSE_RUN_FFMPEG_TESTS')=='1','Opt-in FFmpeg')
class UniversalCutRenderTests(unittest.TestCase):
    def test_music_and_narration_middle_cut_preview_and_export(self):
        ff,fp=shutil.which('ffmpeg'),shutil.which('ffprobe')
        def run(*args):
            p=subprocess.run(args,capture_output=True,timeout=60)
            self.assertEqual(p.returncode,0,p.stderr.decode(errors='replace')[-3000:])
            return p.stdout
        with TemporaryDirectory() as folder, patch.dict(os.environ,{'LOCALAPPDATA':folder}):
            root=Path(folder);source=root/'silent.mp4'
            run(ff,'-v','error','-f','lavfi','-i','color=black:s=160x90:r=30:d=3',
                '-c:v','libx264','-threads','1',str(source))
            voice_dir=root/'Pulse Capture'/'voiceovers';voice_dir.mkdir(parents=True)
            tone=voice_dir/'tones.wav'
            run(ff,'-v','error','-f','lavfi','-i','sine=frequency=440:sample_rate=48000:duration=1',
                '-f','lavfi','-i','sine=frequency=660:sample_rate=48000:duration=1',
                '-f','lavfi','-i','sine=frequency=880:sample_rate=48000:duration=1',
                '-filter_complex','[0:a][1:a][2:a]concat=n=3:v=0:a=1[a]','-map','[a]',str(tone))
            media=probe_media(fp,source)
            from editor.reaction_library import ReactionLibrary
            library_path=root/'reactions'
            with patch.dict(os.environ,{'PULSE_REACTION_LIBRARY':str(library_path)}):
                key=ReactionLibrary().import_file(tone,'sfx',ff,fp)
                self._check_rendered_cuts(run,ff,fp,media,root,tone,key)

    def _check_rendered_cuts(self,run,ff,fp,media,root,tone,key):
        for kind,edits in (
           ('music',EditOptions(music=Music(enabled=True,track=IMPORT_LABEL,imported=tone,music_volume=1,
                                            loop=False,fade_in=False,fade_out=False,trim_end=3))),
           ('narration',EditOptions(narration=Narration(str(tone)))),
           ('sound',EditOptions(sounds=(SoundCue(key,0,volume=1,fade_in=0,fade_out=0),))),
           ('commentary',EditOptions(commentary_clips=(CommentaryClip(str(tone),0,3,fade_in=0,fade_out=0),)))):
            with self.subTest(kind=kind):
                state=EditSnapshot(TrimRange(0,3),CutPlan(),edits)
                cut,key=split_timed_block(state,(kind,0),1,media)
                cut,key=split_timed_block(cut,key,2,media)
                hole=remove_blocks(cut,[(kind,1)],media)
                project=root/(kind+'.json');save_project(project,media,hole)
                self.assertEqual(load_project(project),(media,hole))
                result=root/(kind+'.mp4')
                run(*build_export_command(ff,media,hole.trim,result,hole.edits))
                export=run(ff,'-v','error','-i',str(result),'-vn','-ac','2','-ar','48000','-f','s16le','-')
                preview=run(*audio_preview_command(ff,media,0,hole.trim,edits=hole.edits))
                for raw in (export,preview):
                    samples=array('h',raw)[::2]
                    for a,b,pitch in ((.25,.75,440),(1.25,1.75,0),(2.25,2.75,880)):
                        chunk=samples[round(a*48000):round(b*48000)]
                        if not pitch:self.assertLess(max(map(abs,chunk)),50)
                        else:
                            crossings=sum(a<0<=b for a,b in zip(chunk,chunk[1:]))
                            self.assertAlmostEqual(crossings/(b-a),pitch,delta=8)
                sought=run(*audio_preview_command(ff,media,2.1,hole.trim,edits=hole.edits))
                samples=array('h',sought)[::2][4800:28800]
                self.assertAlmostEqual(sum(a<0<=b for a,b in zip(samples,samples[1:]))/.5,880,delta=8)

                if kind in ('music','narration'):
                    # Cut-aware dragging: move the third-second tone into
                    # the deleted middle second, keeping its original offset.
                    moved=change_timing(hole,(kind,1),1,2,media,mode='move')
                    project=root/(kind+'-moved.json');save_project(project,media,moved)
                    self.assertEqual(load_project(project),(media,moved))
                    out=root/(kind+'-moved.mp4')
                    run(*build_export_command(ff,media,moved.trim,out,moved.edits))
                    export=run(ff,'-v','error','-i',str(out),'-vn','-ac','2','-ar','48000','-f','s16le','-')
                    preview=run(*audio_preview_command(ff,media,0,moved.trim,edits=moved.edits))
                    for raw in (export,preview):
                        samples=array('h',raw)[::2]
                        for a,b,pitch in ((.25,.75,440),(1.25,1.75,880),(2.25,2.75,0)):
                            chunk=samples[round(a*48000):round(b*48000)]
                            self.assertGreater(len(chunk),0)
                            if not pitch:self.assertLess(max(map(abs,chunk)),50)
                            else:self.assertAlmostEqual(sum(a<0<=b for a,b in zip(chunk,chunk[1:]))/(b-a),pitch,delta=8)
                    sought=run(*audio_preview_command(ff,media,1.1,moved.trim,edits=moved.edits))
                    samples=array('h',sought)[::2][4800:28800]
                    self.assertAlmostEqual(sum(a<0<=b for a,b in zip(samples,samples[1:]))/.5,880,delta=8)
                    # An uncut full-length bed can be shifted and clipped at
                    # project end instead of being immovable.
                    shifted=change_timing(state,(kind,0),1,3,media,mode='move')
                    self.assertEqual([(b.start,b.end) for b in blocks(shifted) if b.kind==kind],[(1,3)])
                    pcm=run(*audio_preview_command(ff,media,0,shifted.trim,edits=shifted.edits))
                    samples=array('h',pcm)[::2]
                    self.assertLess(max(map(abs,samples[12000:36000])),50)
                    self.assertAlmostEqual(sum(a<0<=b for a,b in zip(samples[60000:84000],samples[60001:84001]))/.5,440,delta=8)

    def test_gif_right_piece_keeps_original_frame_phase(self):
        from editor.reaction_library import ReactionLibrary
        from editor.preview import preview_command
        ff,fp=shutil.which('ffmpeg'),shutil.which('ffprobe')
        def run(*args):
            p=subprocess.run(args,capture_output=True,timeout=60)
            self.assertEqual(p.returncode,0,p.stderr.decode(errors='replace')[-2000:])
            return p.stdout
        with TemporaryDirectory() as folder, patch.dict(os.environ,{'PULSE_REACTION_LIBRARY':folder}):
            root=Path(folder);source=root/'base.mp4';gif=root/'colour.gif'
            run(ff,'-v','error','-f','lavfi','-i','color=black:s=160x90:r=30:d=3',
                '-c:v','libx264','-threads','1',str(source))
            run(ff,'-v','error','-f','lavfi','-i','color=red:s=48x48:r=10:d=1',
                '-f','lavfi','-i','color=blue:s=48x48:r=10:d=1',
                '-filter_complex','[0:v][1:v]concat=n=2:v=1:a=0[v]','-map','[v]',str(gif))
            library=ReactionLibrary()
            key=library.import_file(gif,'gif',ff,fp)
            media=probe_media(fp,source)
            cue=VisualCue('gif',key,0,2,position='centre',scale=.6,loop=False)
            state=EditSnapshot(TrimRange(0,3),CutPlan(),EditOptions(overlays=(cue,)))
            cut,right=split_timed_block(state,('overlay',0),1,media)
            self.assertEqual(cut.edits.overlays[1].source_in,1)
            hole=remove_blocks(cut,[('overlay',0)],media)
            output=root/'gif-cut.mp4'
            run(*build_export_command(ff,media,hole.trim,output,hole.edits))
            for at,wanted in ((.5,None),(1.4,2)):
                ppm=run(*preview_command(ff,media,at,32,18,hole.edits,False,trim=hole.trim,cuts=hole.cuts))
                rgb=run(ff,'-v','error','-ss',str(at),'-i',str(output),'-frames:v','1',
                        '-vf','scale=32:18','-pix_fmt','rgb24','-f','rawvideo','pipe:1')
                for frame in (ppm[-32*18*3:],rgb):
                    i=(9*32+16)*3;pixel=frame[i:i+3]
                    if wanted is None:self.assertLess(max(pixel),20)
                    else:self.assertGreater(pixel[wanted],150,(at,pixel))
