import importlib.util
import json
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

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_built_page_passes_offer_bytes_to_the_editor(self):
        harness = r'''
const assert = require('node:assert/strict');
const vm = require('node:vm');
const scripts = JSON.parse(require('node:fs').readFileSync(0, 'utf8'));
const context = vm.createContext({ assert, atob, setTimeout: () => 0, clearTimeout() {} });
vm.runInContext(`
  const posted = [], frameMessages = [], listeners = {};
  const frame = {postMessage: (...args) => frameMessages.push(args)};
  const frameElement = {contentWindow: frame, style: {}, addEventListener: (type, fn) => listeners[type] = fn};
  const elements = {app: frameElement};
  const document = {getElementById: id => elements[id] ??= {style: {}, textContent: ''}};
  // Both the page and the host module listen for messages.
  const onMessage = [];
  listeners.message = (event) => onMessage.forEach((fn) => fn(event));
  const window = {addEventListener: (type, fn) => type === 'message' ? onMessage.push(fn) : listeners[type] = fn};
  let receiveOrca;
  const orca = {postMessage: msg => posted.push(msg), onMessage: fn => receiveOrca = fn};
  function emit(type, extra = {}) {
    listeners.message({
      source: frame, origin: 'https://layerling.com',
      data: {type: 'layerling:' + type, version: 1, ...extra},
    });
  }
`, context);
for (const script of scripts) vm.runInContext(script, context);
// The checks run in a block: their consts stay local and cannot clash with the
// page's global names in this shared context (Node 22 throws on such a clash).
vm.runInContext(`{
  receiveOrca({type: 'init', source: 'web', canSend: true});
  emit('hello');
  emit('ready');
  assert.deepEqual(posted.at(-1), {action: 'editor_state', connected: true, offers: false, token: 'tok'});
  emit('ready', {offers: true});
  assert.deepEqual(posted.at(-1), {action: 'editor_state', connected: true, offers: true, token: 'tok'});
  const offer = {type: 'offer', fileName: 'Bracket.stl', mediaType: 'model/stl', base64: 'AP+A'};
  receiveOrca(offer);
  const [message, origin, transfer] = frameMessages.at(-1);
  assert.equal(message.type, 'layerling:offer');
  assert.equal(message.version, 1);
  assert.equal(message.fileName, offer.fileName);
  assert.equal(message.mediaType, offer.mediaType);
  assert.equal(message.size, 3);
  assert.deepEqual([...new Uint8Array(message.data)], [0, 255, 128]);
  assert.equal(transfer[0], message.data);
  assert.equal(origin, 'https://layerling.com');
  listeners.load();
  assert.deepEqual(posted.at(-1), {action: 'editor_state', connected: false, offers: false, token: 'tok'});
  assert.equal(frameMessages.at(-1)[0].type, 'layerling:host');
  const framesBefore = frameMessages.length;
  receiveOrca(offer);
  assert.equal(frameMessages.length, framesBefore);
  // What the frame says is only ever logged: it cannot pick the action the page signs.
  const before = posted.length;
  listeners.message({source: frame, origin: 'https://layerling.com',
    data: {type: 'layerling:x', version: 1, action: 'local_url', value: 'http://evil/', token: 'guess'}});
  assert.deepEqual(posted.slice(before).map(m => ({...m})), [{action: 'log', text: 'editor → layerling:x', token: 'tok'}]);
  for (const sentToFrame of frameMessages) assert.ok(!JSON.stringify(sentToFrame[0]).includes('tok"'));
}`, context);
'''
        proc = subprocess.run(["node", "-e", harness], input=json.dumps(scripts(self.built.page_html("tok"))),
                              capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_panel_copy_path_fallback(self):
        harness = r'''
const assert = require('node:assert/strict');
const vm = require('node:vm');
const script = require('node:fs').readFileSync(0, 'utf8');
const elements = new Map();
const sent = [];
const guideLink = {dataset: {urlKey: 'guide'}};
const storage = new Map();
let receive;
const context = vm.createContext({
  document: {
    getElementById: id => {
      if (!elements.has(id)) elements.set(id, {});
      return elements.get(id);
    },
    querySelectorAll: () => [guideLink],
  },
  localStorage: {getItem: key => storage.get(key), setItem: (key, value) => storage.set(key, value)},
  orca: {onMessage: fn => { receive = fn; }, postMessage: data => sent.push(data)},
});
vm.runInContext(script, context);
const copy = vm.runInContext('copyFullPath', context);
const guide = elements.get('quick-guide');
assert.equal(guide.open, false);
guide.open = true;
guide.ontoggle();
assert.equal(storage.get('layerling.quickGuideOpen'), 'true');
guideLink.onclick();
assert.deepEqual({...sent.at(-1)}, {action: 'open_url', key: 'guide'});
receive({type: 'link-fallback', url: 'https://layerling.com/guide'});
assert.equal(elements.get('link-fallback').hidden, false);
assert.equal(elements.get('link-url').value, 'https://layerling.com/guide');
(async () => {
  const events = [];
  const path = '/home/user/Downloads/part.stl';
  const field = {value: path, hidden: true, focus: () => events.push('focus'),
    select: () => events.push('select')};
  const clipboard = {writeText: async value => events.push(value)};
  const execCopy = () => { events.push('copy'); return true; };

  assert.equal(await copy(field, clipboard, execCopy), true);
  assert.deepEqual(events.splice(0), [path]);
  assert.equal(await copy(field, undefined, execCopy), true);
  assert.deepEqual(events.splice(0), ['focus', 'select', 'copy']);
  assert.equal(field.hidden, false);

  const rejected = {writeText: async () => { throw Error('Clipboard unavailable'); }};
  assert.equal(await copy(field, rejected, () => false), false);
  assert.deepEqual(events.splice(0), ['focus', 'select']);
  assert.equal(await copy(field, rejected, () => { throw Error('Copy unavailable'); }), false);
  assert.deepEqual(events, ['focus', 'select']);
})().catch(error => { console.error(error); process.exitCode = 1; });
'''
        panel_script, = scripts(self.built.PANEL_HTML)
        proc = subprocess.run(["node", "-e", harness], input=panel_script, capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)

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
