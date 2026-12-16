"""Background removal should be discoverable and leave a usable local file."""
import importlib.util
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
from urllib.request import Request, urlopen

from editor.imported_media_ui import ImportedMediaDialog, latest_cutout
from ui.app import CaptureApp


class RemoverWorkflowTests(unittest.TestCase):
    def test_dashboard_opens_without_project_picker(self):
        app = SimpleNamespace(backend=object(), recorder=None)
        studio = SimpleNamespace(open_remover=Mock())
        with patch.dict(sys.modules, {'tools.meme_studio.studio': studio}), \
                patch('ui.app.filedialog.askopenfilename') as picker:
            CaptureApp.open_remover(app)
            studio.open_remover.assert_called_once_with()
            picker.assert_not_called()

    def test_latest_cutout_ignores_source_and_partial_files(self):
        with TemporaryDirectory() as folder:
            library = Path(folder)
            old = library / 'first-cutout-11111111.mov'
            new = library / 'second-cutout-22222222.webm'
            for path, modified in [(old, 10), (new, 20),
                                   (library / 'source.mp4', 30),
                                   (library / 'unfinished.part', 40),
                                   (library / 'not-cutout.webm', 50)]:
                path.write_bytes(b'video')
                os.utime(path, (modified, modified))
            self.assertEqual(latest_cutout(library), new)
            new.unlink()
            self.assertEqual(latest_cutout(library), old)
            old.unlink()
            self.assertIsNone(latest_cutout(library))

    def test_latest_cutout_insertion_requires_no_picker(self):
        path = Path('latest-cutout-12345678.webm')
        dialog = SimpleNamespace(window=SimpleNamespace(exporter=SimpleNamespace(busy=False), closing=False),
                                 insert_paths=Mock(), message=Mock())
        with patch('editor.imported_media_ui.latest_cutout', return_value=path), \
                patch('editor.imported_media_ui.filedialog.askopenfilenames') as picker:
            ImportedMediaDialog.add_latest_cutout(dialog)
            dialog.insert_paths.assert_called_once_with((str(path),), 'meme')
            picker.assert_not_called()
        with patch('editor.imported_media_ui.latest_cutout', return_value=None):
            dialog.insert_paths.reset_mock()
            ImportedMediaDialog.add_latest_cutout(dialog)
            dialog.insert_paths.assert_not_called()
            self.assertIn('No saved cutout', dialog.message.configure.call_args.kwargs['text'])

    def test_finished_file_is_returned_by_local_server(self):
        with TemporaryDirectory() as folder, patch.dict(os.environ, LOCALAPPDATA=folder):
            from tools.meme_studio import removal
            # Load the server without changing the real module's library globals
            # or touching the Windows user's library during a test.
            spec = importlib.util.spec_from_file_location(
                'tools.meme_studio._workflow_test_studio',
                Path(removal.__file__).with_name('studio.py'))
            studio = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(studio)
            library = Path(folder) / 'Library'
            library.mkdir()
            saved = library / 'result-cutout-12345678.webm'
            saved.write_bytes(b'example bytes')
            job = removal.Job()
            job.info = dict(state='done', progress=100, name=saved.name)
            with patch.object(studio, 'LIB', library), patch.object(removal, 'job', job):
                server = studio.ThreadingHTTPServer(('127.0.0.1', 0), studio.Handler)
                thread = threading.Thread(target=server.serve_forever, daemon=True)
                thread.start()
                origin = f'http://127.0.0.1:{server.server_port}'
                url = origin + studio.PREFIX
                try:
                    with urlopen(url + 'remover', timeout=5) as response:
                        html = response.read().decode()
                    for label in ('Remove background &amp; save', 'Video ready', 'Open saved folder',
                                  'Save As…', 'Download video', 'Sound on', 'ADD LATEST CUTOUT'):
                        self.assertIn(label, html)
                    self.assertNotIn('hidden playsinline muted', html)
                    with urlopen(url + 'removal-status', timeout=5) as response:
                        self.assertEqual(json.load(response)['name'], saved.name)
                    with urlopen(url + 'library', timeout=5) as response:
                        self.assertEqual(json.load(response)[0]['path'], str(saved))
                    with urlopen(url + 'media?name=' + saved.name, timeout=5) as response:
                        self.assertEqual(response.read(), saved.read_bytes())
                    with patch.object(studio.os, 'startfile', create=True) as open_folder:
                        req = Request(url + 'open-library', data=b'{}', headers={'Origin': origin})
                        with urlopen(req, timeout=5) as response:
                            self.assertTrue(json.load(response)['ok'])
                        open_folder.assert_called_once_with(str(library))
                finally:
                    server.shutdown()
                    server.server_close()
                    thread.join(timeout=5)


if __name__ == '__main__':
    unittest.main()
