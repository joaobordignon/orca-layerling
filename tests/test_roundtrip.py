"""Round trip: one file per design, the fixed send command, re-send detection."""

import base64
import os
import stat
import subprocess
import sys
import tempfile
import threading
import types
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from plugin_under_test import PATH, load, plugin


class DesignPathTests(unittest.TestCase):
    def test_sanitising(self):
        cases = {
            "Bracket.stl": "Bracket.stl",
            "Bracket.STL": "Bracket.stl",
            "part.STP": "part.step",
            "part.stp": "part.step",
            "../../etc/passwd.stl": "passwd.stl",
            "C:\\Users\\me\\Desktop\\lid.3mf": "lid.3mf",
            "...hidden.stl": "hidden.stl",
            " . spaced .stl": "spaced.stl",
            "tab\tnew\nline\x00\x7f\u200b.stl": "tabnewline.stl",
            "Größe Äpfel 螺丝.3mf": "Größe Äpfel 螺丝.3mf",
            'a<b>c:d"e|f?g*h.stl': "a_b_c_d_e_f_g_h.stl",
            ".stl": "layerling.stl",
            "": "layerling",
            "noext": "noext",
        }
        for given, expected in cases.items():
            with self.subTest(given=given):
                self.assertEqual(plugin.safe_design_name(given), expected)

    def test_length_keeps_extension(self):
        name = plugin.safe_design_name("y" * 200 + ".3MF")
        self.assertEqual(len(name), plugin.DESIGN_NAME_MAX)
        self.assertTrue(name.endswith(".3mf"))
        long_unicode = plugin.safe_design_name("ü" * 200 + ".stl")
        self.assertEqual(long_unicode, "ü" * 76 + ".stl")

    def test_same_name_same_path(self):
        storage = Path("/data/layerling")
        self.assertEqual(plugin.designs_dir(storage), storage / "designs")
        a = plugin.design_path(storage, "dir/Bracket.STL")
        b = plugin.design_path(str(storage), "Bracket.stl")
        self.assertEqual(a, b)
        self.assertEqual(a, storage / "designs" / "Bracket.stl")
        self.assertEqual(plugin.safe_design_name(a.name), a.name)  # stable when applied again

    def test_export_design_name_checks_extension_only(self):
        self.assertEqual(plugin.export_design_name({"fileName": "x/Bracket.STL"}), "Bracket.stl")
        self.assertEqual(plugin.export_design_name({"fileName": "Part.STP"}), "Part.step")
        self.assertEqual(plugin.export_design_name({"fileName": "Part.obj"}), "Part.obj")
        for bad in ("a.zip", "a", None):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                plugin.export_design_name({"fileName": bad})
        with self.assertRaisesRegex(ValueError, "3MF opens as a project"):
            plugin.export_design_name({"fileName": "Cube.3mf"})

    def test_ensure_designs_dir(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = plugin.ensure_designs_dir(Path(tmp))
            self.assertTrue(folder.is_dir())
            self.assertEqual(plugin.ensure_designs_dir(Path(tmp)), folder)


def fake_model(*files):
    return SimpleNamespace(objects=lambda: [SimpleNamespace(name=Path(f).name if f else "Cube", input_file=f)
                                            for f in files])


class PlateTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.storage = Path(self.tmp.name)
        self.designs = plugin.ensure_designs_dir(self.storage)
        (self.designs / "Bracket.stl").write_bytes(b"solid")

    def tearDown(self):
        self.tmp.cleanup()

    def test_layerling_objects(self):
        bracket = str(self.designs / "Bracket.stl")
        via_link = self.storage / "link"
        os.symlink(self.designs, via_link)
        model = fake_model("", "/home/me/Benchy.stl", bracket, str(via_link / "Bracket.stl"),
                           str(self.designs / "gone.stl"), str(self.designs / "sub" / "x.stl"))
        found = plugin.layerling_objects(model, self.storage)
        real = os.path.realpath(bracket)
        self.assertEqual([(o["object_index"], o["file"]) for o in found],
                         [(2, real), (3, real), (4, os.path.realpath(self.designs / "gone.stl"))])
        self.assertEqual(found[0]["name"], "Bracket.stl")
        self.assertEqual(found[0]["mtime"], os.stat(bracket).st_mtime)
        self.assertIsNone(found[2]["mtime"])

    def test_is_on_plate(self):
        path = plugin.design_path(self.storage, "Bracket.stl")
        self.assertFalse(plugin.is_on_plate(fake_model("/home/me/Bracket.stl"), self.storage, path))
        self.assertTrue(plugin.is_on_plate(fake_model("/x.stl", str(path)), self.storage, path))
        self.assertFalse(plugin.is_on_plate(fake_model(str(path)), self.storage,
                                            plugin.design_path(self.storage, "Other.stl")))


class SendScriptTests(unittest.TestCase):
    """The D-Bus helper reads the file from send_path.txt; busctl/dbus-send are faked."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.storage = root / "storage with space"
        self.storage.mkdir()
        self.script = self.storage / "send_to_orca.sh"
        self.script.write_text(plugin.SEND_SCRIPT, encoding="utf-8")
        bin_dir = root / "bin"
        bin_dir.mkdir()
        self.calls = root / "calls.txt"
        fakes = {
            "busctl": "#!/bin/sh\nprintf '%s\\n' 'org.freedesktop.DBus 1 x' "
                      "'com.orcaslicer.OrcaSlicer.InstanceCheck.abc123 4242 orca-slicer'\n",
            "dbus-send": f"#!/bin/sh\nfor a in \"$@\"; do printf '%s\\n' \"$a\"; done > '{self.calls}'\n",
        }
        for name, body in fakes.items():
            path = bin_dir / name
            path.write_text(body)
            path.chmod(path.stat().st_mode | stat.S_IEXEC)
        self.env = {**os.environ, "PATH": f"{bin_dir}:{os.environ.get('PATH', '/usr/bin:/bin')}"}

    def tearDown(self):
        self.tmp.cleanup()

    def run_script(self):
        return subprocess.run(["/bin/sh", str(self.script), "/usr/bin/orca-slicer"],
                              capture_output=True, text=True, env=self.env, timeout=10)

    def test_sends_the_file_named_in_send_path(self):
        model = self.storage / "designs" / 'Brä"cket.stl'
        model.parent.mkdir()
        model.write_bytes(b"solid")
        (self.storage / "send_path.txt").write_text(f"{model}\n", encoding="utf-8")
        proc = self.run_script()
        self.assertEqual(proc.returncode, 0, proc.stderr)
        args = self.calls.read_text().splitlines()
        name = "com.orcaslicer.OrcaSlicer.InstanceCheck.abc123"
        self.assertEqual(args, [
            "--session", "--type=method_call", f"--dest={name}", "/" + name.replace(".", "/"),
            f"{name}.AnotherInstance",
            'string:"/usr/bin/orca-slicer";"' + str(model).replace('"', '\\"') + '"',
        ])

    def test_refuses_without_a_file(self):
        self.assertEqual(self.run_script().returncode, 2)  # no send_path.txt
        (self.storage / "send_path.txt").write_text(str(self.storage / "missing.stl") + "\n")
        self.assertEqual(self.run_script().returncode, 2)
        self.assertFalse(self.calls.exists())

    def test_hand_to_orca_writes_send_path_then_runs_the_fixed_command(self):
        target = self.storage / "designs" / "a.stl"
        target.parent.mkdir()
        target.write_bytes(b"x")
        saved = list(plugin._storage)
        plugin._storage[:] = [self.storage]
        try:
            with patch.object(plugin.subprocess, "run",
                              return_value=SimpleNamespace(returncode=0, stdout="", stderr="")) as run:
                self.assertEqual(plugin.hand_to_orca(target), (True, "D-Bus"))
            self.assertEqual(run.call_args.args[0], plugin.send_command())
            self.assertEqual((self.storage / "send_path.txt").read_text(), os.path.realpath(target) + "\n")
        finally:
            plugin._storage[:] = saved


class TextTests(unittest.TestCase):
    def test_sent_texts(self):
        self.assertEqual(plugin.sent_text("Bracket.stl", True),
                         "Updated Bracket.stl — in Prepare, right-click it → More → Reload from disk")
        self.assertEqual(plugin.sent_text("Bracket.stl", False),
                         "On the plate: Bracket.stl — open the Prepare tab")

    def test_page(self):
        html = plugin.page_html()
        self.assertIn('<button id="addcopy" hidden', html)
        self.assertIn(">Add another copy</button>", html)
        self.assertIn("action: 'add_copy', name:", html)
        self.assertIn("action: 'send_download', ref: msg.ref", html)
        self.assertIn("status(msg.text, 'ok')", html)
        self.assertIn('<div id="toast" role="status" aria-live="polite" hidden>', html)
        self.assertIn('<button id="toast-close" title="Close" aria-label="Close">×</button>', html)
        self.assertIn("const TOAST_MS = 8000;", html)
        self.assertIn("toast(msg.text, msg.updated ? 'updated' : 'added');", html)
        self.assertIn("toast(`Not sent: ${msg.error}`, 'failed');", html)
        for kind, colour in (("added", "#1e8e3e"), ("updated", "#1a73e8"), ("failed", "#d93025")):
            self.assertIn(f"#toast.{kind} {{ background: {colour}; }}", html)

    def test_notify_texts(self):
        self.assertEqual(plugin.notify_text("TestCube.stl", True),
                         "TestCube.stl changed in layerling — right-click it → More → Reload from disk")
        self.assertEqual(plugin.notify_text("TestCube.stl", False), "TestCube.stl from layerling is on the plate")

    def test_reload_wording_everywhere(self):
        for text in (plugin.sent_text("A.stl", True), plugin.notify_text("A.stl", True)):
            self.assertIn("right-click it → More → Reload from disk", text)
        source = PATH.read_text(encoding="utf-8")
        self.assertNotIn("right-click it → Reload from disk", source)
        self.assertNotIn("right-click → Reload from disk", source)
        self.assertIn("then here right-click it → More → Reload from disk", source)

    def test_notification_level(self):
        both = SimpleNamespace(ImportantNotificationLevel="important", RegularNotificationLevel="regular")
        self.assertEqual(plugin.notification_level(SimpleNamespace(NotificationLevel=both)), "important")
        regular = SimpleNamespace(RegularNotificationLevel="regular")
        self.assertEqual(plugin.notification_level(SimpleNamespace(NotificationLevel=regular)), "regular")
        # export_values() also puts the values on orca.host.ui itself.
        self.assertEqual(plugin.notification_level(SimpleNamespace(ImportantNotificationLevel="flat")), "flat")
        self.assertEqual(plugin.notification_level(
            SimpleNamespace(NotificationLevel=regular, ImportantNotificationLevel="flat-important")), "flat-important")
        self.assertIsNone(plugin.notification_level(SimpleNamespace()))
        self.assertIsNone(plugin.notification_level(None))

    def test_notify(self):
        pushed = []
        levels = SimpleNamespace(ImportantNotificationLevel="important", RegularNotificationLevel="regular")
        ui = SimpleNamespace(NotificationLevel=levels, push_notification=lambda *a: pushed.append(a))
        with patch.object(plugin, "orca", SimpleNamespace(host=SimpleNamespace(ui=ui))):
            self.assertEqual(plugin.notify("hello"), "")
        self.assertEqual(pushed, [("important", "hello")])
        for orca, why in ((None, "no orca.host.ui.push_notification"),
                          (SimpleNamespace(host=SimpleNamespace(ui=SimpleNamespace())), "no orca.host.ui.push_notification"),
                          (SimpleNamespace(host=SimpleNamespace(ui=SimpleNamespace(push_notification=print))),
                           "no NotificationLevel")):
            with self.subTest(orca=orca), patch.object(plugin, "orca", orca):
                self.assertIn(why, plugin.notify("x"))

        def boom(*a):
            raise RuntimeError("OrcaSlicer is closing")
        ui = SimpleNamespace(NotificationLevel=levels, push_notification=boom)
        with patch.object(plugin, "orca", SimpleNamespace(host=SimpleNamespace(ui=ui))), \
             patch("sys.stderr"):
            self.assertEqual(plugin.notify("x"), "RuntimeError: OrcaSlicer is closing")


class FakeOrca(types.ModuleType):
    """Just enough of OrcaSlicer's `orca` module to load the page capability."""

    def __init__(self, storage: Path):
        super().__init__("orca")
        self.ui_thread = threading.main_thread()
        self.model_reads = []
        self.objects = []
        self.pushed = []
        self.registered = []
        orca = self

        class Base:
            pass

        class Page:
            def __init__(self):
                self.messages = []
                self.event = threading.Event()

            def post_message(self, msg):
                self.messages.append(msg)
                self.event.set()

            def get_config(self):
                return "{}"

            def save_config(self, text):
                pass

        def model():
            orca.model_reads.append(threading.current_thread())
            return SimpleNamespace(objects=lambda: list(orca.objects))

        self.base = Base
        self.pages = SimpleNamespace(PagesPluginCapabilityBase=Page)
        self.script = SimpleNamespace(ScriptPluginCapabilityBase=Base)
        self.plugin = lambda cls: cls
        self.request_permissions = lambda **kw: None
        self.register_capability = self.registered.append
        self.host = SimpleNamespace(
            model=model,
            plugin=SimpleNamespace(storage=lambda: str(storage)),
            ui=SimpleNamespace(NotificationLevel=SimpleNamespace(RegularNotificationLevel="regular",
                                                                 ImportantNotificationLevel="important"),
                               push_notification=lambda level, text: orca.pushed.append((level, text))),
        )


def as_own_page(page):
    """Send like the plugin's own page: it is on top and adds its token."""
    page.get_ui()
    page._on_top = True
    receive = page.on_message
    page.on_message = lambda msg: receive({**msg, "token": page._token})


@unittest.skipUnless(sys.platform.startswith("linux"), "sending is Linux-only")
class PageCapabilityTests(unittest.TestCase):
    """on_message reads the plate on the UI thread, then hands over or updates."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.storage = Path(self.tmp.name)
        self.orca = FakeOrca(self.storage)
        with patch.dict(sys.modules, {"orca": self.orca}):
            self.mod = load(PATH, "layerling_with_fake_orca")
        self.mod.LayerlingPlugin().register_capabilities()
        self.assertTrue((self.storage / "designs").is_dir())
        self.assertTrue((self.storage / "send_to_orca.sh").is_file())
        self.handed = []
        self.mod.hand_to_orca = lambda path: (self.handed.append(Path(path)), (True, "D-Bus"))[1]
        self.mod.LayerlingPage._start_watcher = lambda page: None
        self.page = self.mod.LayerlingPage()
        self.page._delivery_lock = threading.Lock()
        as_own_page(self.page)

    def tearDown(self):
        self.tmp.cleanup()

    def send(self, msg):
        self.page.event.clear()
        self.page.on_message(msg)
        self.assertTrue(self.page.event.wait(5), "no answer from the plugin")
        return self.page.messages[-1]

    def export(self, data=b"solid a", name="Bracket.stl"):
        return {"action": "file", "fileName": name, "mediaType": "model/stl", "size": len(data),
                "base64": base64.b64encode(data).decode()}

    def test_first_send_hands_over_then_resend_updates(self):
        design = self.storage / "designs" / "Bracket.stl"
        msg = self.send(self.export(b"v1"))
        self.assertEqual((msg["ok"], msg["updated"], msg["name"]), (True, False, "Bracket.stl"))
        self.assertEqual(msg["text"], "On the plate: Bracket.stl — open the Prepare tab")
        self.assertEqual(self.handed, [design])
        self.assertEqual(design.read_bytes(), b"v1")
        self.assertEqual(self.orca.model_reads, [self.orca.ui_thread])

        # Orca loaded it: the object's input_file is the design file.
        self.orca.objects = [SimpleNamespace(name="Bracket", input_file=str(design))]
        msg = self.send(self.export(b"v2"))
        self.assertEqual((msg["ok"], msg["updated"]), (True, True))
        self.assertEqual(msg["text"], "Updated Bracket.stl — in Prepare, right-click it → More → Reload from disk")
        self.assertEqual(self.handed, [design])  # no second copy
        self.assertEqual(design.read_bytes(), b"v2")
        self.assertEqual(self.orca.pushed, [
            ("important", "Bracket.stl from layerling is on the plate"),
            ("important", "Bracket.stl changed in layerling — right-click it → More → Reload from disk"),
        ])
        self.assertTrue(all(t is self.orca.ui_thread for t in self.orca.model_reads))

        msg = self.send({"action": "add_copy", "name": "Bracket.stl"})
        self.assertEqual((msg["ok"], msg["updated"]), (True, False))
        self.assertEqual(self.handed, [design, design])
        self.assertEqual(design.read_bytes(), b"v2")

    def test_notification_error_goes_to_the_page_log(self):
        def boom(level, text):
            raise RuntimeError("OrcaSlicer is closing")
        self.orca.host.ui.push_notification = boom
        with patch("sys.stderr"):
            msg = self.send(self.export(b"v1"))
        self.assertTrue(msg["ok"])
        self.assertIn({"type": "log", "text": "OrcaSlicer notification not shown: RuntimeError: OrcaSlicer is closing"},
                      self.page.messages)

    def test_bad_resend_keeps_the_file_on_the_plate(self):
        design = self.storage / "designs" / "Bracket.stl"
        self.send(self.export(b"good"))
        bad = {**self.export(b"evil"), "size": 3}
        msg = self.send(bad)
        self.assertFalse(msg["ok"])
        self.assertEqual(design.read_bytes(), b"good")

    def test_add_copy_only_for_staged_designs(self):
        msg = self.send({"action": "add_copy", "name": "Nope.stl"})
        self.assertFalse(msg["ok"])
        self.page.messages.clear()
        for name in ("../x.stl", None, 3):
            self.page.on_message({"action": "add_copy", "name": name})
        self.assertEqual(self.page.messages, [])
        self.assertEqual(self.handed, [])

    def test_downloads_fallback_copies_into_designs(self):
        download = self.storage / "dl" / "Lid.STP"
        download.parent.mkdir()
        download.write_bytes(b"step data")
        self.page.on_message({"action": "send_download", "ref": "r1"})
        self.assertEqual(self.page.messages, [])  # not announced by the watcher
        self.page._announced = ("r1", str(download))
        self.page.on_message({"action": "send_download", "ref": "other", "path": str(download)})
        self.assertEqual(self.page.messages, [])
        msg = self.send({"action": "send_download", "ref": "r1"})
        self.assertEqual((msg["ok"], msg["updated"], msg["name"]), (True, False, "Lid.step"))
        self.assertEqual((self.storage / "designs" / "Lid.step").read_bytes(), b"step data")
        self.page.messages.clear()
        self.page.on_message({"action": "send_download", "ref": "r1"})  # only once
        self.assertEqual(self.page.messages, [])


if __name__ == "__main__":
    unittest.main()
