export class LiveWebSocket {
  constructor({ onFrame, onStatus }) {
    this.onFrame = onFrame;
    this.onStatus = onStatus;
    this.socket = null;
    this.retryTimer = null;
    this.attempt = 0;
    this.closedByClient = false;
  }

  connect() {
    this.closedByClient = false;
    this.#open();
  }

  close() {
    this.closedByClient = true;
    clearTimeout(this.retryTimer);
    this.retryTimer = null;
    if (this.socket) {
      this.socket.onclose = null;
      this.socket.close();
      this.socket = null;
    }
  }

  #open() {
    if (this.closedByClient) return;
    this.onStatus?.("connecting", this.attempt);
    const scheme = window.location.protocol === "https:" ? "wss:" : "ws:";
    const socket = new WebSocket(scheme + "//" + window.location.host + "/ws/live");
    this.socket = socket;

    socket.addEventListener("open", () => {
      if (socket !== this.socket) return;
      this.attempt = 0;
      this.onStatus?.("connected", 0);
    });

    socket.addEventListener("message", (event) => {
      if (socket !== this.socket) return;
      try {
        const frame = JSON.parse(event.data);
        if (frame && typeof frame === "object" && frame.plc && frame.cell) {
          this.onFrame?.(frame, performance.now());
        } else {
          this.onStatus?.("invalid-frame", this.attempt);
        }
      } catch {
        this.onStatus?.("invalid-frame", this.attempt);
      }
    });

    socket.addEventListener("error", () => {
      if (socket === this.socket) this.onStatus?.("error", this.attempt);
    });

    socket.addEventListener("close", () => {
      if (socket !== this.socket) return;
      this.socket = null;
      if (this.closedByClient) return;
      this.onStatus?.("reconnecting", this.attempt);
      const delay = Math.min(10000, 500 * (2 ** Math.min(this.attempt, 5)));
      this.attempt += 1;
      this.retryTimer = setTimeout(() => this.#open(), delay);
    });
  }
}
