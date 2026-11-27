(function (root) {
  'use strict';

  function decodeOfferBase64(base64) {
    const padding = base64.endsWith('==') ? 2 : base64.endsWith('=') ? 1 : 0;
    const bytes = new Uint8Array((base64.length / 4) * 3 - padding);
    const chunkSize = 32768;
    let written = 0;
    for (let start = 0; start < base64.length; start += chunkSize) {
      const chunk = atob(base64.slice(start, start + chunkSize));
      for (let i = 0; i < chunk.length; i++) bytes[written++] = chunk.charCodeAt(i);
    }
    return bytes.buffer;
  }

  function createLayerlingHost({
    window, iframe, name, accepts, maxBytes, onReady, onFile, onDisconnect = () => {},
  }) {
    let origin;
    let connected = false;
    let acceptsOffers = false;

    function introduce(frame) {
      const wasConnected = connected;
      connected = false;
      acceptsOffers = false;
      if (wasConnected) onDisconnect();
      frame.postMessage({ type: 'layerling:host', version: 1, name, accepts },
        origin === 'null' ? '*' : origin);
    }

    function receive(event) {
      const frame = iframe.contentWindow;
      const message = event.data;
      if (!frame || event.source !== frame || !message ||
          Object.getPrototypeOf(message) !== Object.prototype || message.version !== 1) return;

      if (message.type === 'layerling:hello') {
        origin = event.origin;
        introduce(frame);
        return;
      }

      if (origin === undefined || event.origin !== origin) return;
      if (message.type === 'layerling:ready') {
        connected = true;
        acceptsOffers = message.offers === true;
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
      offers: () => connected && acceptsOffers,
      offer(fileName, mediaType, arrayBuffer) {
        const frame = iframe.contentWindow;
        if (!connected || !acceptsOffers || !frame || origin === undefined ||
            typeof fileName !== 'string' || !fileName ||
            typeof mediaType !== 'string' ||
            !(arrayBuffer instanceof ArrayBuffer) || arrayBuffer.byteLength <= 0) {
          return false;
        }
        frame.postMessage(
          {
            type: 'layerling:offer',
            version: 1,
            fileName,
            mediaType,
            size: arrayBuffer.byteLength,
            data: arrayBuffer,
          },
          origin === 'null' ? '*' : origin,
          [arrayBuffer],
        );
        return true;
      },
      frameLoaded() {
        // A hello may arrive before load. Re-introduce to the pinned origin so
        // a new document must advertise its own offer support.
        const frame = iframe.contentWindow;
        if (frame && origin !== undefined) introduce(frame);
      },
      reset() {
        origin = undefined;
        connected = false;
        acceptsOffers = false;
      },
      dispose() {
        window.removeEventListener('message', receive);
      },
    };
  }

  if (typeof module === 'object' && module.exports) {
    module.exports = { createLayerlingHost, decodeOfferBase64 };
  } else {
    root.createLayerlingHost = createLayerlingHost;
    root.decodeOfferBase64 = decodeOfferBase64;
  }
})(globalThis);
