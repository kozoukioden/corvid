import { useCallback, useEffect, useRef, useState } from "react";
import { backend, type EngineEvent } from "./backend";
import { useApp } from "./store";

/** Run engine tasks from a component; cancels on unmount, tracks busy state. */
export function useTask() {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const cancelRef = useRef<() => void>(() => {});
  const alive = useRef(true);
  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
      cancelRef.current();
    };
  }, []);

  const run = useCallback(async (task: string, params: Record<string, unknown>, onEvent: (ev: EngineEvent) => void) => {
    if (useApp.getState().engine !== "ready") {
      setError("engine offline");
      return;
    }
    setError(null);
    setBusy(true);
    const job = backend.run(task, params, (ev) => {
      if (!alive.current) return;
      if (ev.type === "error") setError(ev.message);
      onEvent(ev);
    });
    cancelRef.current = job.cancel;
    await job.done;
    if (alive.current) setBusy(false);
  }, []);

  return { run, busy, error, setError, cancel: () => cancelRef.current() };
}

/** Upload a file to the engine's local store; returns its content id. */
export async function upload(file: File): Promise<{ id: string; sha256: string; size: number; name: string }> {
  const info = backend.info;
  if (!info) throw new Error("engine not ready");
  const fd = new FormData();
  fd.append("file", file, file.name);
  const res = await fetch(`http://127.0.0.1:${info.port}/api/upload`, {
    method: "POST",
    headers: { "x-corvid-token": info.token },
    body: fd,
  });
  if (!res.ok) throw new Error(`${res.status} ${await res.text()}`);
  return res.json();
}

/** Push findings into the active (or a new) case. */
export async function addToCase(name: string, nodes: any[], edges: any[] = []) {
  const { caseId, setCase } = useApp.getState();
  const ev = await backend.call("case.add", { id: caseId ?? undefined, name, nodes, edges });
  const added = ev.find((e) => e.type === "case.added");
  if (added) setCase(added.id);
  return added;
}

export async function openPath(path: string, reveal = false) {
  if ("__TAURI_INTERNALS__" in window) {
    const op = await import("@tauri-apps/plugin-opener");
    if (reveal) await op.revealItemInDir(path);
    else await op.openPath(path);
  } else {
    await navigator.clipboard?.writeText(path).catch(() => {});
    alert(path);
  }
}
