import base64
import unittest
from unittest.mock import patch

from plugin_under_test import plugin

page_html = plugin.page_html
validate_file_payload = plugin.validate_file_payload


def export_payload(**changes):
    return {
        "fileName": "design.stl",
        "mediaType": "application/octet-stream",
        "size": 4,
        "base64": base64.b64encode(b"mesh").decode("ascii"),
        **changes,
    }


class FilePayloadTests(unittest.TestCase):
    def test_formats_orca_adds_as_objects(self):
        for ext in (".stl", ".step", ".obj"):
            with self.subTest(ext=ext):
                name = "design" + ext
                self.assertEqual(
                    validate_file_payload(export_payload(fileName=name.upper())),
                    ("DESIGN" + ext, ext, b"mesh"),
                )

    def test_rejects_unsupported_or_missing_extension(self):
        for name in ("design.zip", "design.amf", "design", "design.stl/"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                validate_file_payload(export_payload(fileName=name))

    def test_refuses_3mf_with_a_reason(self):
        for name in ("design.3mf", "Design.3MF", "dir/x.3mf"):
            with self.subTest(name=name), self.assertRaisesRegex(
                    ValueError, "^3MF opens as a project in OrcaSlicer; send STL instead$"):
                validate_file_payload(export_payload(fileName=name))

    def test_rejects_invalid_base64_and_size_mismatch(self):
        for value in ("!", "YQ==!!!!", "YWJjZGU=", None):
            with self.subTest(value=value), self.assertRaises(ValueError):
                validate_file_payload(export_payload(base64=value))

    @patch.object(plugin, "MAX_MODEL_BYTES", 4)
    def test_rejects_invalid_size_before_decoding(self):
        with patch.object(plugin.base64, "b64decode") as decode:
            for size in (0, -1, 5, True, 4.0, "4"):
                with self.subTest(size=size), self.assertRaises(ValueError):
                    validate_file_payload(export_payload(size=size))
            decode.assert_not_called()
        self.assertEqual(validate_file_payload(export_payload())[2], b"mesh")

    def test_sanitizes_name_and_keeps_extension(self):
        name, ext, _ = validate_file_payload(
            export_payload(fileName="../a\\b\x00\x7f" + "x" * 150 + ".STL")
        )
        # Directories go, control characters go, 80 characters at most with the extension.
        self.assertEqual(name, "b" + "x" * 75 + ".stl")
        self.assertEqual(ext, ".stl")
        self.assertEqual(validate_file_payload(export_payload(fileName=".stl"))[0], "layerling.stl")

    def test_page_inlines_host_module_and_config(self):
        html = page_html()
        self.assertIn("function createLayerlingHost", html)
        self.assertIn('accepts: ["stl", "step", "obj"]', html)
        self.assertIn("Connected — use Export → Send to OrcaSlicer", html)
