// SPDX-License-Identifier: AGPL-3.0-or-later
// The connection to the sync service as the store sees it: text control messages and binary
// frames in, the same out, and a close code. The browser's WebSocket is its adapter; tests use a
// fake one.

export type Message = string | Uint8Array;

export interface Transport {
  onOpen: (() => void) | null;
  onMessage: ((message: Message) => void) | null;
  /** The connection ended, with the close code (1006 when the browser gives none). */
  onClose: ((code: number) => void) | null;
  send(message: Message): void;
  close(code?: number): void;
}

/** Opens a transport to the document's channel, `/sync/v1/{id}` on the page's own origin. */
export type Connect = () => Transport;

export function webSocketConnect(
  documentId: string,
  location: Location = window.location,
): Connect {
  return () => {
    const scheme = location.protocol === "https:" ? "wss:" : "ws:";
    const socket = new WebSocket(`${scheme}//${location.host}/sync/v1/${documentId}`);
    socket.binaryType = "arraybuffer";
    const transport: Transport = {
      onOpen: null,
      onMessage: null,
      onClose: null,
      send: (message) => {
        socket.send(typeof message === "string" ? message : message.slice());
      },
      close: (code) => {
        socket.close(code);
      },
    };
    socket.onopen = () => transport.onOpen?.();
    socket.onmessage = (event: MessageEvent<string | ArrayBuffer>) =>
      transport.onMessage?.(
        typeof event.data === "string" ? event.data : new Uint8Array(event.data),
      );
    socket.onclose = (event) => transport.onClose?.(event.code === 0 ? 1006 : event.code);
    return transport;
  };
}
