import { lazy, Suspense, useEffect, useState, type ReactElement } from "react";
import { Backdrop } from "./components/Backdrop";
import { Boundary } from "./components/Boundary";
import { Rail, Screen, StatusBar } from "./components/Shell";
import { backend } from "./lib/backend";
import { useApp } from "./lib/store";
import { PersonIntel } from "./modules/person/PersonIntel";
const LeakCenter = lazy(() => import("./modules/leaks/LeakCenter").then((m) => ({ default: m.LeakCenter })));
const ReverseImage = lazy(() => import("./modules/image/ReverseImage").then((m) => ({ default: m.ReverseImage })));
const Geolocate = lazy(() => import("./modules/geo/Geolocate").then((m) => ({ default: m.Geolocate })));
const CaseBoard = lazy(() => import("./modules/board/CaseBoard").then((m) => ({ default: m.CaseBoard })));
const Autopilot = lazy(() => import("./modules/autopilot/Autopilot").then((m) => ({ default: m.Autopilot })));
const Infrastructure = lazy(() => import("./modules/infra/Infrastructure").then((m) => ({ default: m.Infrastructure })));
const Forensics = lazy(() => import("./modules/forensics/Forensics").then((m) => ({ default: m.Forensics })));
const Archive = lazy(() => import("./modules/archive/Archive").then((m) => ({ default: m.Archive })));
const Footprint = lazy(() => import("./modules/footprint/Footprint").then((m) => ({ default: m.Footprint })));
const Monitoring = lazy(() => import("./modules/monitor/Monitoring").then((m) => ({ default: m.Monitoring })));
const Opsec = lazy(() => import("./modules/opsec/Opsec").then((m) => ({ default: m.Opsec })));
const Settings = lazy(() => import("./modules/settings/Settings").then((m) => ({ default: m.Settings })));

export default function App() {
  const { module, theme, setEngine, engine, setSettings, setMonitorUnseen } = useApp();
  const [active, setActive] = useState(false);
  // keep heavy screens (running scans) alive when switching modules
  const [visited, setVisited] = useState<Set<string>>(() => new Set([module]));

  const lang = useApp((s) => s.lang);
  useEffect(() => {
    document.documentElement.dataset.theme = theme;
  }, [theme]);
  useEffect(() => {
    document.documentElement.lang = lang;
  }, [lang]);

  useEffect(() => {
    setVisited((v) => (v.has(module) ? v : new Set(v).add(module)));
  }, [module]);

  useEffect(() => {
    const onVis = () => document.documentElement.classList.toggle("paused", document.hidden);
    document.addEventListener("visibilitychange", onVis);
    return () => document.removeEventListener("visibilitychange", onVis);
  }, []);

  useEffect(() => {
    let alive = true;
    backend
      .ready()
      .then((h) => alive && setEngine("ready", h))
      .catch(() => alive && setEngine("down"));
    return () => {
      alive = false;
    };
  }, [setEngine]);

  useEffect(() => {
    if (engine !== "ready") return;
    backend.api("/api/settings").then(setSettings).catch(() => {});
    const poll = () =>
      backend
        .call("monitor.list")
        .then((ev) => setMonitorUnseen(ev.find((e) => e.type === "monitor.list")?.unseen ?? 0))
        .catch(() => {});
    poll();
    const t = setInterval(poll, 5 * 60_000);
    return () => clearInterval(t);
  }, [engine, setSettings, setMonitorUnseen]);

  const screens: Record<string, ReactElement> = {
    person: <PersonIntel onActivity={setActive} />,
    leaks: <LeakCenter />,
    image: <ReverseImage />,
    geo: <Geolocate />,
    board: <CaseBoard />,
    autopilot: <Autopilot onActivity={setActive} />,
    infra: <Infrastructure />,
    forensics: <Forensics />,
    archive: <Archive />,
    footprint: <Footprint onActivity={setActive} />,
    monitor: <Monitoring />,
    opsec: <Opsec />,
    settings: <Settings />,
  };
  const keepAlive = ["person", "autopilot", "footprint", "geo", "leaks"];

  return (
    <div className="app">
      <Backdrop active={active} />
      <Rail />
      <div className="app__main">
        <Screen>
          <Suspense fallback={<div className="lazy-wait" />}>
          {Object.entries(screens).map(([id, el]) => {
            if (id === module)
              return (
                <div key={id} className="screen__view">
                  <Boundary name={id}>{el}</Boundary>
                </div>
              );
            if (keepAlive.includes(id) && visited.has(id))
              return (
                <div key={id} className="screen__view" hidden>
                  <Boundary name={id}>{el}</Boundary>
                </div>
              );
            return null;
          })}
          </Suspense>
        </Screen>
        <StatusBar />
      </div>
    </div>
  );
}
