import type { ReactNode } from "react";
import {
  Activity,
  Archive,
  Crosshair,
  Droplet,
  Fingerprint,
  Image as ImageIcon,
  MapPin,
  Network,
  Radar,
  ScanFace,
  Server,
  Settings,
  ShieldCheck,
  UserRound,
} from "lucide-react";
import { Logo } from "./Logo";
import { useApp, type ModuleId, type Theme } from "../lib/store";
import { useT } from "../lib/i18n";

const MODULES: { id: ModuleId; icon: typeof UserRound; group: 1 | 2 | 3 }[] = [
  { id: "person", icon: UserRound, group: 1 },
  { id: "leaks", icon: Droplet, group: 1 },
  { id: "image", icon: ImageIcon, group: 1 },
  { id: "geo", icon: MapPin, group: 1 },
  { id: "board", icon: Network, group: 2 },
  { id: "autopilot", icon: Crosshair, group: 2 },
  { id: "infra", icon: Server, group: 2 },
  { id: "forensics", icon: ScanFace, group: 2 },
  { id: "archive", icon: Archive, group: 2 },
  { id: "footprint", icon: Fingerprint, group: 3 },
  { id: "monitor", icon: Radar, group: 3 },
  { id: "opsec", icon: ShieldCheck, group: 3 },
];

export function Rail() {
  const { module, go, monitorUnseen } = useApp();
  const t = useT();
  return (
    <nav className="rail" aria-label="Modules">
      <div className="rail__logo">
        <Logo />
      </div>
      <div className="rail__list">
        {MODULES.map((m, i) => {
          const Icon = m.icon;
          const sep = i > 0 && MODULES[i - 1].group !== m.group;
          return (
            <div key={m.id} className="rail__slot">
              {sep && <span className="rail__sep" aria-hidden="true" />}
              <button
                className={`rail__btn ${module === m.id ? "is-on" : ""}`}
                aria-label={t(`mod.${m.id}` as any)}
                aria-current={module === m.id ? "page" : undefined}
                onClick={() => go(m.id)}
                data-tip={t(`mod.${m.id}` as any)}
              >
                <Icon size={19} strokeWidth={1.6} aria-hidden="true" />
                {m.id === "monitor" && monitorUnseen > 0 && <span className="rail__badge mono">{monitorUnseen}</span>}
              </button>
            </div>
          );
        })}
      </div>
      <button
        className={`rail__btn ${module === "settings" ? "is-on" : ""}`}
        aria-label={t("mod.settings")}
        data-tip={t("mod.settings")}
        onClick={() => go("settings")}
      >
        <Settings size={19} strokeWidth={1.6} aria-hidden="true" />
      </button>
    </nav>
  );
}

const THEMES: Theme[] = ["dossier", "signal", "atlas"];

export function StatusBar() {
  const { engine, health, theme, setTheme, lang, setLang } = useApp();
  const t = useT();
  const label = engine === "ready" ? t("engine.ready") : engine === "starting" ? t("engine.starting") : t("engine.down");
  return (
    <footer className="statusbar">
      <span className={`statusbar__dot is-${engine}`} aria-hidden="true" />
      <span className="mono">{label}</span>
      {health?.sites && (
        <span className="mono statusbar__muted">
          {health.sites.active.toLocaleString()} {t("sites")} · v{health.version}
        </span>
      )}
      <span className="statusbar__grow" />
      <Activity size={13} aria-hidden="true" className="statusbar__muted" />
      <div className="seg" role="group" aria-label="Theme">
        {THEMES.map((th) => (
          <button key={th} className={`seg__btn ${theme === th ? "is-on" : ""}`} onClick={() => setTheme(th)}>
            {th}
          </button>
        ))}
      </div>
      <div className="seg" role="group" aria-label="Language">
        {(["en", "tr"] as const).map((l) => (
          <button key={l} className={`seg__btn ${lang === l ? "is-on" : ""}`} onClick={() => setLang(l)}>
            {l}
          </button>
        ))}
      </div>
    </footer>
  );
}

export function Screen({ children }: { children: ReactNode }) {
  return <main className="screen">{children}</main>;
}
