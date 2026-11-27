import importlib.util
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from plugin_under_test import PATH, ROOT, load, plugin

BUILD = ROOT / "tools" / "build.py"
spec = importlib.util.spec_from_file_location("layerling_build", BUILD)
build = importlib.util.module_from_spec(spec)
spec.loader.exec_module(build)


def scripts(html: str) -> list[str]:
    return re.findall(r"<script>(.*?)</script>", html, re.S)


def node_check(test: unittest.TestCase, html: str) -> None:
    found = scripts(html)
    test.assertEqual(len(found), 2, "host module + page script")
    with tempfile.TemporaryDirectory() as tmp:
        for i, body in enumerate(found):
            js = Path(tmp) / f"script{i}.js"
            js.write_text(body, encoding="utf-8")
            proc = subprocess.run(["node", "--check", str(js)], capture_output=True, text=True)
            test.assertEqual(proc.returncode, 0, proc.stderr)


class BuiltPluginTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Built into an empty folder: nothing beside it to read at runtime.
        cls.tmp = tempfile.TemporaryDirectory()
        cls.out = Path(cls.tmp.name) / "cloud_plugin-generated-name.py"
        subprocess.run([sys.executable, str(BUILD), "--out", str(cls.out)], check=True, capture_output=True)
        cls.built = load(cls.out, "layerling_built")

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_host_module_is_inlined(self):
        host_js = (ROOT / "layerling_host.js").read_text(encoding="utf-8")
        self.assertEqual(self.built.HOST_MODULE, host_js)
        self.assertFalse(list(self.out.parent.glob("*.js")))
        with patch.object(Path, "read_text", side_effect=AssertionError("file read at runtime")), \
             patch("builtins.open", side_effect=AssertionError("file read at runtime")):
            html = self.built.page_html()
        self.assertIn(host_js, html)
        self.assertIn("function createLayerlingHost", html)
        self.assertNotIn("__HOST_MODULE__", html)

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_built_page_scripts_parse(self):
        node_check(self, self.built.page_html())

    def test_built_file_still_works(self):
        self.assertEqual(self.built.validate_file_payload(
            {"fileName": "a.stl", "mediaType": "model/stl", "size": 4, "base64": "bWVzaA=="})[2], b"mesh")

    def test_only_one_marker_replaced(self):
        source = (ROOT / "layerling_tab.py").read_text(encoding="utf-8")
        built = self.out.read_text(encoding="utf-8")
        self.assertEqual(built.count("HOST_MODULE = "), source.count("HOST_MODULE = "))
        self.assertNotIn(build.MARKER, built)


class SourcePageTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_page_scripts_parse(self):
        node_check(self, plugin.page_html())


class MetadataTests(unittest.TestCase):
    def test_metadata(self):
        meta = build.metadata(PATH.read_text(encoding="utf-8"))
        self.assertEqual(meta["name"], "layerling")
        self.assertEqual(meta["author"], "joaobordignon")
        self.assertRegex(meta["version"], r"^\d+\.\d+\.\d+$")
        self.assertNotIn("\n", meta["description"])
        self.assertLessEqual(len(meta["description"]), 100)

    def test_print_version(self):
        out = subprocess.run([sys.executable, str(BUILD), "--print-version"],
                             check=True, capture_output=True, text=True).stdout.strip()
        self.assertEqual(out, build.metadata((ROOT / "layerling_tab.py").read_text(encoding="utf-8"))["version"])

    def test_rejects_bad_input(self):
        source = (ROOT / "layerling_tab.py").read_text(encoding="utf-8")
        for bad_source, host_js in (
            (source.replace(build.MARKER, ""), "x"),
            (source.replace('version = "', 'version = "v', 1), "x"),
            (source, "a</SCRIPT>"),
        ):
            with self.subTest(host_js=host_js), self.assertRaises(SystemExit):
                build.build(bad_source, host_js)


if __name__ == "__main__":
    unittest.main()
