"""Opt-in Tk integration checks on Windows: PULSE_RUN_UI_TESTS=1."""
import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
import time
import tkinter as tk
import unittest
from unittest.mock import patch
from capture.ffmpeg_backend import Backend, run
from capture.window_picker import enable_dpi_awareness
from editor.editor_window import EditorWindow
from editor.models import TrimRange
from ui import theme


@unittest.skipUnless(os.environ.get('PULSE_RUN_UI_TESTS') == '1', 'Opt-in Windows Tk integration')
class EditorUITests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.folder = Path(self.temp.name)
        self.ffmpeg, self.probe = shutil.which('ffmpeg'), shutil.which('ffprobe')
        self.assertTrue(self.ffmpeg and self.probe)
        self.source = self.folder / 'ui sample.mp4'
        result = run([self.ffmpeg, '-v', 'error', '-f', 'lavfi', '-i',
                      'testsrc2=size=640x480:rate=30', '-t', '4', '-c:v', 'libx264', str(self.source)], 30)
        self.assertEqual(result.returncode, 0, result.stderr)
        enable_dpi_awareness()
        self.root = tk.Tk()
        self.root.withdraw()
        theme.install(self.root)
        self.errors = []
        self.root.report_callback_exception = lambda *args: self.errors.append(args)
        self.window = EditorWindow(self.root, self.source, Backend(self.ffmpeg, self.probe, True))
        self.addCleanup(self.cleanup_ui)
        self.pump_until(lambda: self.window.media and self.window.video.photo)

    def cleanup_ui(self):
        if not self.window.closed:
            self.window.close()
            self.pump_until(lambda: self.window.closed)
        if self.window.preview:
            self.window.preview._thread.join(15)
        self.root.destroy()

    def pump_until(self, condition, timeout=15):
        deadline = time.monotonic()+timeout
        while time.monotonic() < deadline:
            self.root.update()
            if condition():
                self.assertFalse(self.errors, self.errors)
                return
            time.sleep(.02)
        self.fail(f'Tk condition timed out: {self.window.note.cget("text")} / {self.errors}')

    def next_picture(self, action):
        old = self.window.video.photo
        action()
        self.pump_until(lambda: self.window.video.photo is not old)

    def test_direct_text_and_native_remover(self):
        from editor.text_style_dialog import TextStyleDialog
        from tools.meme_studio import removal
        w=self.window
        w.tool_buttons['TEXT'].invoke()
        dialog=next(child for child in w.winfo_children() if isinstance(child,TextStyleDialog))
        self.assertFalse(w.inspector_visible)
        self.assertFalse(w.edits.text.enabled)
        dialog.input.insert('1.0','Text added in one step')
        dialog.apply_and_close()
        self.assertTrue(w.edits.text.enabled)
        self.assertTrue(w.overlay_tools.text_on.get())
        self.assertFalse(dialog.winfo_exists())
        w.commit_entries()
        self.assertEqual(w.edits.text.text,'Text added in one step')
        # Test the native tool button, not the browser or intermediate media panel.
        with patch.dict(os.environ,LOCALAPPDATA=str(self.folder)), \
             patch.object(removal,'backend',return_value=w.backend), \
             patch('editor.background_remover_ui.filedialog.askopenfilename') as picker:
            prior=w.trim
            w.remover_button.invoke()
            native=w.remover_dialog
            self.pump_until(lambda:native.picture is not None)
            picker.assert_not_called()
            self.assertEqual(native.path,self.source)
            self.assertEqual(tuple(map(int,native.resizable())),(1,1))
            self.assertFalse(native.transient())
            native.geometry('780x540')
            self.pump_until(lambda:native.winfo_width()==780 and native.bounds is not None
                            and native.picture.width()<=native.canvas.winfo_width()-4
                            and not native.preview_active and not native.debounce)
            small=native.bounds[2:]
            if native.tk.call('tk','windowingsystem')=='win32':
                native.state('zoomed')
                self.pump_until(lambda:native.state()=='zoomed' and not native.preview_active
                                and not native.debounce and native.bounds[2]>small[0])
                native.state('normal')
            else:
                native.geometry('1000x700')
            self.pump_until(lambda:not native.preview_active and not native.debounce)
            # Coordinates refer to the same source location at any window size.
            from types import SimpleNamespace
            x,y,width,height=native.bounds
            self.assertEqual(native.point(SimpleNamespace(x=x+width/2,y=y+height/2)),(.5,.5))
            native.apply_button.invoke()
            self.pump_until(lambda:native.closed and bool(w.edits.sequence),timeout=60)
            clip=w.edits.sequence[0]
            self.assertTrue(clip.cutout)
            self.assertTrue(clip.media.path.is_file())
            self.assertIn('PulseMemeStudio',str(clip.media.path))
            self.assertNotEqual(clip.media.path,self.source)
            self.assertEqual(w.trim,prior)
            self.assertEqual(w.edits.media_clips,())
            self.assertTrue(w.edits.text.enabled)
            w.undo_timeline()
            self.assertFalse(w.edits.sequence)
            self.assertEqual(w.media.path,self.source)
            w.redo_timeline()
            self.assertTrue(w.edits.sequence[0].cutout)

    def test_tools_crop_drag_trim_brand_export_and_small_window(self):
        w = self.window
        self.assertFalse(w.edits.branding.enabled)
        self.next_picture(lambda: w.select_tool('FORMAT'))
        w.format_choice.set('9:16 Vertical')
        self.next_picture(w.format_changed)
        self.assertLess(w.video.photo.width(), w.video.photo.height())
        self.next_picture(lambda: w.select_tool('CROP'))
        self.assertTrue(w.video.source_view)
        self.assertTrue(w.video.find_withtag('crop'))
        crop_before = w.edits.crop
        x1, y1, x2, y2 = w.video.crop_bounds()
        w.video.event_generate('<Button-1>', x=round((x1+x2)/2), y=round((y1+y2)/2))
        w.video.event_generate('<B1-Motion>', x=10000, y=10000)
        w.video.event_generate('<ButtonRelease-1>')
        self.root.update()
        self.assertNotEqual(w.edits.crop.x, crop_before.x)
        w.edits.validate(w.media)
        crop_after = w.edits.crop
        w.update_trim(TrimRange(.5, 2.5))
        self.assertEqual(w.edits.crop, crop_after)
        self.next_picture(lambda: w.select_tool('BRAND'))
        self.assertFalse(w.video.find_withtag('crop'))
        w.brand_on.set(True)
        w.brand_corner.set('Top left')
        w.brand_size.set('Large')
        self.next_picture(w.brand_changed)
        self.assertTrue(w.edits.branding.enabled)
        w.geometry('760x700')
        self.root.update()
        for name in ('TRIM', 'FORMAT', 'CROP', 'BRAND'):
            self.next_picture(lambda name=name: w.select_tool(name))
            panel = w.panels[name]
            self.assertGreater(w.video.winfo_height(), 120)
            self.assertGreaterEqual(w.timeline.winfo_height(), 65)
            self.assertGreater(w.export_button.winfo_height(), 30)
            # Every visible tool control fits its panel, including the last row.
            def check_children(parent):
                for child in parent.winfo_children():
                    if child.winfo_ismapped():
                        self.assertLessEqual(child.winfo_y()+child.winfo_height(), parent.winfo_height()+1,
                                             f'{name}: {child} extends below {parent}')
                        self.assertLessEqual(child.winfo_x()+child.winfo_width(), parent.winfo_width()+1,
                                             f'{name}: {child} extends beyond {parent}')
                        check_children(child)
            check_children(panel)
        w.export()
        self.assertFalse(w.video.enabled)
        self.pump_until(lambda: w.last_export is not None)
        self.assertTrue(w.last_export.is_file())
        self.assertIn('EXPORTED', w.note.cget('text'))
        self.assertTrue(w.video.enabled)
        w.format_choice.set('Original')
        self.next_picture(w.format_changed)
        self.assertIsNone(w.edits.crop)
        self.assertEqual(w.trim, TrimRange(.5, 2.5))
        self.assertFalse(self.errors)

    def test_play_pause_stop_and_crop_live_feedback(self):
        w = self.window
        w.update_trim(TrimRange(.5, 2.5))
        w.seek(1.0)
        w.play_preview()
        self.assertTrue(w.playing)
        self.assertAlmostEqual(w.play_anchor, 1.0, places=2)
        self.assertEqual(str(w.play_button.cget('state')), 'disabled')
        self.assertEqual(str(w.pause_button.cget('state')), 'normal')
        self.pump_until(lambda: w.position > 1.08, timeout=8)

        w.pause_preview()
        paused = w.position
        self.assertFalse(w.playing)
        self.assertEqual(str(w.play_button.cget('state')), 'normal')
        self.assertEqual(str(w.pause_button.cget('state')), 'disabled')
        time.sleep(.15)
        self.root.update()
        self.assertAlmostEqual(w.position, paused, delta=.03)

        w.play_preview()
        self.assertAlmostEqual(w.play_anchor, paused, delta=.03)
        self.pump_until(lambda: w.position > paused+.05, timeout=8)
        w.stop_preview()
        self.assertFalse(w.playing)
        self.assertAlmostEqual(w.position, w.trim.start, places=2)

        w.update_trim(TrimRange(.5, .9))
        w.seek(.82)
        w.play_preview()
        self.pump_until(lambda: not w.playing, timeout=8)
        self.assertAlmostEqual(w.position, .9, places=2)

        self.next_picture(lambda: w.select_tool('CROP'))
        w.format_choice.set('9:16 Vertical')
        self.next_picture(w.format_changed)
        self.assertTrue(w.video.source_view)
        before = [tuple(w.video.coords(item)) for item in w.video.find_withtag('crop')]
        self.assertTrue(before)
        moved = w.edits.crop.moved(w.media, w.edits.crop.x+40, w.edits.crop.y)
        w.crop_changed(moved)
        self.root.update()
        after = [tuple(w.video.coords(item)) for item in w.video.find_withtag('crop')]
        self.assertNotEqual(before, after)
        self.assertEqual(w.edits.crop, moved)

        self.next_picture(lambda: w.select_tool('FORMAT'))
        self.assertFalse(w.video.source_view)
        self.assertLess(w.video.photo.width(), w.video.photo.height())

    def test_close_cancels_live_export(self):
        w = self.window
        children = []
        def slow_popen(command, **kwargs):
            command.insert(command.index('-i'), '-re')
            child = subprocess.Popen(command, **kwargs)
            children.append(child)
            return child
        w.exporter._popen = slow_popen
        w.export()
        self.pump_until(lambda: bool(children))
        w.close()
        self.pump_until(lambda: w.closed)
        self.assertIsNotNone(children[0].poll())
        self.assertEqual(list(self.folder.iterdir()), [self.source])
