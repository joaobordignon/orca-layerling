"""The path of a file saved for layerling's Import, relayed from the panel to the tab page."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from plugin_under_test import plugin


class FakePage:
    def __init__(self, result=None, raises=False):
        self.messages, self.result, self.raises = [], result, raises

    def post_message(self, msg):
        if self.raises:
            raise RuntimeError("page is gone")
        self.messages.append(msg)
        return self.result


class RelayTests(unittest.TestCase):
    def setUp(self):
        self.saved = plugin._editor_state, list(plugin._pending_saved)
        plugin._pending_saved.clear()

    def tearDown(self):
        plugin._editor_state = self.saved[0]
        plugin._pending_saved[:] = self.saved[1]

    def test_message_has_the_absolute_path(self):
        with patch.object(plugin.Path, "home", return_value=Path("/home/u")):
            msg = plugin.saved_for_layerling_message(Path("/home/u/Downloads/gear-2.stl"))
        self.assertEqual(msg, {
            "type": "saved_for_layerling", "path": "/home/u/Downloads/gear-2.stl", "name": "gear-2.stl",
            "steps": plugin.IMPORT_STEPS,
        })
        # The file window's Ctrl+L opens only a full path: never "~" or a relative one.
        with tempfile.TemporaryDirectory() as tmp, patch.object(plugin.os, "getcwd", return_value=tmp):
            relative = plugin.saved_for_layerling_message(Path("Downloads/a.stl"))["path"]
        self.assertTrue(relative.startswith("/"), relative)
        self.assertNotIn("~", plugin.saved_for_layerling_message(Path("/home/u/Downloads/a.stl"))["path"])
        self.assertFalse(hasattr(plugin, "display_path"))
        self.assertEqual(plugin.IMPORT_STEPS,
                         "1. In layerling, open Import. 2. Click 'click to choose from your computer'. "
                         "3. In the file window press Ctrl+L, paste the full path (Ctrl+V) and press Enter.")

    def test_file_names_without_spaces(self):
        for name, expected in (("TestCube", "testcube.stl"), ("Whole plate", "whole-plate.stl"),
                               ("  My   Bracket v2 ", "my-bracket-v2.stl"), ("Größe Teil", "größe-teil.stl"),
                               ("a/b:c", "a_b_c.stl"), ("", "object.stl"), ("CON", "_con.stl")):
            with self.subTest(name=name):
                self.assertEqual(plugin.panel_object_filename(name), expected)
        self.assertEqual(plugin.WHOLE_PLATE_FILE, "whole-plate.3mf")

    def test_delivered_to_the_open_page(self):
        page = FakePage()
        plugin._editor_state = (page, False, False)
        plugin._pending_saved.append({"type": "saved_for_layerling", "path": "/old"})
        self.assertTrue(plugin.announce_saved_for_layerling(Path("/dl/a.stl")))
        self.assertEqual([m["path"] for m in page.messages], ["/dl/a.stl"])
        self.assertEqual(plugin._pending_saved, [])

    def test_kept_when_no_page_or_posting_fails(self):
        for page in (None, FakePage(raises=True), FakePage(result=False)):
            with self.subTest(page=page):
                plugin._editor_state = (page, False, False)
                self.assertFalse(plugin.announce_saved_for_layerling(Path("/dl/a.stl")))
                self.assertFalse(plugin.announce_saved_for_layerling(Path("/dl/b.stl")))
                self.assertEqual([m["path"] for m in plugin._pending_saved], ["/dl/b.stl"])  # the last one only


class HtmlTests(unittest.TestCase):
    def test_page_bar(self):
        html = plugin.page_html()
        self.assertIn('<span id="saved" hidden>', html)
        self.assertIn('<button id="copypath" title="Copy the full path, to paste in the file window">Copy path</button>', html)
        self.assertIn('<button id="howto" aria-expanded="false" aria-controls="howtopanel">How to import</button>', html)
        self.assertIn('<div id="howtopanel" hidden><p id="howtosteps"></p><button id="howtoclose"', html)
        self.assertIn("await navigator.clipboard.writeText(savedPath);", html)
        self.assertIn("case 'saved_for_layerling':", html)
        self.assertIn("toast(text, 'saved', [['Copy path', copySavedPath], ['How to import', () => showHowto(true)]]);",
                      html)

    def test_panel(self):
        self.assertIn('<button id="copypath" type="button">Copy full path</button>', plugin.PANEL_HTML)
        self.assertIn('<input id="savedpath" class="path-field" type="text" readonly aria-label="Full path">',
                      plugin.PANEL_HTML)
        self.assertIn('<strong id="savedname"></strong>', plugin.PANEL_HTML)
        self.assertIn("Recent files for layerling", plugin.PANEL_HTML)
        self.assertIn("<li>Press Ctrl+L, then Ctrl+V.</li>", plugin.PANEL_HTML)


if __name__ == "__main__":
    unittest.main()
