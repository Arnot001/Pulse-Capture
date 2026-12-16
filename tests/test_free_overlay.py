import unittest
from dataclasses import replace
from tempfile import TemporaryDirectory
from pathlib import Path
from types import SimpleNamespace
from tests.test_imported_media_preview import FakeMediaCanvas
from editor.imported_media import media_bounds,with_media_position,resized_media
from editor.project_file import encode,decode

class FreeOverlay(unittest.TestCase):
    def test_full_width_drag_and_restore(self):
        with TemporaryDirectory() as tmp:
            c=FakeMediaCanvas(Path(tmp))
            w=c.window
            old=replace(w.edits.media_clips[0],scale=1)
            w.edits=replace(w.edits,media_clips=(old,))
            self.assertTrue(c.begin_media(SimpleNamespace(x=320,y=160)))
            c.move_media(SimpleNamespace(x=150,y=110))
            moved=w.edits.media_clips[0]
            moved.validate()
            b=media_bounds(moved,640,360)
            self.assertEqual((b.x,b.y),(-170,-50))
            self.assertEqual(decode(encode(moved)),moved)
            w.timeline_history.end()
            self.assertEqual(w.timeline_history.undo().edits.media_clips[0],old)
            self.assertEqual(media_bounds(old,640,360).x,0)
            large=resized_media(old,1.5,-260,50,180,320)
            large.validate()
            self.assertEqual(media_bounds(large,180,320).width,270)
            for x in (-90,0,70):
                cue=with_media_position(old,x,100,180,320)
                self.assertEqual(media_bounds(cue,180,320).x,x)
