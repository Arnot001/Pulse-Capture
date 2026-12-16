"""Direct Quick Edit actions and real native cutout handoff regressions."""
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import Mock, patch
import os
import shutil
import subprocess
import time
import unittest

from capture.ffmpeg_backend import Backend
from editor.background_remover_ui import cutout_edits, current_target, replace_source_cutout, BackgroundRemoverDialog
from editor.cuts import CutPlan, CutRange
from editor.editor_window import EditorWindow
from editor.imported_media import create_clip
from editor.media import probe_media
from editor.sequence import SourceClip, project_media
from editor.models import MediaInfo, TrimRange
from editor.music import Music
from editor.text_overlay import TextOverlay, Caption
from editor.text_style_dialog import TextStyleDialog
from editor.timeline_alignment import Edge, align_interval, trim_edges, music_end
from editor.timeline_edits import TimelineBlock
from editor.transforms import EditOptions
from tools.meme_studio import removal


class DirectActionTests(unittest.TestCase):
    def test_remover_launch_loads_current_playhead_clip_not_file_picker(self):
        a=MediaInfo(Path('first.mp4'),5,160,90,30,False)
        b=MediaInfo(Path('second.mp4'),4,160,90,30,False)
        clips=(SourceClip.from_media(a),SourceClip('second',b,1,4))
        w=SimpleNamespace(timeline=SimpleNamespace(selected_key=None),
            video=SimpleNamespace(selected_media_index=None),position=6,
            edits=EditOptions(sequence=clips),sequence_ui=SimpleNamespace(clips=lambda:clips))
        path,original,source,at=current_target(w)
        self.assertEqual((path,original,source,at),(b.path,None,(1,clips[1]),2))
        dialog=SimpleNamespace(window=w,load=Mock(),choose=Mock())
        BackgroundRemoverDialog.load_current(dialog)
        dialog.load.assert_called_once_with(b.path,None,(1,clips[1]),2)
        dialog.choose.assert_not_called()
        w.timeline.selected_key=('source',0)
        self.assertEqual(current_target(w),(a.path,None,(0,clips[0]),5))

    def test_text_button_opens_style_directly_and_caption_selection_opens_timed(self):
        w=SimpleNamespace(media=True,exporter=SimpleNamespace(busy=False),closing=False,
            timeline=SimpleNamespace(selected_key=None),overlay_tools=Mock(),hide_inspector=Mock())
        EditorWindow.select_tool(w,'TEXT')
        w.overlay_tools.edit_style.assert_called_once_with()
        w.timeline.selected_key=('caption',2)
        EditorWindow.select_tool(w,'TEXT')
        w.overlay_tools.edit_captions.assert_called_once_with(2)

    def test_apply_enables_whole_clip_text_preserves_timed_caption_and_undo(self):
        caption=Caption(.5,2,'Keep timing')
        media=MediaInfo(Path('source.mp4'),5,640,360,30,False)
        old=TextOverlay(captions=(caption,))
        w=SimpleNamespace(media=media,trim=TrimRange(0,5),cuts=CutPlan(),
            edits=EditOptions(text=old),timeline_history=None,overlay_tools=Mock(),
            closing=False,exporter=SimpleNamespace(busy=False),stop_play=Mock(),
            update_timeline=Mock(),request_frame=Mock(),note=Mock())
        dialog=SimpleNamespace(window=w,note=Mock(),draft_text=lambda:replace(old,text='Hello'))
        dialog.commit=lambda text:TextStyleDialog.commit(dialog,text)
        self.assertTrue(TextStyleDialog.apply(dialog))
        self.assertTrue(w.edits.text.enabled)
        self.assertEqual(w.edits.text.text,'Hello')
        self.assertEqual(w.edits.text.captions,(caption,))
        w.overlay_tools.sync_text.assert_called_once_with()
        self.assertEqual(w.timeline_history.undo().edits.text,old)

    def test_blank_text_does_not_enable_layer(self):
        media=MediaInfo(Path('source.mp4'),5,640,360,30,False)
        w=SimpleNamespace(media=media,trim=TrimRange(0,5),cuts=CutPlan(),
            edits=EditOptions(),closing=False,exporter=SimpleNamespace(busy=False))
        dialog=SimpleNamespace(window=w,note=Mock(),draft_text=lambda:TextOverlay(text='  '))
        dialog.commit=lambda text:TextStyleDialog.commit(dialog,text)
        self.assertFalse(TextStyleDialog.apply(dialog))
        self.assertFalse(w.edits.text.enabled)

    def test_moved_clip_retains_length_and_snaps_right_edge(self):
        edge=Edge(5,('caption',0),'caption','end')
        left,right,match=align_interval(2.1,5.1,'move',(edge,),.2,10,.03)
        self.assertAlmostEqual(left,2);self.assertEqual(right,5);self.assertEqual(match,edge)

    def test_trim_alignment_converts_output_clock_through_cut_speed(self):
        media=MediaInfo(Path('source.mp4'),10,640,360,30,False)
        edits=EditOptions(speed=2,text=TextOverlay(captions=(Caption(6,7,'caption'),)),
                          music=Music(True,loop=False,trim_start=1,trim_end=3))
        state=SimpleNamespace(media=media,trim=TrimRange(1,8),cuts=CutPlan((CutRange(3,4),)),edits=edits)
        blocks=(TimelineBlock('media',0,1,.5,2,'overlay'),TimelineBlock('music',0,6,0,2,'music'))
        edges=trim_edges(state,'end',blocks)
        for key in (('media',0),('music',0)):
            edge=next(e for e in edges if e.key==key and e.side=='end')
            self.assertEqual((edge.time,edge.output),(6,2))
        self.assertEqual(next(e.time for e in edges if e.key==('caption',0) and e.side=='end'),7)
        left=trim_edges(state,'start',blocks)
        self.assertEqual(next(e.time for e in left if e.key==('music',0)),4)
        state.edits=replace(edits,music=replace(edits.music,loop=True))
        self.assertIsNone(music_end(state))
        self.assertFalse(any(e.key==('music',0) for e in trim_edges(state,'end',blocks)))


@unittest.skipUnless(os.environ.get('PULSE_RUN_FFMPEG_TESTS')=='1','Opt-in FFmpeg')
class NativeCutoutTests(unittest.TestCase):
    def setUp(self):
        temp=TemporaryDirectory();self.addCleanup(temp.cleanup)
        self.root=Path(temp.name);self.library=self.root/'library'
        self.source=self.root/'green.mp4';self.ff=shutil.which('ffmpeg');self.fp=shutil.which('ffprobe')
        self.assertTrue(self.ff and self.fp)
        self.backend=Backend(self.ff,self.fp,False)
        self.enterContext(patch.object(removal,'backend',return_value=self.backend))
        self.run_ff(self.ff,'-v','error','-f','lavfi','-i','color=lime:s=160x90:r=24:d=2',
                    '-f','lavfi','-i','sine=f=880:d=2','-vf','drawbox=x=40:y=10:w=80:h=70:color=red:t=fill',
                    '-c:v','libx264','-c:a','aac',str(self.source))
        self.base=self.root/'background.mp4'
        self.run_ff(self.ff,'-v','error','-f','lavfi','-i','color=blue:s=160x90:r=30:d=4',
                    '-c:v','libx264',str(self.base))
        self.media=probe_media(self.fp,self.base)
        self.window=SimpleNamespace(media=self.media,trim=TrimRange(0,4),cuts=CutPlan(),
                                    edits=EditOptions(),backend=self.backend)

    def run_ff(self,*args):
        p=subprocess.run(args,capture_output=True,timeout=35)
        self.assertEqual(p.returncode,0,p.stderr.decode(errors='replace'))
        return p.stdout

    def cutout(self,source,ext):
        before=source.read_bytes()
        job=removal.Job()
        job.start(source,dict(mode='colour',format=ext,colour='#00ff00',tolerance=18,
                              softness=12,spill=50,regions=[]),destination=self.library)
        deadline=time.monotonic()+25
        while job.info['state']=='running' and time.monotonic()<deadline:time.sleep(.02)
        if job.info['state']=='running':job.cancel()
        self.assertEqual(job.info['state'],'done',job.info)
        path=self.library/job.info['name']
        self.assertEqual(source.read_bytes(),before)
        self.assertTrue(path.is_file())
        return path

    def test_direct_insert_replacement_alpha_audio_and_video_export(self):
        from editor.ffmpeg_export import build_export_command
        from editor.audio_preview import audio_preview_command
        path=self.cutout(self.source,'webm')
        edits,index=cutout_edits(self.window,path,1)
        clip=edits.media_clips[index]
        self.assertTrue(clip.has_audio);self.assertTrue(clip.audio_enabled)
        self.assertEqual(clip.layout,'Picture in picture')
        self.assertAlmostEqual(clip.end,3,delta=.05)
        original=replace(create_clip(self.fp,self.source,.5,4,'Picture in picture'),
                         end=1.5,source_in=.25,x=.2,y=.8,scale=.6,audio_volume=.5)
        self.window.edits=EditOptions(media_clips=(original,))
        edits,index=cutout_edits(self.window,path,0,(0,original))
        self.assertEqual(index,0)
        self.assertEqual(edits.media_clips[0],replace(original,path=str(path.resolve()),
                         source_duration=probe_media(self.fp,path).duration))
        self.assertTrue(len(self.run_ff(*audio_preview_command(self.ff,self.media,0,self.window.trim,edits=edits)))>1000)
        alpha=self.run_ff(*removal.inputs(path),'-i',str(path),'-frames:v','1','-vf','alphaextract',
                           '-pix_fmt','gray','-f','rawvideo','pipe:1')
        self.assertLess(alpha[0],10);self.assertGreater(alpha[45*160+80],245)
        final=self.root/'final.mp4'
        self.run_ff(*build_export_command(self.ff,self.media,self.window.trim,final,edits))
        self.assertTrue(probe_media(self.fp,final).has_audio)
        with self.assertRaisesRegex(ValueError,'changed'):
            cutout_edits(self.window,path,0,(0,replace(original,x=.7)))

    def test_current_video_replacement_keeps_edits_and_removes_green_in_real_render(self):
        from editor.preview import preview_command
        from editor.playback_preview import playback_command
        from editor.ffmpeg_export import build_export_command
        from editor.audio_preview import audio_preview_command
        for ext in ('webm','mov'):
            media=probe_media(self.fp,self.source)
            original=SourceClip('original',media,0,media.duration)
            clip=replace(create_clip(self.fp,self.base,0,media.duration,'Picture in picture'),end=.4)
            edits=EditOptions(media_clips=(clip,))
            trim=TrimRange(.25,1.75)
            cuts=CutPlan((CutRange(.65,.80),))
            w=SimpleNamespace(media=media,trim=trim,cuts=cuts,position=.5,edits=edits,
                backend=self.backend,sequence_ui=SimpleNamespace(clips=lambda:(original,)),
                timeline=SimpleNamespace(selected_key=None),video=SimpleNamespace(selected_media_index=None))
            path,other,target,at=current_target(w)
            self.assertEqual((path,other,target,at),(media.path,None,(0,original),.5))
            cutout=self.cutout(path,ext)
            updated,index=replace_source_cutout(w,cutout,target)
            result_media=project_media(updated.sequence,media)
            self.assertEqual(index,0)
            self.assertEqual(updated.media_clips,edits.media_clips)
            self.assertEqual(replace(updated,sequence=()),edits)
            self.assertEqual(result_media.duration,media.duration)
            self.assertEqual(result_media.fps,media.fps)
            self.assertTrue(updated.sequence[0].cutout)
            self.assertEqual(updated.sequence[0].media.path,cutout)
            alpha=self.run_ff(*removal.inputs(cutout),'-i',str(cutout),'-frames:v','1','-vf','alphaextract',
                               '-pix_fmt','gray','-f','rawvideo','pipe:1')
            self.assertLess(alpha[0],10)
            self.assertGreater(alpha[45*160+80],245)
            # Main preview/export is opaque black behind the real alpha, never
            # the original green pixels and never a duplicate source overlay.
            def pixels(data):
                bg=data[:3];fg=data[(45*160+80)*3:(45*160+80)*3+3]
                self.assertLess(max(bg),30,(ext,bg))
                self.assertGreater(fg[0],180,(ext,fg))
                self.assertLess(fg[1],70,(ext,fg))
            frame=self.run_ff(*preview_command(self.ff,result_media,1.1,160,90,updated,False,trim=trim,cuts=cuts))
            pixels(frame.split(b'\n',3)[3])
            # Stream playback uses the same alpha flattening.
            data=self.run_ff(*playback_command(self.ff,result_media,1.0,1.4,trim,cuts,updated,160,90,None))
            pixels(data)
            raw=self.run_ff(*audio_preview_command(self.ff,result_media,trim.start,trim,cuts,updated))
            self.assertGreater(max(raw),0)
            out=self.root/f'current-{ext}.mp4'
            self.run_ff(*build_export_command(self.ff,result_media,trim,out,updated,cuts=cuts))
            self.assertTrue(probe_media(self.fp,out).has_audio)
            pixels(self.run_ff(self.ff,'-v','error','-ss','0.8','-i',str(out),'-frames:v','1',
                               '-pix_fmt','rgb24','-f','rawvideo','pipe:1'))
            # Saved project can restore the cutout and retain original trim.
            from editor.project_file import save_project,load_project
            from editor.edit_history import EditSnapshot
            project=self.root/f'{ext}.pulse.json'
            save_project(project,result_media,EditSnapshot(trim,cuts,updated))
            self.assertEqual(load_project(project),(result_media,EditSnapshot(trim,cuts,updated)))

    def test_selected_source_replacement_in_multiclip_project(self):
        from editor.ffmpeg_export import build_export_command
        first=SourceClip('first',self.media,0,1)
        second=SourceClip.from_media(probe_media(self.fp,self.source))
        seq=(first,second)
        canvas=project_media(seq,self.media)
        w=SimpleNamespace(media=canvas,trim=TrimRange(0,canvas.duration),cuts=CutPlan(),position=0,
            edits=EditOptions(sequence=seq),backend=self.backend,sequence_ui=SimpleNamespace(clips=lambda:seq),
            timeline=SimpleNamespace(selected_key=('source',1)),video=SimpleNamespace(selected_media_index=None))
        source,other,target,at=current_target(w)
        self.assertEqual((source,other,target,at),(self.source,None,(1,second),0))
        updated,index=replace_source_cutout(w,self.cutout(source,'webm'),target)
        self.assertEqual(index,1)
        self.assertEqual(updated.sequence[0],first)
        self.assertEqual(updated.sequence[1].duration,second.duration)
        out=self.root/'multi.mp4'
        self.run_ff(*build_export_command(self.ff,project_media(updated.sequence,self.media),w.trim,out,updated))
        def corner(at):
            return self.run_ff(self.ff,'-v','error','-ss',str(at),'-i',str(out),'-frames:v','1',
                               '-pix_fmt','rgb24','-f','rawvideo','pipe:1')[:3]
        self.assertGreater(corner(.5)[2],200)
        self.assertLess(max(corner(1.5)),30)

    def test_direct_photo_cutout_inserts_without_audio(self):
        photo=self.root/'photo.png'
        self.run_ff(self.ff,'-v','error','-i',str(self.source),'-frames:v','1',str(photo))
        result=self.cutout(photo,'png')
        edits,index=cutout_edits(self.window,result,1)
        clip=edits.media_clips[index]
        self.assertEqual(clip.kind,'photo');self.assertFalse(clip.has_audio)
        self.assertEqual(clip.end,4)
        alpha=self.run_ff(self.ff,'-v','error','-i',str(result),'-frames:v','1','-vf','alphaextract',
                           '-pix_fmt','gray','-f','rawvideo','pipe:1')
        self.assertLess(alpha[0],10);self.assertGreater(alpha[45*160+80],245)


if __name__=='__main__':
    unittest.main()
