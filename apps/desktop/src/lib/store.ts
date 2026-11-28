import { create } from "zustand";

export type Theme = "dossier" | "signal" | "atlas";
export type ModuleId =
  | "person"
  | "leaks"
  | "image"
  | "geo"
  | "board"
  | "autopilot"
  | "infra"
  | "footprint"
  | "monitor"
  | "forensics"
  | "archive"
  | "opsec"
  | "settings";

type EngineState = "starting" | "ready" | "down";

interface AppState {
  theme: Theme;
  lang: "en" | "tr";
  module: ModuleId;
  engine: EngineState;
  health: any;
  setTheme: (t: Theme) => void;
  setLang: (l: "en" | "tr") => void;
  go: (m: ModuleId) => void;
  setEngine: (e: EngineState, health?: any) => void;
  /** cross-module hand-off, e.g. "investigate this handle" or "geolocate this image" */
  intent: { module: ModuleId; payload: any } | null;
  goWith: (m: ModuleId, payload: any) => void;
  takeIntent: (m: ModuleId) => any;
  caseId: number | null;
  setCase: (id: number | null) => void;
  monitorUnseen: number;
  setMonitorUnseen: (n: number) => void;
  settings: any;
  setSettings: (s: any) => void;
}

const saved = (k: string, d: string) => {
  try {
    return localStorage.getItem(`corvid.${k}`) ?? d;
  } catch {
    return d;
  }
};
const save = (k: string, v: string) => {
  try {
    localStorage.setItem(`corvid.${k}`, v);
  } catch {
    /* private mode */
  }
};

const defaultLang = typeof navigator !== "undefined" && navigator.language?.toLowerCase().startsWith("tr") ? "tr" : "en";

export const useApp = create<AppState>((set, get) => ({
  theme: saved("theme", "dossier") as Theme,
  lang: saved("lang", defaultLang) as "en" | "tr",
  module: "person",
  engine: "starting",
  health: null,
  setTheme: (theme) => {
    save("theme", theme);
    document.documentElement.dataset.theme = theme;
    set({ theme });
  },
  setLang: (lang) => {
    save("lang", lang);
    set({ lang });
  },
  go: (module) => set({ module }),
  setEngine: (engine, health) => set({ engine, health: health ?? null }),
  intent: null,
  goWith: (module, payload) => set({ module, intent: { module, payload } }),
  takeIntent: (m) => {
    const it = get().intent;
    if (it && it.module === m) {
      set({ intent: null });
      return it.payload;
    }
    return null;
  },
  caseId: Number(saved("case", "")) || null,
  setCase: (caseId) => {
    save("case", caseId ? String(caseId) : "");
    set({ caseId });
  },
  monitorUnseen: 0,
  setMonitorUnseen: (monitorUnseen) => set({ monitorUnseen }),
  settings: null,
  setSettings: (settings) => set({ settings }),
}));
