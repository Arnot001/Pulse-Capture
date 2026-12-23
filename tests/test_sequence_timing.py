"""Direct cuts, ripple edge trimming and picture/video reorder."""
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import Mock
import os
import shutil
import subprocess
import unittest

from capture.ffmpeg_backend import Backend
from editor.cuts import CutPlan, CutRange
from editor.edit_history import EditHistory, EditSnapshot
from editor.ffmpeg_export import build_export_command
from editor.media import probe_media
from editor.models import MediaInfo, TrimRange, format_time, parse_time, trim_from_entries
from editor.preview import preview_command
from editor.project_file import load_project, save_project
from editor.sequence import SourceClip, positions, project_media, remap_state, split_clip
from editor.sequence_import import import_sequence_clips
from editor.sequence_timing import insertion_index, moved_clip, output_bounds, trimmed_clip
from editor.sequence_ui import SequenceControls
from editor.text_overlay import Caption, TextOverlay
from editor.transforms import EditOptions

def example():
    image=SourceClip('image',MediaInfo(Path('picture.mp4'),5,160,90,30,False),0,5,still=True)
    video=SourceClip('video',MediaInfo(Path('video.mp4'),2,160,90,30,True),0,2)
    long=SourceClip('long',MediaInfo(Path('long.mp4'),8,160,90,30,False),0,8)
    return image,video,long


class TimelineTimingTests(unittest.TestCase):
    def test_repeated_image_cuts_after_play_dont_create_phantom_cut(self):
        seq=tuple(SourceClip(str(i),MediaInfo(Path(f'{i}.mp4'),5,160,90,30,False),
                             0,d,still=True) for i,d in enumerate((5.85,5.07,23.4152)))
        media=project_media(seq)
        # The previous Play/entry code round-tripped 34.3352 through 34.335.
        rounded=TrimRange(0,parse_time(format_time(media.duration)))
        state=EditSnapshot(rounded,CutPlan(),EditOptions(sequence=seq))
        self.assertLess(rounded.end,media.duration)
        for point in (9.971,6.37,10.36,2.129,20.007,29.982):
            old=state.edits.sequence
            i=next(i for i,(_,a,b) in enumerate(positions(old)) if a<point<b)
            new,origins=split_clip(old,i,point)
            state=remap_state(state,old,new,origins)
            media=project_media(new)
            state.cuts.validate_selection(media,state.trim)
            self.assertEqual(state.cuts.ranges,())
            self.assertAlmostEqual(media.duration,34.3352)
            self.assertEqual(trim_from_entries(state.trim,format_time(state.trim.start),
                                               format_time(state.trim.end),media),state.trim)
        # Real trims must survive the unchanged display and still be honored.
        current=TrimRange(.123456,30.234567)
        self.assertEqual(trim_from_entries(current,format_time(current.start),
                                           format_time(current.end),media),current)
        self.assertEqual(trim_from_entries(current,'1.0','30.0',media),TrimRange(1,30))

    def test_long_clip_moves_using_original_pointer_centres(self):
        seq=example()
        bounds=output_bounds(seq,CutPlan(),TrimRange(0,15),1)
        # Drag to the centre of the short video instead of comparing against
        # a shortened timeline from which the moving image was removed.
        self.assertEqual(moved_clip(seq,0,insertion_index(bounds,0,6.5)),(seq[1],seq[0],seq[2]))
        self.assertEqual(moved_clip(seq,2,insertion_index(bounds,2,1)),(seq[2],seq[0],seq[1]))
        self.assertEqual(moved_clip(seq,0,insertion_index(bounds,0,14)),(seq[1],seq[2],seq[0]))

    def test_still_trim_stretch_both_edges_and_existing_cut(self):
        seq=example()
        trim=TrimRange(0,15)
        cut=CutPlan((CutRange(1,2),))
        # Inward pointer at kept 2.5 seconds crosses the removed section.
        result=trimmed_clip(seq,0,'right',2.5,cut,trim,1)
        self.assertAlmostEqual(result[0].end,3.5)
        self.assertEqual(result[1:],seq[1:])
        stretched=trimmed_clip(seq,0,'right',8,CutPlan(),trim,1)
        self.assertEqual(stretched[0].duration,8)
        prepended=trimmed_clip(seq,0,'left',-2,CutPlan(),trim,1)
        self.assertEqual(prepended[0].duration,7)
        self.assertEqual(prepended[0].start,-2)
        # Real video cannot be stretched by accidentally dragging beyond EOF.
        bounded=trimmed_clip(seq,1,'right',10,CutPlan(),trim,1)
        self.assertEqual(bounded[1],seq[1])

    def test_old_generated_image_is_recognized_without_changing_old_saved_data(self):
        info=MediaInfo(Path('Image Project Sources/image-1234/photo.mp4'),5,160,90,30,False)
        clip=SourceClip.from_media(info)
        self.assertTrue(clip.is_still)
        self.assertFalse(SourceClip.from_media(replace(info,path=Path('real.mp4'))).is_still)
        self.assertFalse(SourceClip.from_media(info,still=False).is_still)
        replace(clip,end=10).validate()

    def test_cut_without_preselected_clip_and_select_right_piece(self):
        controls=object.__new__(SequenceControls)
        seq=example()
        controls.w=SimpleNamespace(position=2.25,note=Mock())
        controls.ready=Mock(return_value=True)
        controls.clips=Mock(return_value=seq)
        controls.change=Mock()
        controls.split()
        new,origins=controls.change.call_args.args[:2]
        self.assertAlmostEqual(new[0].duration,2.25)
        self.assertAlmostEqual(new[1].duration,2.75)
        self.assertEqual(controls.change.call_args.kwargs['selected_id'],new[1].id)
        self.assertEqual(origins,{new[1].id:new[0].id})
        self.assertEqual(new[2:],seq[1:])

    def test_timeline_simple_click_moves_playhead_and_drag_moves_clip(self):
        controls=object.__new__(SequenceControls)
        seq=example()
        controls.w=SimpleNamespace(cuts=CutPlan(),trim=TrimRange(0,15),
             edits=EditOptions(sequence=seq),seek_output_time=Mock(),
             timeline=SimpleNamespace(source_click_time=2.25,delete=Mock()),note=Mock())
        controls.drag=(('source',0),seq,'move',0,5,2.25)
        controls.pending=None
        controls.change=Mock()
        controls.end_drag()
        controls.w.seek_output_time.assert_called_once_with(2.25)
        controls.change.assert_not_called()
        controls.drag=(('source',0),seq,'move',0,5,2.25)
        controls.pending=(4.25,9.25)
        controls.end_drag()
        self.assertEqual(controls.change.call_args.args[0],(seq[1],seq[0],seq[2]))

    def test_follow_clips_captions_and_undo_after_still_edit(self):
        seq=example()
        state=EditSnapshot(TrimRange(0,15),CutPlan(),EditOptions(sequence=seq,
            text=TextOverlay(captions=(Caption(5.2,6.5,'video'),))))
        new=trimmed_clip(seq,0,'right',7,CutPlan(),state.trim,1)
        changed=remap_state(state,seq,new)
        self.assertAlmostEqual(changed.edits.text.captions[0].start,7.2)
        swapped=remap_state(changed,new,moved_clip(new,0,1))
        self.assertAlmostEqual(swapped.edits.text.captions[0].start,.2)
        history=EditHistory(state);history.record(changed);history.record(swapped)
        self.assertEqual(history.undo(),changed);self.assertEqual(history.undo(),state)


@unittest.skipUnless(os.environ.get('PULSE_RUN_FFMPEG_TESTS')=='1','Opt-in FFmpeg')
class TimelineTimingRenderTests(unittest.TestCase):
    def test_cut_stretched_image_beyond_prepared_duration_and_swap_export(self):
        ff,fp=shutil.which('ffmpeg'),shutil.which('ffprobe')
        def run(*args):
            p=subprocess.run(args,capture_output=True,timeout=90)
            self.assertEqual(p.returncode,0,p.stderr.decode(errors='replace')[-3000:])
            return p.stdout
        with TemporaryDirectory() as folder:
            root=Path(folder)
            picture=root/'image.png';video=root/'video.mp4'
            run(ff,'-v','error','-f','lavfi','-i','color=blue:s=160x90:r=1',
                '-frames:v','1','-threads','1',str(picture))
            run(ff,'-v','error','-f','lavfi','-i','color=red:s=160x90:r=30',
                '-f','lavfi','-i','sine=440','-t','1','-pix_fmt','yuv420p','-c:v','libx264',
                '-threads','1','-c:a','aac',str(video))
            clips,errors=import_sequence_clips(Backend(ff,fp,False),(picture,video),root/'Image Project Sources')
            self.assertEqual(errors,())
            self.assertTrue(clips[0].is_still)
            # Extend past the prepared 5-second MP4. Cut at 5.5 seconds, then
            # put the right-hand image piece after the video.
            extended=trimmed_clip(clips,0,'right',6,CutPlan(),TrimRange(0,6),1)
            parts,_=split_clip(extended,0,5.5)
            reordered=moved_clip(parts,1,2)
            initial=EditSnapshot(TrimRange(0,7),CutPlan(),EditOptions(sequence=reordered))
            first,origins=split_clip(reordered,0,2.137)
            changed=remap_state(initial,reordered,first,origins)
            second,origins=split_clip(first,1,4.731)
            changed=remap_state(changed,first,second,origins)
            changed.cuts.validate_selection(project_media(second),changed.trim)
            self.assertEqual(changed.cuts.ranges,())
            reordered=second
            media=project_media(reordered)
            edits=EditOptions(sequence=reordered)
            state=EditSnapshot(TrimRange(0,7),CutPlan(),edits)
            project=root/'edit.pulse.json'
            save_project(project,media,state)
            self.assertEqual(load_project(project),(media,state))
            output=root/'result.mp4'
            run(*build_export_command(ff,media,state.trim,output,edits))
            result=probe_media(fp,output)
            self.assertAlmostEqual(result.duration,7,delta=.08)
            self.assertTrue(result.has_audio)
            for at,channel in ((.5,2),(5.3,2),(5.8,0),(6.8,2)):
                ppm=run(*preview_command(ff,media,at,32,18,edits,False,trim=state.trim,cuts=state.cuts))
                rgb=run(ff,'-v','error','-ss',str(at),'-i',str(output),'-frames:v','1',
                        '-vf','scale=32:18','-pix_fmt','rgb24','-f','rawvideo','pipe:1')
                for frame in (ppm[-32*18*3:],rgb):
                    i=(9*32+16)*3
                    self.assertGreater(frame[i+channel],200)
                    self.assertLess(frame[i+2-channel],40)
