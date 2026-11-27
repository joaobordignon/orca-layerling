const { test } = require('node:test');
const assert = require('node:assert/strict');
const { createLayerlingHost, decodeOfferBase64 } = require('../layerling_host.js');

const editorOrigin = 'http://127.0.0.1:3000';

function setup() {
  const replies = [];
  const files = [];
  const ready = [];
  const listeners = new Set();
  const window = {
    addEventListener(type, fn) {
      assert.equal(type, 'message');
      listeners.add(fn);
    },
    removeEventListener(type, fn) {
      assert.equal(type, 'message');
      listeners.delete(fn);
    },
  };
  const frame = { postMessage: (...args) => replies.push(args) };
  const host = createLayerlingHost({
    window, iframe: { contentWindow: frame }, name: 'OrcaSlicer',
    accepts: ['stl', '3mf'], maxBytes: 4,
    onReady: () => ready.push(true), onFile: (file) => files.push(file),
  });
  function emit(type, fields = {}, event = {}) {
    for (const listener of listeners) {
      listener({
        source: frame, origin: editorOrigin,
        data: { type: 'layerling:' + type, version: 1, ...fields }, ...event,
      });
    }
  }
  return { host, emit, replies, ready, files };
}

test('introduces itself after a v1 hello from the iframe and connects on ready', () => {
  const { emit, replies, ready } = setup();
  emit('hello', {}, { source: {} });
  emit('hello', { version: 2 });
  emit('hello', {}, { data: Object.assign([], { type: 'layerling:hello', version: 1 }) });
  emit('ready');
  assert.deepEqual(replies, []);
  assert.deepEqual(ready, []);

  emit('hello');
  assert.deepEqual(replies, [[{
    type: 'layerling:host', version: 1, name: 'OrcaSlicer', accepts: ['stl', '3mf'],
  }, editorOrigin]]);
  emit('ready', {}, { origin: 'https://other.example' });
  assert.deepEqual(ready, []);
  emit('ready');
  assert.deepEqual(ready, [true]);
});

test('accepts only valid files from the connected editor', () => {
  const { emit, files } = setup();
  const file = {
    fileName: 'design.3MF', mediaType: 'application/octet-stream',
    size: 4, data: new ArrayBuffer(4),
  };
  emit('hello');
  emit('file', file);
  emit('ready');
  emit('file', file, { source: {} });
  emit('file', file, { origin: 'https://other.example' });
  emit('file', { ...file, version: 2 });
  emit('file', { ...file, fileName: 'design.zip' });
  emit('file', { ...file, fileName: 'design.stl/' });
  emit('file', { ...file, size: 0, data: new ArrayBuffer(0) });
  emit('file', { ...file, size: 5, data: new ArrayBuffer(5) });
  emit('file', { ...file, size: 3 });
  emit('file', { ...file, data: new Uint8Array(4) });
  assert.deepEqual(files, []);
  emit('file', file);
  emit('file', { ...file, fileName: 'design.stl' });
  assert.deepEqual(files.map(({ fileName }) => fileName), ['design.3MF', 'design.stl']);
  assert.equal(files[0].data, file.data);
});

test('supports opaque origins, reset, and disposal', () => {
  const { host, emit, replies, ready } = setup();
  const opaque = { origin: 'null' };
  emit('hello', {}, opaque);
  assert.equal(replies[0][1], '*');
  emit('ready', {}, opaque);
  host.reset();
  emit('ready', {}, opaque);
  assert.deepEqual(ready, [true]);
  host.dispose();
  emit('hello');
  assert.equal(replies.length, 1);
});

test('offers a file to the editor only when connected and ready reported offers: true', () => {
  const { host, emit, replies } = setup();
  const buf = new ArrayBuffer(4);

  assert.equal(host.offer('part.stl', 'model/stl', buf), false);
  emit('hello');
  assert.equal(host.offer('part.stl', 'model/stl', buf), false);
  emit('ready');
  assert.equal(host.offer('part.stl', 'model/stl', buf), false);

  emit('ready', { offers: true });
  assert.equal(host.offer('', 'model/stl', buf), false);
  assert.equal(host.offer('part.stl', 'model/stl', new ArrayBuffer(0)), false);
  assert.equal(host.offer('part.stl', 'model/stl', new Uint8Array(4)), false);
  assert.equal(replies.length, 1);

  assert.equal(host.offer('part.stl', 'model/stl', buf), true);
  assert.equal(replies.length, 2);
  assert.deepEqual(replies[1], [
    {
      type: 'layerling:offer',
      version: 1,
      fileName: 'part.stl',
      mediaType: 'model/stl',
      size: 4,
      data: buf,
    },
    editorOrigin,
    [buf],
  ]);

  host.reset();
  assert.equal(host.offer('part.stl', 'model/stl', buf), false);
});

test('decodes an offer across base64 chunks and preserves padding', () => {
  const data = Buffer.alloc(32768, 255);
  data[0] = 0;
  data[data.length - 1] = 128;
  assert.deepEqual(Buffer.from(decodeOfferBase64(data.toString('base64'))), data);
});
