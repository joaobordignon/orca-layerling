import os
import struct
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np

from plugin_under_test import PATH, load, plugin


CUBE_VERTICES = np.array([
    [0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0],
    [0, 0, 1], [1, 0, 1], [1, 1, 1], [0, 1, 1],
])
CUBE_FACES = np.array([
    [0, 2, 1], [0, 3, 2], [0, 1, 5], [0, 5, 4],
    [1, 2, 6], [1, 6, 5], [2, 3, 7], [2, 7, 6],
    [3, 0, 4], [3, 4, 7], [4, 5, 6], [4, 6, 7],
])


class Volume:
    def __init__(self, kind, matrix=None, indexed=False):
        self.kind = kind
        self.transform = np.eye(4) if matrix is None else matrix
        self.indexed = indexed

    def is_model_part(self):
        return self.kind == "ModelPart"

    def matrix(self):
        return self.transform

    def mesh(self):
        if not self.is_model_part():
            raise AssertionError(f"Read excluded {self.kind} mesh")
        mesh = SimpleNamespace(triangle_count=lambda: len(CUBE_FACES))
        if self.indexed:
            mesh.vertex_count = lambda: len(CUBE_VERTICES)
            mesh.vertex = lambda index: tuple(CUBE_VERTICES[index])
            mesh.triangle = lambda index: tuple(CUBE_FACES[index])
        else:
            mesh.vertices = lambda: CUBE_VERTICES
            mesh.triangles = lambda: CUBE_FACES
        return mesh


class MeshTests(unittest.TestCase):
    def test_binary_stl_with_transformed_cube(self):
        volume = Volume("ModelPart", np.array([
            [2, 0, 0, 4], [0, 3, 0, 5], [0, 0, 4, 6], [0, 0, 0, 1],
        ]))
        instance = SimpleNamespace(matrix=lambda: np.array([
            [0, -1, 0, 10], [1, 0, 0, 20], [0, 0, 1, 30], [0, 0, 0, 1],
        ]))
        obj = SimpleNamespace(volumes=lambda: [volume], instances=lambda: [instance])
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "cube.stl"
            plugin.write_binary_stl(path, list(plugin.object_stl_meshes(obj)))
            data = path.read_bytes()

        self.assertEqual(data[:80], b"layerling".ljust(80, b"\0"))
        self.assertEqual(struct.unpack_from("<I", data, 80), (12,))
        self.assertEqual(len(data), 84 + 12 * 50)
        records = list(struct.iter_unpack("<12fH", data[84:]))
        self.assertTrue(all(record[-1] == 0 for record in records))
        points = np.array([record[3:12] for record in records]).reshape(-1, 3)
        np.testing.assert_array_equal(points.min(axis=0), [2, 24, 36])
        np.testing.assert_array_equal(points.max(axis=0), [5, 26, 40])
        np.testing.assert_array_equal(records[0][:3], [0, 0, -1])

    def test_only_model_parts_export_for_each_instance(self):
        volumes = [Volume("ModelPart", indexed=True), Volume("ParameterModifier"),
                   Volume("NegativeVolume"), Volume("SupportBlocker"), Volume("SupportEnforcer")]
        instances = [SimpleNamespace(matrix=lambda: np.eye(4)) for _ in range(2)]
        obj = SimpleNamespace(volumes=lambda: volumes, instances=lambda: instances)
        meshes = list(plugin.object_stl_meshes(obj))
        self.assertEqual(len(meshes), 2)
        for vertices, faces in meshes:
            np.testing.assert_array_equal(vertices, CUBE_VERTICES)
            np.testing.assert_array_equal(faces, CUBE_FACES)


class PanelTests(unittest.TestCase):
    def test_downloads_names_are_unique_and_excluded_from_watcher(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "Bracket.stl"
            source.write_bytes(b"outbox data")
            downloads = root / "Downloads"
            downloads.mkdir()
            existing = downloads / source.name
            existing.write_bytes(b"previous data")
            second = plugin.copy_panel_download(source, downloads)
            third = plugin.copy_panel_download(source, downloads)
            self.assertEqual(second.name, "Bracket (2).stl")
            self.assertEqual(third.name, "Bracket (3).stl")
            self.assertEqual(second.read_bytes(), b"outbox data")
            self.assertEqual(existing.read_bytes(), b"previous data")
            self.assertTrue(plugin.is_panel_download(third, third.stat().st_mtime))
            self.assertEqual(plugin.newest_export(downloads), existing)

    def test_html_has_both_sections(self):
        self.assertIn("<h2>From layerling</h2>", plugin.PANEL_HTML)
        self.assertIn("<h2>Send to layerling</h2>", plugin.PANEL_HTML)
        self.assertIn("Whole plate", plugin.PANEL_HTML)
        self.assertIn("changed in layerling", plugin.PANEL_HTML)

    def test_panel_refresh_and_native_export(self):
        with tempfile.TemporaryDirectory() as tmp:
            storage = Path(tmp)
            source = storage / "designs" / "Bracket.stl"
            source.parent.mkdir()
            source.touch()
            objects = [
                SimpleNamespace(id=1, input_file=str(source), name="Bracket"),
                SimpleNamespace(id=2, input_file="", name="Other"),
            ]
            messages = []
            dock = SimpleNamespace(post=messages.append)

            def export_3mf_copy(path):
                Path(path).write_bytes(b"project")

            orca = SimpleNamespace(
                base=object, plugin=lambda cls: cls,
                pages=SimpleNamespace(PagesPluginCapabilityBase=object),
                script=SimpleNamespace(ScriptPluginCapabilityBase=object),
                host=SimpleNamespace(
                    model=lambda: SimpleNamespace(objects=lambda: objects),
                    plater=lambda: SimpleNamespace(export_3mf_copy=export_3mf_copy),
                    ui=SimpleNamespace(create_dock_panel=lambda **kwargs: dock),
                ),
            )
            with patch.dict("sys.modules", {"orca": orca}):
                module = load(PATH, "layerling_panel_under_test")
            with patch.object(module, "storage_dir", return_value=storage), \
                 patch.object(module, "downloads_dir", return_value=storage / "Downloads"):
                panel = module.LayerlingPanel()
                panel.on_load()
                panel.on_message({"type": "refresh"})
                self.assertEqual(messages[-1]["designs"], [{"name": "Bracket", "changed": False}])
                self.assertEqual(messages[-1]["objects"], [{"id": "2", "name": "Other"}])
                newer = source.stat().st_mtime + 2
                os.utime(source, (newer, newer))
                panel.on_lifecycle_event("ObjectChanged", None)
                self.assertEqual(messages[-1], {"type": "changed"})
                panel.on_message({"type": "refresh"})
                self.assertEqual(messages[-1]["designs"], [{"name": "Bracket", "changed": True}])
                panel.on_message({"type": "export", "id": ""})
                self.assertEqual((storage / "Downloads" / "Whole plate.3mf").read_bytes(), b"project")
                self.assertIn("Saved to Downloads/Whole plate.3mf", messages[-1]["message"])
                panel.on_close()
                panel.on_message({"type": "refresh"})
                self.assertEqual(messages[-1]["type"], "status")
