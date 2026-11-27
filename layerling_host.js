(function (root) {
  'use strict';

  function createLayerlingHost({
    window, iframe, name, accepts, maxBytes, onReady, onFile,
  }) {
    let origin;
    let connected = false;

    function receive(event) {
      const frame = iframe.contentWindow;
      const message = event.data;
      if (!frame || event.source !== frame || !message ||
          Object.getPrototypeOf(message) !== Object.prototype || message.version !== 1) return;

      if (message.type === 'layerling:hello') {
        if (origin !== event.origin) connected = false;
        origin = event.origin;
        frame.postMessage({ type: 'layerling:host', version: 1, name, accepts },
          origin === 'null' ? '*' : origin);
        return;
      }

      if (origin === undefined || event.origin !== origin) return;
      if (message.type === 'layerling:ready') {
        connected = true;
        onReady();
        return;
      }

      if (message.type !== 'layerling:file' || !connected ||
          typeof message.fileName !== 'string' || typeof message.mediaType !== 'string' ||
          !(message.data instanceof ArrayBuffer) || message.size !== message.data.byteLength ||
          message.size <= 0 || message.size > maxBytes) return;

      const basename = message.fileName.split(/[/\\]/).pop();
      const dot = basename.lastIndexOf('.');
      if (dot < 0) return;
      const extension = basename.slice(dot + 1).toLowerCase();
      if (accepts.includes(extension)) onFile(message);
    }

    window.addEventListener('message', receive);
    return {
      reset() {
        origin = undefined;
        connected = false;
      },
      dispose() {
        window.removeEventListener('message', receive);
      },
    };
  }

  if (typeof module === 'object' && module.exports) {
    module.exports = { createLayerlingHost };
  } else {
    root.createLayerlingHost = createLayerlingHost;
  }
})(globalThis);
