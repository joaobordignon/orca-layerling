"""Any page shown in the tab gets OrcaSlicer's bridge; only the plugin's own is obeyed."""
import io
import sys
import unittest
from contextlib import redirect_stderr

import test_roundtrip as rt


@unittest.skipUnless(sys.platform.startswith("linux"), "sending is Linux-only")
class PageTokenTests(unittest.TestCase):
    def setUp(self):
        rt.PageCapabilityTests.setUp(self)
        self.saved_to = []
        self.page.save_config = self.saved_to.append
        # The unwrapped receiver: these tests choose the token themselves.
        self.receive = type(self.page).on_message.__get__(self.page)
        self.token = self.page._token

    tearDown = rt.PageCapabilityTests.tearDown

    def change_url(self, **extra):
        self.receive({"action": "local_url", "value": "http://elsewhere/", **extra})

    def test_no_wrong_or_old_token_does_nothing(self):
        old = self.token
        self.page.get_ui()  # a new page replaces the token
        err = io.StringIO()
        with redirect_stderr(err):
            self.change_url()
            for token in (None, "", "wrong", "é", 3, old):
                self.change_url(token=token)
            self.receive({"action": "ready"})
        self.assertEqual(self.saved_to, [])
        self.assertEqual(self.page.messages, [])
        self.assertNotIn("elsewhere", err.getvalue())

    def test_own_token_is_obeyed_and_never_logged(self):
        err = io.StringIO()
        with redirect_stderr(err):
            self.change_url(token=self.token)
        self.assertEqual(len(self.saved_to), 1)
        self.assertNotIn(self.token, err.getvalue())

    def test_token_is_in_the_page(self):
        html = self.page.get_ui()
        self.assertIn(f'const PAGE_TOKEN = "{self.page._token}";', html)

    def test_nothing_is_pushed_while_the_page_is_away(self):
        result = {"type": "sent", "ok": True, "name": "a.stl"}
        with redirect_stderr(io.StringIO()):
            self.receive({"action": "bye", "token": self.token})
            self.assertFalse(self.page.post_message({"type": "offer", "base64": "eA=="}) is not False)
            self.page.post_message({"type": "new_export", "file": {"name": "a.stl"}, "send": False})
            self.page.post_message(result)
            self.assertEqual(self.page.messages, [])
            self.receive({"action": "resume", "token": self.token})
        self.assertEqual(self.page.messages, [result])  # only the result waited

    def test_saved_path_waits_for_the_page(self):
        saved = self.storage / "part.stl"
        with redirect_stderr(io.StringIO()):
            self.receive({"action": "bye", "token": self.token})
            self.mod._editor_state = (self.page, False, False)
            self.assertFalse(self.mod.announce_saved_for_layerling(saved))
            self.assertEqual(self.page.messages, [])
            self.receive({"action": "resume", "token": self.token})
        self.assertEqual([m["path"] for m in self.page.messages], [str(saved)])

    def test_errors_carry_no_path(self):
        missing = self.storage / "secret-folder" / "a.stl"
        try:
            open(missing, "rb")
        except OSError as exc:
            self.assertEqual(self.mod.error_text(exc), "No such file or directory")


if __name__ == "__main__":
    unittest.main()
