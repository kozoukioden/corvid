import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import Graph from "graphology";
import forceAtlas2 from "graphology-layout-forceatlas2";
import Sigma from "sigma";
import { FileDown, FileText, FolderOpen, Plus, Trash2 } from "lucide-react";
import { backend } from "../../lib/backend";
import { useApp } from "../../lib/store";
import { fmtDate, useL } from "../../lib/l";
import { openPath, useTask } from "../../lib/task";
import { openExternal } from "../../lib/open";
import { Chip, Empty, Facts, Page, Panel, Spinner } from "../../components/ui";

const KIND_COLOR: Record<string, string> = {
  person: "#ff7a1a",
  account: "#d7cfc0",
  username: "#ffb547",
  email: "#8fd6ff",
  phone: "#8fcf8a",
  domain: "#b48cff",
  ip: "#b48cff",
  location: "#ff6b8b",
  breach: "#ff6b5b",
  stealer: "#ff3b30",
  image: "#7fe0b0",
  url: "#a8a29e",
  name: "#ffd27a",
  note: "#9a9283",
};

export function CaseBoard() {
  const L = useL();
  const lang = useApp((s) => s.lang);
  const caseId = useApp((s) => s.caseId);
  const setCase = useApp((s) => s.setCase);
  const [cases, setCases] = useState<any[]>([]);
  const [c, setC] = useState<any>(null);
  const [sel, setSel] = useState<any>(null);
  const [tab, setTab] = useState<"graph" | "timeline" | "notes">("graph");
  const [timeline, setTimeline] = useState<any[]>([]);
  const [notes, setNotes] = useState("");
  const [report, setReport] = useState<any>(null);
  const { run, busy } = useTask();

  const loadList = useCallback(async () => {
    const ev = await backend.call("case.list");
    setCases(ev.find((e) => e.type === "case.list")?.cases ?? []);
  }, []);
  const load = useCallback(async (id: number) => {
    const ev = await backend.call("case.get", { id });
    const got = ev.find((e) => e.type === "case");
    setC(got || null);
    setNotes(got?.notes || "");
    setSel(null);
    setReport(null);
    const tl = await backend.call("case.timeline", { id });
    setTimeline(tl.find((e) => e.type === "timeline")?.items ?? []);
  }, []);

  useEffect(() => {
    loadList();
  }, [loadList]);
  useEffect(() => {
    if (caseId) load(caseId).catch(() => setCase(null));
  }, [caseId, load, setCase]);

  const create = async () => {
    const ev = await backend.call("case.create", { name: L("New case", "Yeni dava") });
    const id = ev.find((e) => e.type === "case.created")?.id;
    await loadList();
    if (id) setCase(id);
  };
  const remove = async () => {
    if (!c || !confirmDelete(L)) return;
    await backend.call("case.remove", { id: c.id });
    setCase(null);
    setC(null);
    loadList();
  };
  const removeNode = async (nid: number) => {
    await backend.call("case.remove", { id: c.id, node: nid });
    load(c.id);
  };
  const saveNotes = async () => {
    await backend.call("case.update", { id: c.id, notes });
  };
  const rename = async (name: string) => {
    await backend.call("case.update", { id: c.id, name });
    loadList();
  };
  const build = (format: string) =>
    run("report.build", { id: c.id, format, lang }, (e) => {
      if (e.type === "report.ready") setReport(e);
      if (e.type === "report.warning") setReport((r: any) => ({ ...r, warning: e.message }));
    });

  return (
    <Page className="page--board">
      <div className="board">
        <aside className="board__cases">
          <div className="board__cases-head">
            <span className="label">{L("Cases", "Davalar")}</span>
            <button className="iconbtn" onClick={create} aria-label={L("new case", "yeni dava")}>
              <Plus size={15} />
            </button>
          </div>
          <ul className="caselist">
            {cases.map((x) => (
              <li key={x.id}>
                <button className={`caselist__i ${c?.id === x.id ? "is-on" : ""}`} onClick={() => setCase(x.id)}>
                  <span className="caselist__n">{x.name}</span>
                  <span className="mono small muted">
                    #{x.id} · {x.nodes} {L("items", "öğe")} · {fmtDate(x.updated, lang).split(",")[0]}
                  </span>
                </button>
              </li>
            ))}
            {!cases.length && <li className="muted small">{L("No cases yet — save results from any module.", "Henüz dava yok — herhangi bir modülden sonuç kaydet.")}</li>}
          </ul>
        </aside>
        {!c ? (
          <Empty
            title={L("Every finding, connected.", "Her bulgu, birbirine bağlı.")}
            body={L(
              "Use “Save to case” in Person Intel, Leak Center, Geolocate or let Autopilot build a case. The board draws people, accounts, e-mails, breaches and places as one graph, with a timeline and an exportable report.",
              "Kişi İstihbaratı, Sızıntı Merkezi veya Konum Bul'daki “Davaya kaydet” düğmesini kullan ya da davayı Otopilot kursun. Pano kişileri, hesapları, e-postaları, sızıntıları ve yerleri tek bir grafikte gösterir; zaman çizelgesi ve dışa aktarılabilir raporla.",
            )}
          />
        ) : (
          <section className="board__main">
            <header className="board__head">
              <input className="board__title display" defaultValue={c.name} key={c.id} onBlur={(e) => e.target.value !== c.name && rename(e.target.value)} aria-label="case name" />
              <span className="mono muted small">
                #{c.id} · {c.nodes.length} {L("items", "öğe")} · {c.edges.length} {L("links", "bağ")}
              </span>
              <span className="grow" />
              <div className="seg">
                {(["graph", "timeline", "notes"] as const).map((t) => (
                  <button key={t} className={`seg__btn ${tab === t ? "is-on" : ""}`} onClick={() => setTab(t)}>
                    {t === "graph" ? L("graph", "grafik") : t === "timeline" ? L("timeline", "zaman") : L("notes", "notlar")}
                  </button>
                ))}
              </div>
              <div className="seg">
                {["html", "pdf", "json", "csv"].map((f) => (
                  <button key={f} className="seg__btn" disabled={busy} onClick={() => build(f)}>
                    <FileDown size={11} /> {f}
                  </button>
                ))}
              </div>
              <button className="iconbtn" onClick={remove} aria-label={L("delete case", "davayı sil")}>
                <Trash2 size={15} />
              </button>
            </header>
            {(busy || report) && (
              <div className="board__report">
                {busy ? (
                  <Spinner label={L("building report", "rapor hazırlanıyor")} />
                ) : (
                  <>
                    <FileText size={14} aria-hidden="true" />
                    <span className="mono small">{report.path}</span>
                    <button className="linklike" onClick={() => openPath(report.path)}>
                      {L("open", "aç")}
                    </button>
                    <button className="linklike" onClick={() => openPath(report.path, true)}>
                      <FolderOpen size={12} /> {L("folder", "klasör")}
                    </button>
                    <span className="mono muted small">sha256 {report.sha256?.slice(0, 16)}…</span>
                    {report.warning && <span className="warn small">{report.warning}</span>}
                  </>
                )}
              </div>
            )}
            <div className="board__body">
              {tab === "graph" && <GraphView c={c} onSelect={setSel} selected={sel} />}
              {tab === "timeline" && (
                <ol className="tl__list board__tl">
                  {timeline.length === 0 && <li className="muted">{L("No dated items in this case yet.", "Bu davada henüz tarihli öğe yok.")}</li>}
                  {timeline.map((i, n) => (
                    <li key={n} className={`tl__item tl__item--${i.kind}`}>
                      <span className="mono tl__d">{i.date}</span>
                      <span className="tl__dot" aria-hidden="true" />
                      <span>{i.label}</span>
                    </li>
                  ))}
                </ol>
              )}
              {tab === "notes" && (
                <textarea className="notes" value={notes} onChange={(e) => setNotes(e.target.value)} onBlur={saveNotes} placeholder={L("Analyst notes — saved automatically, included in reports.", "Analist notları — otomatik kaydedilir, raporlara eklenir.")} />
              )}
              {sel && tab === "graph" && (
                <Panel
                  title={`${sel.kind}`}
                  className="board__node"
                  actions={
                    <button className="iconbtn" onClick={() => removeNode(sel.id)} aria-label="remove">
                      <Trash2 size={13} />
                    </button>
                  }
                >
                  <p className="display board__node-t">{sel.label}</p>
                  {sel.label !== sel.value && <p className="mono small muted">{sel.value}</p>}
                  <Facts
                    rows={Object.entries(sel.data || {})
                      .filter(([k, v]) => !["avatar", "url"].includes(k) && v !== null && v !== "" && typeof v !== "object")
                      .slice(0, 14)
                      .map(([k, v]) => [k, String(v)] as [string, string])}
                  />
                  {Array.isArray(sel.data?.data) && (
                    <div className="chips">
                      {sel.data.data.slice(0, 10).map((d: string) => (
                        <Chip key={d}>{d}</Chip>
                      ))}
                    </div>
                  )}
                  {sel.data?.url && (
                    <button className="btn btn--ghost btn--sm" onClick={() => openExternal(sel.data.url)}>
                      {L("open", "aç")}
                    </button>
                  )}
                </Panel>
              )}
            </div>
            <div className="legend">
              {Object.entries(KIND_COLOR)
                .filter(([k]) => c.nodes.some((n: any) => n.kind === k))
                .map(([k, col]) => (
                  <span key={k} className="legend__i">
                    <span className="legend__dot" style={{ background: col }} /> {k}
                  </span>
                ))}
            </div>
          </section>
        )}
      </div>
    </Page>
  );
}

function confirmDelete(L: (a: string, b: string) => string) {
  return window.confirm(L("Delete this case and all its items?", "Bu dava ve tüm öğeleri silinsin mi?"));
}

function GraphView({ c, onSelect, selected }: { c: any; onSelect: (n: any) => void; selected: any }) {
  const el = useRef<HTMLDivElement>(null);
  const sigma = useRef<Sigma | null>(null);
  const theme = useApp((s) => s.theme);
  const byId = useMemo(() => new Map(c.nodes.map((n: any) => [String(n.id), n])), [c]);

  useEffect(() => {
    if (!el.current) return;
    const g = new Graph({ multi: false, type: "undirected" });
    const n = c.nodes.length;
    c.nodes.forEach((node: any, i: number) => {
      const a = (i / Math.max(1, n)) * Math.PI * 2;
      const deg = c.edges.filter((e: any) => e.src === node.id || e.dst === node.id).length;
      g.addNode(String(node.id), {
        label: node.label?.length > 40 ? node.label.slice(0, 38) + "…" : node.label,
        x: node.x ?? Math.cos(a) * (node.kind === "person" ? 0.2 : 1),
        y: node.y ?? Math.sin(a) * (node.kind === "person" ? 0.2 : 1),
        size: node.kind === "person" ? 14 : Math.min(12, 4 + Math.sqrt(deg) * 2),
        color: KIND_COLOR[node.kind] || "#9a9283",
      });
    });
    for (const e of c.edges) {
      const a = String(e.src);
      const b = String(e.dst);
      if (g.hasNode(a) && g.hasNode(b) && !g.hasEdge(a, b))
        g.addEdge(a, b, { size: e.kind === "owns" ? 2 : 1, color: e.kind === "owns" ? "#ff7a1a" : theme === "atlas" ? "#bfb6a3" : "#3a342b" });
    }
    if (n > 1) forceAtlas2.assign(g, { iterations: n > 300 ? 120 : 260, settings: { ...forceAtlas2.inferSettings(g), slowDown: 4, gravity: 1.2 } });
    const atlas = theme === "atlas";
    const s = new Sigma(g, el.current, {
      labelColor: { color: atlas ? "#16140f" : "#ece6da" },
      labelFont: "IBM Plex Mono, monospace",
      labelSize: 11,
      labelRenderedSizeThreshold: 7,
      defaultEdgeColor: "#3a342b",
      zIndex: true,
    });
    s.on("clickNode", ({ node }) => onSelect(byId.get(node)));
    s.on("clickStage", () => onSelect(null));
    sigma.current = s;
    return () => {
      s.kill();
      sigma.current = null;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [c, theme]);

  useEffect(() => {
    const s = sigma.current;
    if (!s) return;
    const sid = selected ? String(selected.id) : null;
    s.setSetting("nodeReducer", (node, data) => {
      if (!sid) return data;
      const g = s.getGraph();
      if (node === sid) return { ...data, highlighted: true, size: (data.size || 5) * 1.4 };
      if (g.hasEdge(node, sid) || g.hasEdge(sid, node)) return data;
      return { ...data, color: "#2a2620", label: "" };
    });
    s.refresh();
  }, [selected]);

  return <div ref={el} className="graph" />;
}
