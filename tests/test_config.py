import json
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from plugin_under_test import plugin


class ConfigTests(unittest.TestCase):
    def test_defaults_to_layerling_com(self):
        cfg = plugin.read_config({})
        self.assertEqual(cfg, {"source": "web", "local_url": plugin.DEFAULT_LOCAL_URL, "auto": False})
        self.assertEqual(plugin.WEB_URL, "https://layerling.com/")
        self.assertEqual(plugin.DEFAULT_LOCAL_URL, "http://127.0.0.1:47317/")

    def test_old_and_bad_values(self):
        self.assertEqual(plugin.read_config({"source": "home"})["source"], "local")
        self.assertEqual(plugin.read_config({"source": "ftp"})["source"], "web")
        for url in ("javascript:alert(1)", "file:///etc/passwd", "http://", "http://a b", 7, "x" * 3000):
            with self.subTest(url=url):
                self.assertEqual(plugin.read_config({"local_url": url})["local_url"], plugin.DEFAULT_LOCAL_URL)
        url = "http://192.168.1.20:47317/?editor=1"
        self.assertEqual(plugin.read_config({"local_url": url, "auto": True}),
                         {"source": "web", "local_url": url, "auto": True})

    def test_user_local_url_is_kept_as_written(self):
        for url in ("http://192.168.1.20:47317/?editor=1", "http://box:8080/", "https://cad.example/x?project=42"):
            with self.subTest(url=url):
                self.assertEqual(plugin.read_config({"local_url": url})["local_url"], url)
                self.assertEqual(plugin.init_message({"local_url": url}, None, True, False)["sources"]["local"], url)

    def test_init_message(self):
        msg = plugin.init_message({"source": "local", "local_url": "http://box:1/"}, Path("/d"), False, True)
        self.assertEqual(msg, {
            "type": "init", "sources": {"web": plugin.WEB_URL, "local": "http://box:1/"},
            "source": "local", "auto": False, "canSend": False, "hasApp": True, "downloads": "/d",
        })
        self.assertEqual(plugin.init_message({}, None, True, False)["downloads"], "")
        self.assertTrue(plugin.init_message({"auto": True}, None, True, False)["auto"])

    def test_downloads_fallback_off_by_default(self):
        self.assertFalse(plugin.read_config({})["auto"])
        self.assertIn('<input type="checkbox" id="auto">', plugin.page_html())
        self.assertNotIn('id="auto" checked', plugin.page_html())

    def test_page_text(self):
        html = plugin.page_html()
        self.assertIn("Sending to the plate works on Linux for now", html)
        self.assertIn('<option value="web">layerling.com</option>', html)
        self.assertIn('<option value="local">Local layerling</option>', html)
        self.assertIn(json.dumps({"web": plugin.WEB_URL, "local": plugin.DEFAULT_LOCAL_URL}), html)
        self.assertNotIn("127.0.0.1", plugin.PAGE_HTML)  # one source for the URLs: the Python constants


class StorageTests(unittest.TestCase):
    def setUp(self):
        self.saved = list(plugin._storage)
        plugin._storage.clear()

    def tearDown(self):
        plugin._storage[:] = self.saved

    def fake_orca(self, storage):
        return SimpleNamespace(host=SimpleNamespace(plugin=SimpleNamespace(storage=storage)))

    def test_uses_orca_storage_once(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "plugin_data" / "_subscribed" / "user" / "key"
            calls = []
            def storage():
                calls.append(1)
                return str(target)
            with patch.object(plugin, "orca", self.fake_orca(storage)):
                self.assertEqual(plugin.storage_dir(), target.resolve())
                self.assertTrue(target.is_dir())
                self.assertEqual(plugin.storage_dir(), target.resolve())
            self.assertEqual(len(calls), 1)
            self.assertEqual(plugin.send_script_path(), target.resolve() / "send_to_orca.sh")

    def test_falls_back_to_plugin_folder(self):
        def storage():
            raise RuntimeError("not inside a plugin callback")
        with patch.object(plugin, "orca", self.fake_orca(storage)):
            self.assertEqual(plugin.storage_dir(), plugin.HERE)


class PermissionTests(unittest.TestCase):
    def setUp(self):
        self.saved = list(plugin._storage)
        plugin._storage[:] = [Path("/data/layerling")]

    def tearDown(self):
        plugin._storage[:] = self.saved

    def test_linux_declares_what_it_runs_and_writes(self):
        with patch.object(plugin.sys, "platform", "linux"), \
             patch.object(plugin.os.path, "exists", return_value=False):
            perms = plugin.permissions(can_send=True)
        for path in ("/data/layerling", "/data/layerling/*", "/data/layerling/designs", "/data/layerling/designs/*",
                     "/data/layerling/send_path.txt", "/data/layerling/outbox/*"):
            self.assertIn(path, perms["fs_readwrite"])
        self.assertIn("/data/layerling/outbox/*", perms["fs_read"])
        self.assertTrue(perms["threading"])
        sends = [p for p in perms["process"] if "send_to_orca.sh" in p]
        # One fixed command: the file to send travels in send_path.txt.
        self.assertEqual(sends, [repr(["/bin/sh", "/data/layerling/send_to_orca.sh", plugin.orca_executable()])])
        browser = [repr(["xdg-open", url]) for url in plugin.PANEL_LINKS.values()]
        self.assertEqual(perms["process"], browser + [
            repr(plugin.list_command(plugin.downloads_dir())), *sends,
        ])
        self.assertNotIn(repr([plugin.LAYERLING_APP]), perms["process"])
        self.assertFalse(any("layerling_host.js" in p for p in perms["fs_read"]))

    def test_start_command_only_with_the_app(self):
        with patch.object(plugin.os.path, "exists", return_value=True):
            self.assertIn(repr([plugin.LAYERLING_APP]), plugin.permissions(can_send=True)["process"])

    def test_macos_declares_only_the_browser_commands(self):
        with patch.object(plugin.sys, "platform", "darwin"):
            perms = plugin.permissions(can_send=False)
        self.assertEqual(perms["process"], [repr(["open", url]) for url in plugin.PANEL_LINKS.values()])
        self.assertTrue(perms["threading"])

    def test_other_systems_can_export_from_the_panel(self):
        with patch.object(plugin.sys, "platform", "win32"), \
             patch.object(plugin, "downloads_dir", return_value=Path("/downloads")):
            perms = plugin.permissions(can_send=False)
        self.assertIn("/data/layerling/outbox/*", perms["fs_readwrite"])
        self.assertIn("/downloads/*", perms["fs_readwrite"])
        self.assertNotIn("process", perms)
        self.assertNotIn("threading", perms)


if __name__ == "__main__":
    unittest.main()
