"""Exercise the native Quick Edit bridge with an isolated library."""
import os
from pathlib import Path
import shutil
import unittest
from unittest.mock import patch

from tests import test_pulse_plan_ui as fixture


@unittest.skipUnless(os.environ.get('PULSE_RUN_UI_TESTS') == '1', 'Opt-in Windows Tk')
class RemovalBridgeTests(unittest.TestCase):
    pump = fixture.PulsePlanUITests.pump
    cleanup = fixture.PulsePlanUITests.cleanup

    def setUp(self):
        fixture.PulsePlanUITests.setUp(self)

    def test_open_panel_and_insert_meme_as_draggable_overlay(self):
        with patch.dict(os.environ, LOCALAPPDATA=str(self.folder)):
            library = self.folder/'PulseMemeStudio'/'Library'
            library.mkdir(parents=True,exist_ok=True)
            path = library/'meme.mp4'
            shutil.copyfile(self.source,path)
            w = self.window
            w.open_imported_media()
            dialog = w.media_dialog
            self.addCleanup(dialog.close)
            with patch.object(w,'open_background_remover') as native:
                dialog.open_remover()
                native.assert_called_once_with()
            with patch('editor.imported_media_ui.filedialog.askopenfilenames',return_value=(str(path),)) as choose:
                dialog.add('meme')
                self.assertEqual(Path(choose.call_args.kwargs['initialdir']),library)
            self.assertEqual(w.edits.media_clips[0].layout,'Picture in picture')
            self.assertEqual(w.edits.media_clips[0].path,str(path))
