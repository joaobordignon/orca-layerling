"""The shell mode: the toolbar runs in a sandboxed frame of layerling's orca-shell.html."""
import io
import json
import re
import shutil
import subprocess
import sys
import unittest
from contextlib import redirect_stderr

import test_roundtrip as rt
from plugin_under_test import plugin


@unittest.skipUnless(sys.platform.startswith("linux"), "sending is Linux-only")
class ShellTokenTests(unittest.TestCase):
    def setUp(self):
        rt.PageCapabilityTests.setUp(self)
        self.saved_to = []
        self.page.save_config = self.saved_to.append
        self.receive = type(self.page).on_message.__get__(self.page)

    tearDown = rt.PageCapabilityTests.tearDown

    def shell(self, **message):
        with redirect_stderr(io.StringIO()):
            self.receive({**message, "token": self.page._shell_token})

    def own_page(self, **message):
        with redirect_stderr(io.StringIO()):
            self.receive({**message, "token": self.page._token})

    def test_the_two_tokens_differ_and_each_load_renews_them(self):
        old = (self.page._token, self.page._shell_token)
        self.assertNotEqual(*old)
        html = self.page.get_ui()
        self.assertNotIn(self.page._shell_token, html)
        self.assertNotIn(old[1], (self.page._token, self.page._shell_token))

    def test_shell_cannot_change_settings_or_start_layerling(self):
        for message in ({"action": "source", "value": "web"},
                        {"action": "local_url", "value": "http://elsewhere/"},
                        {"action": "auto", "value": True},
                        {"action": "start_layerling"},
                        {"action": "stay"}):
            self.shell(**message)
        self.assertEqual(self.saved_to, [])
        self.assertEqual(self.page.messages, [])

    def test_shell_gets_the_toolbar_without_any_token(self):
        self.shell(action="shell_ready")
        (message,) = self.page.messages
        self.assertEqual(message["type"], "shell_toolbar")
        self.assertIn("const SHELLED = true;", message["html"])
        for token in (self.page._token, self.page._shell_token):
            self.assertNotIn(token, message["html"])

    def test_a_source_saved_later_does_not_move_the_loaded_shell_page(self):
        self.own_page(action="ready")
        loaded = self.page.messages[-1]
        url = loaded["sources"][loaded["source"]]
        self.page.get_config = lambda: '{"source": "local", "local_url": "http://127.0.0.1:47999/"}'
        self.shell(action="shell_ready")
        self.assertEqual(self.page.messages[-1]["url"], url)
        self.shell(action="ready")
        self.assertEqual(self.page.messages[-1]["sources"], {loaded["source"]: url})

    def test_only_the_own_page_learns_the_shell_token(self):
        self.own_page(action="ready")
        self.assertEqual(self.page.messages[-1]["shellToken"], self.page._shell_token)
        self.shell(action="ready")
        init = self.page.messages[-1]
        self.assertNotIn("shellToken", init)
        self.assertFalse(init["hasApp"])
        self.assertEqual(list(init["sources"]), [init["source"]])

    def test_only_the_own_page_is_asked_for_shell_ready(self):
        self.own_page(action="shell_ready")
        self.assertEqual(self.page.messages, [])

    def test_shell_copies_only_what_this_page_sent(self):
        asked = []
        self.page._add_copy = asked.append
        self.shell(action="add_copy", name="Earlier.stl")
        self.assertEqual(asked, [])
        self.page._sent_names.add("Now.stl")
        self.shell(action="add_copy", name="Now.stl")
        self.assertEqual(asked, ["Now.stl"])
        self.page.get_ui()
        self.shell(action="add_copy", name="Now.stl")
        self.assertEqual(asked, ["Now.stl"])

    def test_what_waited_goes_only_to_a_page_that_stays(self):
        waiting = {"type": "sent", "ok": True, "name": "a.stl"}
        self.page._on_top = False
        with redirect_stderr(io.StringIO()):
            self.page.post_message(waiting)
        self.own_page(action="ready")  # it may still move to the shell
        self.assertEqual([m["type"] for m in self.page.messages], ["init"])
        self.own_page(action="bye")
        self.shell(action="shell_ready")  # the toolbar is not listening yet
        self.assertNotIn(waiting, self.page.messages)
        self.shell(action="ready")
        self.assertEqual(self.page.messages[-1], waiting)

    def test_a_staying_page_gets_what_waited(self):
        waiting = {"type": "sent", "ok": True, "name": "a.stl"}
        self.page._on_top = False
        with redirect_stderr(io.StringIO()):
            self.page.post_message(waiting)
        self.own_page(action="ready")
        self.own_page(action="stay")
        self.assertEqual(self.page.messages[-1], waiting)

    def test_panel_settings_are_validated(self):
        with redirect_stderr(io.StringIO()):
            self.page.change_settings({"source": "elsewhere", "local_url": "file:///etc/passwd", "auto": "yes"})
        self.assertEqual(self.saved_to, [])
        self.page.change_settings({"source": "local", "local_url": "http://box:1/", "auto": True})
        written = {}
        for text in self.saved_to:
            written.update(json.loads(text))
        self.assertEqual(written, {"source": "local", "local_url": "http://box:1/", "auto": True})


# Runs the toolbar script as it runs in the shell's sandboxed frame: no orca, no
# editor frame of its own, only messages to and from the parent.
HARNESS = r"""
const script = require('fs').readFileSync(0, 'utf8');
const outbox = [], listeners = [], elements = {};
const element = () => ({ style: {}, dataset: {}, classList: { add() {} }, setAttribute() {}, addEventListener() {},
  replaceChildren() {}, getBoundingClientRect: () => ({ bottom: 0 }), checkValidity: () => true,
  hidden: false, textContent: '', value: '', offsetHeight: 40 });
const parent = { postMessage: (m) => outbox.push(m) };
global.parent = parent;
global.window = { addEventListener: (type, fn) => { if (type === 'message') listeners.push(fn); } };
global.document = { getElementById: (id) => (elements[id] ||= element()), createElement: element,
  documentElement: element(), body: element() };
global.ResizeObserver = global.MutationObserver = class { observe() {} };
global.requestAnimationFrame = (fn) => fn();
global.location = { replace() { throw new Error('the shelled toolbar must not navigate'); } };
global.fetch = async () => ({});
global.module = undefined;  // node -e has one; the host module must use globalThis, as in a page
(0, eval)(script);
const fromShell = (data) => listeners.forEach((fn) => fn({ source: parent, data }));
const editor = (data) => fromShell({ k: 'from-editor', origin: 'http://s', data });
(async () => {
  fromShell({ k: 'plugin', message: { type: 'init', canSend: true, source: 'web', sources: { web: 'http://s/', local: 'http://s/' } } });
  await new Promise((resolve) => setTimeout(resolve, 10));
  editor({ type: 'layerling:hello', version: 1 });
  editor({ type: 'layerling:ready', version: 1, offers: true });
  editor({ type: 'layerling:file', version: 1, fileName: 'a.stl', mediaType: 'model/stl', size: 3,
           data: new Uint8Array([1, 2, 3]).buffer });
  fromShell({ k: 'plugin', message: { type: 'offer', fileName: 'p.3mf', mediaType: 'model/3mf', base64: 'AQID' } });
  console.log(JSON.stringify(outbox, (key, value) => value instanceof ArrayBuffer ? value.byteLength : value));
  process.exit(0);
})();
"""


@unittest.skipUnless(shutil.which("node"), "needs node")
class ShelledToolbarTests(unittest.TestCase):
    def test_relays_between_editor_and_plugin_through_the_shell(self):
        script = "\n".join(re.findall(r"<script>(.*?)</script>", plugin.page_html(shelled=True), re.S))
        run = subprocess.run(["node", "-e", HARNESS], input=script, capture_output=True, text=True, timeout=30)
        self.assertEqual(run.returncode, 0, run.stderr)
        sent = json.loads(run.stdout.splitlines()[-1])
        to_plugin = [m["message"] for m in sent if m["k"] == "orca"]
        self.assertEqual(to_plugin[0]["action"], "ready")
        (file,) = [m for m in to_plugin if m["action"] == "file"]
        self.assertEqual((file["fileName"], file["size"], file["base64"]), ("a.stl", 3, "AQID"))
        self.assertIn({"k": "load"}, sent)
        to_editor = [m["data"] for m in sent if m["k"] == "editor"]
        self.assertEqual([m["type"] for m in to_editor], ["layerling:host", "layerling:offer"])
        self.assertEqual(to_editor[1]["data"], 3)


if __name__ == "__main__":
    unittest.main()
