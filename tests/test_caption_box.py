from dataclasses import asdict
from types import SimpleNamespace
import tkinter as tk
import unittest
from unittest.mock import Mock, patch

from editor.style_controls import StyleControls
from editor.style_preview import StylePreview
from editor.typography import CaptionStyle


class BoxTests(unittest.TestCase):
    def setUp(self):
        root=tk.Tcl()
        self.root=root
        c=self.controls=StyleControls.__new__(StyleControls)
        c.enabled=tk.BooleanVar(root,True)
        c.position=tk.StringVar(root,'Centre')
        c.preset=tk.StringVar(root,'Meme / Reaction')
        c.theme=tk.StringVar(root,'Classic')
        c.sync=c.on_change=Mock()
        c.loading=False
        style=CaptionStyle(box_width=80,max_lines=4,font_size=70,free_position=True,y_offset=.2)
        c.variables={k:(tk.BooleanVar if type(v)==bool else tk.StringVar)(root,v)
                     for k,v in asdict(style).items() if k!='theme'}
        p=self.preview=StylePreview.__new__(StylePreview)
        p.photo=Mock()
        p.photo.width.return_value=300
        p.photo.height.return_value=533
        p.winfo_width=lambda:400
        p.winfo_height=lambda:600
        p.window=Mock()
        p.window.edits.encoded_size.return_value=(1080,1920)
        p.editor=Mock()
        p.editor.get.return_value='ON THE BONNET'
        p.controls=c
        p.delete=p.create_rectangle=p.request=Mock()
        p.pending=p.gesture=None
        p.token=0
        p.draw_box()

    def drag(self,sx,sy,dx,dy):
        p=self.preview
        x,y,w,h,*_=p.box
        event=SimpleNamespace(x=round(x+sx*w/2),y=round(y+sy*h/2))
        p.press_box(event)
        event.x+=dx
        event.y+=dy
        p.move_box(event)
        p.release_box(event)
        return self.controls.read_style()

    def test_move_and_preset(self):
        before=self.drag(0,0,-30,100)
        self.assertAlmostEqual(before.x_offset,-.1)
        self.assertGreater(before.y_offset,.38)
        with patch('editor.style_controls.load_style_library',return_value={'presets':{}}):
            self.controls.choose_preset()
        after=self.controls.read_style()
        self.assertEqual(after.theme,'Meme / Reaction')
        self.assertEqual((after.box_width,after.max_lines,after.font_size),(80,4,70))
        self.assertEqual((after.x_offset,after.y_offset),(before.x_offset,before.y_offset))

    def test_sides_and_corners(self):
        self.assertEqual(self.drag(-1,0,-30,0).box_width,100)
        self.assertEqual(self.drag(1,0,-60,0).box_width,60)
        result=self.drag(1,1,30,0)
        self.assertEqual(result.box_width,80)
        self.assertGreater(result.font_size,70)
        self.assertEqual(result.y_offset,.2)

    def test_width_uses_glyphs(self):
        from editor.typography import _wrap_pixels
        font=Mock()
        font.getmetrics.return_value=(80,20)
        font.getlength.side_effect=lambda char:80 if char=='W' else 20
        self.assertEqual(_wrap_pixels('iiii iiii\nWW WW',font,2),['iiii iiii','WW','WW'])
