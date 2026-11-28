import { useEffect, useState } from "react";
import { Camera, ShieldCheck, ShieldX } from "lucide-react";
import { backend, type EngineEvent } from "../../lib/backend";
import { useApp } from "../../lib/store";
import { fmtDate, useL } from "../../lib/l";
import { openPath, useTask } from "../../lib/task";
import { openExternal } from "../../lib/open";
import { Empty, Ext, Field, Page, PageHead, Panel, Spinner, Toggle } from "../../components/ui";

export function Archive() {
  const L = useL();
  const lang = useApp((s) => s.lang);
  const takeIntent = useApp((s) => s.takeIntent);
  const intent = useApp((s) => s.intent);
  const { run, busy, error, cancel } = useTask();
  const saver = useTask();
  const [q, setQ] = useState("");
  const [events, setEvents] = useState<EngineEvent[]>([]);
  const [items, setItems] = useState<any[]>([]);
  const [wayback, setWayback] = useState(true);
  const [view, setView] = useState<any>(null);

  const loadItems = async () => {
    const ev = await backend.call("archive.list");
    setItems(ev.find((e) => e.type === "archive.items")?.items ?? []);
  };
  useEffect(() => {
    loadItems();
  }, []);

  const go = async (v = q) => {
    if (!v.trim()) return;
    setQ(v);
    setEvents([]);
    await run("archive.lookup", { url: v.trim() }, (e) => setEvents((x) => [...x, e]));
  };
  const capture = async () => {
    if (!q.trim()) return;
    await saver.run("archive.save", { url: q.trim(), wayback }, () => {});
    loadItems();
  };
  const openCapture = async (id: string) => {
    const ev = await backend.call("archive.get", { id });
    setView(ev.find((e) => e.type === "archive.page"));
  };

  useEffect(() => {
    const p = takeIntent("archive");
    if (p?.url) {
      setQ(p.url);
      if (p.autostart) go(p.url);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [intent]);

  const wb = events.find((e) => e.type === "archive.wayback");
  const links = events.find((e) => e.type === "archive.links");

  return (
    <Page>
      <PageHead
        label={L("Archive", "Arşiv")}
        title={L("What did it say before? Keep proof now.", "Önceden ne yazıyordu? Kanıtı şimdi sakla.")}
        sub={L(
          "Wayback Machine history (every distinct version), archive.today, and evidence-grade local captures with SHA-256 and UTC timestamp.",
          "Wayback Machine geçmişi (her farklı sürüm), archive.today ve SHA-256 ile UTC zaman damgalı, delil niteliğinde yerel kopyalar.",
        )}
      >
        <Field value={q} onChange={setQ} onSubmit={() => go()} busy={busy} onStop={cancel} placeholder="https://…" cta={L("History", "Geçmiş")} autoFocus />
      </PageHead>
      {error && <div className="alert mono">{error}</div>}
      <div className="archive">
        <div className="archive__main">
          {q.trim() && (
            <Panel title={L("Capture now", "Şimdi kaydet")}>
              <div className="row">
                <button className="btn btn--accent" onClick={capture} disabled={saver.busy}>
                  <Camera size={14} aria-hidden="true" /> {saver.busy ? L("Capturing…", "Kaydediliyor…") : L("Capture page", "Sayfayı kaydet")}
                </button>
                <Toggle on={wayback} onChange={setWayback} label={L("also ask Wayback Machine to save it", "Wayback Machine'e de kaydettir")} />
              </div>
              {saver.error && <p className="danger small">{saver.error}</p>}
            </Panel>
          )}
          {!wb && !busy ? (
            <Empty title={L("The internet forgets. You don't have to.", "İnternet unutur. Sen unutmak zorunda değilsin.")} />
          ) : !wb ? (
            <Spinner label="web.archive.org" />
          ) : (
            <Panel title="Wayback Machine" meta={`${wb.changes} ${L("distinct versions", "farklı sürüm")}`}>
              <p>
                {L("First seen", "İlk görülme")} <b>{wb.first || "—"}</b> · {L("last", "son")} <b>{wb.last || "—"}</b> · <Ext href={wb.calendar}>{L("calendar", "takvim")}</Ext>
              </p>
              <div className="snaps">
                {wb.snapshots.map((s: any) => (
                  <button key={s.timestamp} className={`snap ${s.status !== "200" ? "is-bad" : ""}`} onClick={() => openExternal(s.url)} title={s.mime}>
                    <span className="mono">{s.date}</span>
                    <span className="mono small muted">{s.status}</span>
                  </button>
                ))}
              </div>
              {links && (
                <div className="chips">
                  {Object.entries(links.links).map(([k, v]) => (
                    <Ext key={k} href={v as string}>
                      {k}
                    </Ext>
                  ))}
                </div>
              )}
            </Panel>
          )}
          {view && (
            <Panel
              title={view.meta?.title || view.meta?.url}
              meta={view.intact ? L("hash verified", "özet doğrulandı") : L("HASH MISMATCH", "ÖZET UYUŞMUYOR")}
              actions={
                <button className="linklike" onClick={() => setView(null)}>
                  {L("close", "kapat")}
                </button>
              }
              className="panel--wide"
            >
              <iframe className="capture" sandbox="" srcDoc={view.html} title="capture" />
            </Panel>
          )}
        </div>
        <aside className="archive__side">
          <span className="label">{L("Local evidence captures", "Yerel delil kopyaları")}</span>
          <ul className="captures">
            {items.map((m) => (
              <li key={m.id} className="capture__i">
                <button className="linklike" onClick={() => openCapture(m.id)}>
                  {m.title || m.url}
                </button>
                <span className="mono small muted">{fmtDate(m.captured_utc, lang)} · HTTP {m.status}</span>
                <span className="mono small muted break">sha256 {m.sha256.slice(0, 24)}…</span>
                <span className="row">
                  {m.wayback ? <Ext href={m.wayback}>Wayback</Ext> : null}
                  <button className="linklike small" onClick={() => openPath(m.path, true)}>
                    {L("file", "dosya")}
                  </button>
                  {m.sha256 ? <ShieldCheck size={13} className="ok" aria-label="hashed" /> : <ShieldX size={13} />}
                </span>
              </li>
            ))}
            {!items.length && <li className="muted small">{L("Nothing captured yet.", "Henüz kayıt yok.")}</li>}
          </ul>
        </aside>
      </div>
    </Page>
  );
}
