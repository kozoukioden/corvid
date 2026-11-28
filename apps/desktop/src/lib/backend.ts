// Connection to the local Python engine.
// In the desktop app the Rust shell spawns the engine and hands us {port, token};
// in a plain browser (dev) we fall back to VITE_CORVID_PORT / VITE_CORVID_TOKEN.

export type EngineEvent = { type: string; [k: string]: any };
type Listener = (ev: EngineEvent) => void;

export interface BackendInfo {
  port: number;
  token: string;
}

const isTauri = () => typeof window !== "undefined" && "__TAURI_INTERNALS__" in window;

async function resolveInfo(): Promise<BackendInfo> {
  if (isTauri()) {
    const { invoke } = await import("@tauri-apps/api/core");
    return invoke<BackendInfo>("backend_info");
  }
  return {
    port: Number(import.meta.env.VITE_CORVID_PORT ?? 47821),
    token: String(import.meta.env.VITE_CORVID_TOKEN ?? "dev"),
  };
}

let seq = 0;
const nextId = () => `t${Date.now().toString(36)}${(seq++).toString(36)}`;

export class Backend {
  info: BackendInfo | null = null;
  private ws: WebSocket | null = null;
  private listeners = new Map<string, Listener>();
  private opening: Promise<WebSocket> | null = null;

  async ready(timeoutMs = 120000): Promise<any> {
    const t0 = performance.now();
    let lastErr: unknown;
    while (performance.now() - t0 < timeoutMs) {
      try {
        this.info = this.info ?? (await resolveInfo());
        return await this.api("/api/health");
      } catch (e) {
        lastErr = e;
        await new Promise((r) => setTimeout(r, 600));
      }
    }
    throw lastErr ?? new Error("engine did not start");
  }

  private base() {
    if (!this.info) throw new Error("backend not ready");
    return `http://127.0.0.1:${this.info.port}`;
  }

  async api<T = any>(path: string, init: RequestInit = {}): Promise<T> {
    const res = await fetch(this.base() + path, {
      ...init,
      headers: { "content-type": "application/json", "x-corvid-token": this.info!.token, ...(init.headers || {}) },
    });
    if (!res.ok) throw new Error(`${res.status} ${await res.text()}`);
    return res.json();
  }

  private socket(): Promise<WebSocket> {
    if (this.ws && this.ws.readyState === WebSocket.OPEN) return Promise.resolve(this.ws);
    if (this.opening) return this.opening;
    this.opening = new Promise((resolve, reject) => {
      const ws = new WebSocket(`ws://127.0.0.1:${this.info!.port}/ws?token=${encodeURIComponent(this.info!.token)}`);
      ws.onopen = () => {
        this.ws = ws;
        this.opening = null;
        resolve(ws);
      };
      ws.onerror = () => {
        this.opening = null;
        reject(new Error("websocket failed"));
      };
      ws.onclose = () => {
        this.ws = null;
        for (const [, l] of this.listeners) l({ type: "error", message: "engine connection lost" });
        this.listeners.clear();
      };
      ws.onmessage = (m) => {
        try {
          const { id, event } = JSON.parse(m.data);
          const l = this.listeners.get(id);
          if (!l) return;
          l(event);
          if (event.type === "end") this.listeners.delete(id);
        } catch {
          /* ignore malformed frames */
        }
      };
    });
    return this.opening;
  }

  /** Run an engine task; events stream to onEvent. Resolves when the task ends. */
  run(task: string, params: Record<string, unknown>, onEvent: Listener) {
    const id = nextId();
    let cancelFn = () => {};
    const done = (async () => {
      const ws = await this.socket();
      await new Promise<void>((resolve) => {
        this.listeners.set(id, (ev) => {
          onEvent(ev);
          if (ev.type === "end" || (ev.type === "error" && ev.message === "engine connection lost")) resolve();
        });
        cancelFn = () => ws.readyState === WebSocket.OPEN && ws.send(JSON.stringify({ id, cancel: true }));
        ws.send(JSON.stringify({ id, task, params }));
      });
    })();
    return { id, done, cancel: () => cancelFn() };
  }

  /** Run a task and collect all events (for short request/response style tasks). */
  async call(task: string, params: Record<string, unknown> = {}): Promise<EngineEvent[]> {
    const events: EngineEvent[] = [];
    await this.run(task, params, (e) => events.push(e)).done;
    const err = events.find((e) => e.type === "error");
    if (err) throw new Error(err.message);
    return events;
  }
}

export const backend = new Backend();
