"""Exercise the Quick Edit bridge with an isolated library and the real local server."""
import os
from pathlib import Path
import shutil
import unittest
from unittest.mock import patch
from urllib.request import urlopen

from tests import test_pulse_plan_ui as fixture


@unittest.skipUnless(os.environ.get('PULSE_RUN_UI_TESTS') == '1', 'Opt-in Windows Tk')
class RemovalBridgeTests(unittest.TestCase):
    pump = fixture.PulsePlanUITests.pump
    cleanup = fixture.PulsePlanUITests.cleanup

    def setUp(self):
        fixture.PulsePlanUITests.setUp(self)

    def test_open_panel_and_insert_meme_as_draggable_overlay(self):
        with patch.dict(os.environ, LOCALAPPDATA=str(self.folder)):
            from tools.meme_studio import studio
            library = self.folder/'PulseMemeStudio'/'Library'
            library.mkdir(parents=True,exist_ok=True)
            path = library/'meme.mp4'
            shutil.copyfile(self.source,path)
            w = self.window
            w.open_imported_media()
            dialog = w.media_dialog
            self.addCleanup(dialog.close)
            with patch.object(studio,'LIB',library), patch.object(studio,'_capture_server',None), \
                    patch.object(studio.webbrowser,'open',return_value=True) as browser:
                dialog.open_remover()
                server = studio._capture_server
                try:
                    url = browser.call_args.args[0]
                    with urlopen(url,timeout=5) as response:
                        self.assertIn(b'Pick from video',response.read())
                    with urlopen(url.removesuffix('remover')+'library',timeout=5) as response:
                        self.assertIn(b'meme.mp4',response.read())
                finally:
                    server.shutdown()
                    server.server_close()
            with patch('editor.imported_media_ui.filedialog.askopenfilenames',return_value=(str(path),)) as choose:
                dialog.add('meme')
                self.assertEqual(Path(choose.call_args.kwargs['initialdir']),library)
            self.assertEqual(w.edits.media_clips[0].layout,'Picture in picture')
            self.assertEqual(w.edits.media_clips[0].path,str(path))
