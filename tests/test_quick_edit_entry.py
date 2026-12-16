from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from ui.app import CaptureApp, choose_quick_edit_path


class QuickEditEntryTests(unittest.TestCase):
    def test_existing_latest_is_suggested_but_another_video_can_be_chosen(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / 'latest.mp4'
            path.write_bytes(b'video')
            selected = Path(folder) / 'another.mp4'
            selected.write_bytes(b'video')
            with patch('ui.app.filedialog.askopenfilename', return_value=str(selected)) as picker:
                self.assertEqual(choose_quick_edit_path(None, path, folder), selected)
                picker.assert_called_once()
                self.assertEqual(picker.call_args.kwargs['initialfile'], path.name)
                self.assertEqual(picker.call_args.kwargs['initialdir'], str(path.parent))

    def test_fresh_start_can_choose_existing_mp4(self):
        with TemporaryDirectory() as folder:
            selected = Path(folder) / 'older capture.mp4'
            selected.write_bytes(b'video')
            with patch('ui.app.filedialog.askopenfilename', return_value=str(selected)) as picker:
                self.assertEqual(choose_quick_edit_path(None, None, folder), selected)
                kwargs = picker.call_args.kwargs
                self.assertEqual(kwargs['initialdir'], str(folder))
                self.assertEqual(kwargs['title'], 'Choose an image or video to edit')

    def test_picker_accepts_images_and_dispatches_to_image_timeline(self):
        with TemporaryDirectory() as folder:
            selected = Path(folder)/'photo.png'
            selected.write_bytes(b'photo')
            app = SimpleNamespace(backend=object(), detecting=False, image_cancel=None,
                                  recorder=None, last_file=None, prefs=SimpleNamespace(output=Path(folder)),
                                  open_image_project=Mock(), launch_editor=Mock())
            with patch('ui.app.filedialog.askopenfilename', return_value=str(selected)) as picker:
                CaptureApp.open_quick_edit(app)
                self.assertTrue(any('*.png' in item[1] for item in picker.call_args.kwargs['filetypes']))
            app.open_image_project.assert_called_once_with(selected)
            app.launch_editor.assert_not_called()

    def test_video_still_dispatches_directly(self):
        app = SimpleNamespace(backend=object(), detecting=False, image_cancel=None,
                              recorder=None, last_file=None, prefs=SimpleNamespace(output=Path('.')),
                              open_image_project=Mock(), launch_editor=Mock())
        path = Path('clip.mp4')
        with patch('ui.app.choose_quick_edit_path', return_value=path):
            CaptureApp.open_quick_edit(app)
        app.launch_editor.assert_called_once_with(path)
        app.open_image_project.assert_not_called()
        self.assertEqual(app.last_file,path)

    def test_cancel_duration_does_not_create_a_source(self):
        app = SimpleNamespace(image_cancel=None,set_image_preparing=Mock())
        with patch('ui.app.simpledialog.askfloat',return_value=None):
            CaptureApp.open_image_project(app,Path('photo.png'))
        self.assertIsNone(app.image_cancel)
        app.set_image_preparing.assert_not_called()

    def test_stale_latest_path_falls_back_to_picker_and_cancel_is_safe(self):
        with TemporaryDirectory() as folder:
            missing = Path(folder) / 'missing.mp4'
            with patch('ui.app.filedialog.askopenfilename', return_value=''):
                self.assertIsNone(choose_quick_edit_path(None, missing, folder))


if __name__ == '__main__':
    unittest.main()
