"""Fixes from the first live test in OrcaSlicer 2.5.2: formats, Downloads folder, logging."""

import base64
import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stderr
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import test_roundtrip as rt
from plugin_under_test import plugin


class FormatTests(unittest.TestCase):
    def test_only_formats_orca_adds_as_objects(self):
        self.assertEqual(plugin.SEND_FORMATS, ("stl", "step", "obj"))
        self.assertNotIn("3mf", plugin.SEND_FORMATS)
        self.assertEqual(plugin.PROJECT_3MF_TEXT, "3MF opens as a project in OrcaSlicer; send STL instead")

    def test_page_explains_3mf(self):
        html = plugin.page_html()
        self.assertIn("const PROJECT_3MF_TEXT = " + json.dumps(plugin.PROJECT_3MF_TEXT), html)
        self.assertIn("3MF is not sent: OrcaSlicer opens it as a project", html)
        self.assertNotIn("A 3MF can open as a project", html)
        self.assertIn("/\\.3mf$/i.test(m.fileName)", html)


class DownloadsDirTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = Path(self.tmp.name)
        (self.home / "Downloads").mkdir()
        self.xdg = self.home / "Telechargements"
        self.xdg.mkdir()
        self.env = (self.home / "env-dl")
        self.env.mkdir()

    def tearDown(self):
        self.tmp.cleanup()

    def find(self, xdg_out=None, xdg_exists=True, env=None, raises=None):
        def run(cmd, **kw):
            self.assertEqual(cmd, ["/usr/bin/xdg-user-dir", "DOWNLOAD"])
            if raises:
                raise raises
            return SimpleNamespace(stdout=(xdg_out or "") + "\n", returncode=0)
        real_exists = os.path.exists
        exists = lambda p: xdg_exists if p == plugin.XDG_USER_DIR else real_exists(p)
        environ = {k: v for k, v in os.environ.items() if k != "XDG_DOWNLOAD_DIR"}
        if env is not None:
            environ["XDG_DOWNLOAD_DIR"] = env

        def no_config(*a, **kw):
            raise AssertionError("user-dirs.dirs must not be read")
        with patch.object(plugin.subprocess, "run", side_effect=run) as ran, \
             patch.object(plugin.os.path, "exists", side_effect=exists), \
             patch.object(plugin.Path, "home", return_value=self.home), \
             patch.dict(plugin.os.environ, environ, clear=True), \
             patch.object(plugin.Path, "read_text", side_effect=no_config), \
             patch("builtins.open", side_effect=no_config):
            found = plugin.find_downloads_dir()
        return found, ran.call_count

    def test_xdg_user_dir_first(self):
        self.assertEqual(self.find(str(self.xdg), env=str(self.env)), (self.xdg, 1))

    def test_xdg_answers_home_or_nothing(self):
        for out in (str(self.home), "", "relative/dir", str(self.home / "missing")):
            with self.subTest(out=out):
                self.assertEqual(self.find(out, env=str(self.env))[0], self.env)

    def test_env_then_home_downloads(self):
        self.assertEqual(self.find(xdg_exists=False, env="$HOME/env-dl"), (self.env, 0))
        self.assertEqual(self.find(xdg_exists=False, env="env-dl")[0], self.home / "Downloads")
        self.assertEqual(self.find(xdg_exists=False, env=str(self.home / "nope"))[0], self.home / "Downloads")
        self.assertEqual(self.find(xdg_exists=False)[0], self.home / "Downloads")
        self.assertEqual(self.find(raises=OSError("boom"))[0], self.home / "Downloads")

    def test_found_once(self):
        saved = list(plugin._downloads)
        plugin._downloads.clear()
        try:
            with patch.object(plugin, "find_downloads_dir", return_value=self.xdg) as find:
                self.assertEqual(plugin.downloads_dir(), self.xdg)
                self.assertEqual(plugin.downloads_dir(), self.xdg)
            self.assertEqual(find.call_count, 1)
        finally:
            plugin._downloads[:] = saved


class PermissionTests(unittest.TestCase):
    def setUp(self):
        self.saved = list(plugin._storage), list(plugin._downloads)
        plugin._storage[:] = [Path("/data/layerling")]
        plugin._downloads[:] = [Path("/home/u/Downloads")]

    def tearDown(self):
        plugin._storage[:], plugin._downloads[:] = self.saved

    def test_no_config_paths_and_xdg_command_declared(self):
        with patch.object(plugin.os.path, "exists", side_effect=lambda p: p == plugin.XDG_USER_DIR):
            perms = plugin.permissions(can_send=True)
        paths = perms["fs_read"] + perms["fs_readwrite"]
        self.assertFalse([p for p in paths if "user-dirs" in p or "config" in p])
        self.assertIn(repr(["/usr/bin/xdg-user-dir", "DOWNLOAD"]), perms["process"])
        self.assertIn("/home/u/Downloads/*", perms["fs_read"])
        with patch.object(plugin.os.path, "exists", return_value=False):
            self.assertNotIn(repr(["/usr/bin/xdg-user-dir", "DOWNLOAD"]),
                             plugin.permissions(can_send=True)["process"])


class LogTests(unittest.TestCase):
    def test_summary_hides_file_data(self):
        text = plugin.log_summary({"action": "file", "fileName": "a.stl", "size": 4, "base64": "bWVzaA=="})
        self.assertEqual(json.loads(text), {"action": "file", "fileName": "a.stl", "size": 4, "base64": "<8 chars>"})
        self.assertLessEqual(len(plugin.log_summary({"x": "y" * 1000})), 300)
        self.assertEqual(plugin.log_summary("plain"), '"plain"')

    def test_page_logs_editor_and_plugin_messages(self):
        html = plugin.page_html()
        self.assertIn("let text = `editor → ${m.type}`;", html)
        self.assertIn("orca.postMessage({ action: 'log', text })", html)
        self.assertIn("log('plugin → ' + JSON.stringify(msg).slice(0, 200));", html)


@unittest.skipUnless(plugin.CAN_SEND, "sending is Linux-only")
class CapabilityTests(unittest.TestCase):
    """The page capability with the round-trip fixture (a fake orca module)."""

    setUp = rt.PageCapabilityTests.setUp
    tearDown = rt.PageCapabilityTests.tearDown
    send = rt.PageCapabilityTests.send

    def test_3mf_from_downloads_is_refused(self):
        download = self.storage / "dl" / "Cube.3mf"
        download.parent.mkdir()
        download.write_bytes(b"PK")
        self.page._announced = str(download)
        err = io.StringIO()
        with redirect_stderr(err):
            msg = self.send({"action": "send_download", "path": str(download)})
        self.assertEqual(msg["ok"], False)
        self.assertEqual(msg["error"], "Cube.3mf: 3MF opens as a project in OrcaSlicer; send STL instead")
        self.assertEqual(self.handed, [])
        self.assertFalse((self.storage / "designs" / "Cube.3mf").exists())
        self.assertIn('[layerling] page → {"action": "send_download"', err.getvalue())
        self.assertIn('[layerling] → page: {"type": "sent", "ok": false', err.getvalue())

    def test_3mf_export_is_refused(self):
        data = b"PK\x03\x04"
        with redirect_stderr(io.StringIO()):
            msg = self.send({"action": "file", "fileName": "Cube.3mf", "mediaType": "model/3mf",
                             "size": len(data), "base64": base64.b64encode(data).decode()})
        self.assertEqual((msg["ok"], msg["error"]), (False, plugin.PROJECT_3MF_TEXT))
        self.assertEqual(self.handed, [])

    def test_page_log_lines_go_to_stderr_only(self):
        err = io.StringIO()
        with redirect_stderr(err):
            self.page.on_message({"action": "log", "text": "editor → layerling:file Cube.stl (12 bytes)"})
        self.assertEqual(err.getvalue(), "[layerling] page: editor → layerling:file Cube.stl (12 bytes)\n")
        self.assertEqual(self.page.messages, [])

    def test_obj_and_step_are_sent(self):
        for name in ("Gear.obj", "Gear.STP"):
            with self.subTest(name=name), redirect_stderr(io.StringIO()):
                msg = self.send({"action": "file", "fileName": name, "mediaType": "model/x", "size": 2,
                                 "base64": base64.b64encode(b"ok").decode()})
                self.assertTrue(msg["ok"], msg)
        self.assertEqual([p.name for p in self.handed], ["Gear.obj", "Gear.step"])


if __name__ == "__main__":
    unittest.main()
