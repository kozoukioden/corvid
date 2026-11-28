import { useEffect, useMemo, useRef, useState } from "react";
import { AnimatePresence, motion } from "motion/react";
import { ArrowUpRight, BadgeCheck, BellPlus, CornerDownLeft, FolderPlus, ScanFace, Square } from "lucide-react";
import { backend, type EngineEvent } from "../../lib/backend";
import { detect, KIND_LABEL, type QueryKind } from "../../lib/detect";
import { useApp } from "../../lib/store";
import { useT } from "../../lib/i18n";
import { useL } from "../../lib/l";
import { openExternal } from "../../lib/open";
import { addToCase } from "../../lib/task";
import { Chip, Spinner } from "../../components/ui";
import { Insights } from "./Insights";
import { Lookup } from "./Lookup";

export type Hit = {
  site: string;
  name: string;
  url: string;
  confidence: number;
  verified?: boolean;
  retried?: boolean;
  tags?: string[];
  profile?: {
    name?: string;
    bio?: string;
    avatar?: string;
    links?: string[];
    emails?: string[];
    location?: string;
    created?: string;
    followers?: string;
    website?: string;
    username?: string;
  };
};

type Profile = "quick" | "standard" | "deep";
type Group = "confirmed" | "probable" | "possible" | "other";
type Why = { kind: string; w: number; detail: string };

interface Run {
  query: string;
  kind: QueryKind;
  total: number;
  done: number;
  found: number;
  unknown: number;
  phase: "scan" | "retry" | "done";
  elapsed: number;
}

export interface Identity {
  groups: Record<Group, { key: string; name: string; url: string; score: number; why: Why[]; face: boolean; display?: string }[]>;
  summary: { names: string[]; locations: string[]; emails: string[]; links: string[]; bios: string[] };
  pivots: { usernames: { value: string; seen_on: string[] }[]; emails: string[]; domains: string[] };
  ai: { id: string; verdict: string; reason: string; provider: string }[];
  faces: number;
  avatars: number;
}

function tier(h: Hit): "strong" | "likely" | "weak" {
  if (h.confidence >= 0.9) return "strong";
  if (h.confidence >= 0.75) return "likely";
  return "weak";
}

export function PersonIntel({ onActivity }: { onActivity: (busy: boolean) => void }) {
  const t = useT();
  const L = useL();
  const lang = useApp((s) => s.lang);
  const engine = useApp((s) => s.engine);
  const takeIntent = useApp((s) => s.takeIntent);
  const intent = useApp((s) => s.intent);
  const [q, setQ] = useState("");
  const [profile, setProfile] = useState<Profile>("standard");
  const [run, setRun] = useState<Run | null>(null);
  const [hits, setHits] = useState<Hit[]>([]);
  const [unknown, setUnknown] = useState<EngineEvent[]>([]);
  const [busy, setBusy] = useState(false);
  const [selected, setSelected] = useState<Hit | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [identity, setIdentity] = useState<Identity | null>(null);
  const [idBusy, setIdBusy] = useState<string | null>(null);
  const [view, setView] = useState<"identity" | "confidence">("confidence");
  const [toast, setToast] = useState<string | null>(null);
  const cancelRef = useRef<() => void>(() => {});
  const kind = detect(q);

  const flash = (m: string) => {
    setToast(m);
    setTimeout(() => setToast(null), 2800);
  };

  const resolve = async (list: Hit[], seed: string) => {
    if (!list.length) return;
    setIdBusy(L("reading profile photos", "profil fotoğrafları okunuyor"));
    const job = backend.run("identity.resolve", { accounts: list, seed, use_ai: true }, (ev) => {
      if (ev.type === "identity.progress")
        setIdBusy(
          ev.stage === "avatars"
            ? `${L("faces & photos", "yüzler ve fotoğraflar")} ${ev.done}/${ev.total}`
            : ev.stage === "ai"
              ? L("AI adjudication", "AI değerlendirmesi")
              : L("weighing evidence", "kanıtlar tartılıyor"),
        );
      if (ev.type === "identity.result") {
        setIdentity(ev as unknown as Identity);
        setView("identity");
      }
    });
    await job.done;
    setIdBusy(null);
  };

  const start = async (override?: string) => {
    const query = (override ?? q).trim();
    if (!query || busy || engine !== "ready") return;
    const k = detect(query);
    if (override !== undefined) setQ(query);
    setError(null);
    setHits([]);
    setUnknown([]);
    setSelected(null);
    setIdentity(null);
    setView("confidence");
    setRun({ query, kind: k, total: 0, done: 0, found: 0, unknown: 0, phase: "scan", elapsed: 0 });
    if (k !== "username") return; // every other kind renders <Lookup/>
    setBusy(true);
    onActivity(true);
    const username = query.replace(/^@/, "");
    const found: Hit[] = [];
    const job = backend.run("username.scan", { username, profile }, (ev) => {
      switch (ev.type) {
        case "start":
          setRun((r) => r && { ...r, total: ev.total });
          break;
        case "progress":
          setRun((r) => r && { ...r, done: ev.done, found: ev.found, unknown: ev.unknown, elapsed: ev.elapsed });
          break;
        case "phase":
          setRun((r) => r && { ...r, phase: "retry" });
          break;
        case "result":
          found.push(ev as unknown as Hit);
          setHits((h) => [...h, ev as unknown as Hit]);
          break;
        case "unknown":
          setUnknown((u) => [...u, ev]);
          break;
        case "done":
          setRun((r) => r && { ...r, done: ev.done, found: ev.found, unknown: ev.unknown, elapsed: ev.elapsed, phase: "done" });
          break;
        case "error":
          setError(ev.message);
          break;
      }
    });
    cancelRef.current = job.cancel;
    await job.done;
    setBusy(false);
    onActivity(false);
    setRun((r) => r && { ...r, phase: "done" });
    if (found.length) resolve(found, username);
  };

  // hand-off from other modules ("investigate this handle / e-mail")
  useEffect(() => {
    const p = takeIntent("person");
    if (p?.query) {
      setQ(p.query);
      if (p.autostart) setTimeout(() => start(p.query), 30);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [intent]);

  const grouped = useMemo(() => {
    const g = { strong: [] as Hit[], likely: [] as Hit[], weak: [] as Hit[] };
    for (const h of [...hits].sort((a, b) => b.confidence - a.confidence)) g[tier(h)].push(h);
    return g;
  }, [hits]);

  const idGroups = useMemo(() => {
    const byUrl = new Map(hits.map((h) => [h.url, h]));
    const out: Record<Group, (Hit & { why?: Why[]; face?: boolean })[]> = { confirmed: [], probable: [], possible: [], other: [] };
    if (!identity) return out;
    (Object.keys(out) as Group[]).forEach((g) => {
      for (const it of identity.groups[g] || []) {
        const h = byUrl.get(it.url) || byUrl.get(it.key);
        if (h) out[g].push({ ...h, why: it.why, face: it.face });
      }
    });
    return out;
  }, [identity, hits]);

  const whyFor = (h: Hit | null) => {
    if (!h || !identity) return null;
    for (const g of Object.keys(identity.groups) as Group[]) {
      const it = identity.groups[g].find((x) => x.url === h.url);
      if (it) return { group: g, ...it };
    }
    return null;
  };

  const saveCase = async () => {
    if (!run) return;
    const seed = run.query.replace(/^@/, "");
    const groupOf = (h: Hit) => whyFor(h)?.group ?? tier(h);
    const nodes: any[] = [{ kind: "username", value: seed, data: { seed: true } }];
    const edges: any[] = [];
    const person = identity?.summary.names[0];
    if (person) nodes.push({ kind: "person", value: person, data: { names: identity!.summary.names, locations: identity!.summary.locations } });
    for (const h of hits) {
      const g = groupOf(h);
      nodes.push({ kind: "account", value: h.url, label: `${h.name} · ${g}`, data: { url: h.url, site: h.name, group: g, confidence: h.confidence, ...h.profile } });
      edges.push({ src: `username:${seed}`, dst: `account:${h.url}`, kind: "found" });
      if (person && (g === "confirmed" || g === "probable"))
        edges.push({ src: `person:${person}`, dst: `account:${h.url}`, kind: g === "confirmed" ? "owns" : "probably_owns" });
      for (const e of h.profile?.emails ?? []) {
        nodes.push({ kind: "email", value: e.toLowerCase() });
        edges.push({ src: `account:${h.url}`, dst: `email:${e.toLowerCase()}`, kind: "lists" });
      }
      if (h.profile?.location) {
        nodes.push({ kind: "location", value: h.profile.location });
        edges.push({ src: `account:${h.url}`, dst: `location:${h.profile.location}`, kind: "located_at" });
      }
    }
    const res = await addToCase(`@${seed}`, nodes, edges);
    if (res) flash(L(`Saved to case #${res.id} (+${res.nodes} items)`, `Dava #${res.id} dosyasına kaydedildi (+${res.nodes} öğe)`));
  };

  const watch = async () => {
    if (!run) return;
    const kindMap: Partial<Record<QueryKind, string>> = { username: "username", email: "email", domain: "domain", url: "url" };
    const k = kindMap[run.kind];
    if (!k) return;
    await backend.call("monitor.add", { kind: k, target: run.query.replace(/^@/, ""), baseline: false });
    flash(L("Added to Monitoring — new findings will show up there", "Takibe eklendi — yeni bulgular Takip ekranında görünecek"));
  };

  const pct = run && run.total ? Math.min(100, (run.done / run.total) * 100) : 0;
  const isUser = run?.kind === "username";

  return (
    <div className="person">
      <header className="person__head">
        <div className="person__title">
          <span className="label">
            {t("case")} · {new Date().toLocaleDateString(lang === "tr" ? "tr-TR" : "en-GB", { day: "2-digit", month: "short", year: "numeric" })}
          </span>
          <h1 className="display person__h1">
            {run ? run.query : t("mod.person")}
            {run && <em> — {KIND_LABEL[run.kind][lang].toLowerCase()}</em>}
          </h1>
        </div>
        <form
          className="search"
          onSubmit={(e) => {
            e.preventDefault();
            start();
          }}
        >
          <label className="sr-only" htmlFor="q">
            {t("search.placeholder")}
          </label>
          <div className="search__field">
            <input
              id="q"
              className="search__input"
              value={q}
              onChange={(e) => setQ(e.target.value)}
              placeholder={t("search.placeholder")}
              autoComplete="off"
              spellCheck={false}
              autoFocus
            />
            {q.trim() && (
              <span className="search__kind mono" title={t("search.detected")}>
                {KIND_LABEL[kind][lang]}
              </span>
            )}
          </div>
          <div className={`seg seg--lg ${kind !== "username" && q.trim() ? "is-dim" : ""}`} role="group" aria-label="Scan depth">
            {(["quick", "standard", "deep"] as Profile[]).map((p) => (
              <button type="button" key={p} className={`seg__btn ${profile === p ? "is-on" : ""}`} onClick={() => setProfile(p)}>
                {t(`profile.${p}` as any)}
                <span className="seg__count">{engine === "ready" ? fmtCount(p) : ""}</span>
              </button>
            ))}
          </div>
          {busy ? (
            <button type="button" className="btn btn--ghost" onClick={() => cancelRef.current()}>
              <Square size={14} aria-hidden="true" /> {t("search.stop")}
            </button>
          ) : (
            <button type="submit" className="btn btn--accent" disabled={!q.trim() || engine !== "ready"}>
              {t("search.run")} <CornerDownLeft size={14} aria-hidden="true" />
            </button>
          )}
        </form>
      </header>

      {run && isUser && (
        <section className="scanbar" aria-label="Scan status">
          <div className="scanbar__state">
            <span className={`live ${busy || idBusy ? "is-live" : ""}`} aria-hidden="true" />
            <span className="mono">{run.phase === "retry" ? "RETRY QUEUE" : run.phase === "done" ? (idBusy ? "RESOLVING" : "COMPLETE") : "SCANNING"}</span>
          </div>
          <div className="scanbar__track" role="progressbar" aria-valuenow={Math.round(pct)} aria-valuemin={0} aria-valuemax={100}>
            <div className="scanbar__fill" style={{ transform: `scaleX(${pct / 100})` }} />
            {(busy || idBusy) && <div className="scanbar__shimmer" />}
          </div>
          <div className="scanbar__stats mono">
            <span>
              <b>{run.total.toLocaleString()}</b> {t("sites")}
            </span>
            <span>
              <b>{run.done.toLocaleString()}</b> {t("checked")}
            </span>
            <span className="is-accent">
              <b>{hits.length}</b> {t("hits")}
            </span>
            <span>
              <b>{unknown.length || run.unknown}</b> {run.phase === "done" ? t("unresolved") : t("retry")}
            </span>
            <span>{run.elapsed}s</span>
          </div>
          {run.phase === "done" && (
            <div className="scanbar__actions">
              {idBusy && <Spinner label={idBusy} />}
              <div className="seg" role="group">
                <button className={`seg__btn ${view === "identity" ? "is-on" : ""}`} disabled={!identity} onClick={() => setView("identity")}>
                  {L("identity", "kimlik")}
                </button>
                <button className={`seg__btn ${view === "confidence" ? "is-on" : ""}`} onClick={() => setView("confidence")}>
                  {L("confidence", "güven")}
                </button>
              </div>
              <button className="btn btn--ghost btn--sm" onClick={saveCase} disabled={!hits.length}>
                <FolderPlus size={14} aria-hidden="true" /> {L("Save to case", "Davaya kaydet")}
              </button>
              <button className="btn btn--ghost btn--sm" onClick={watch}>
                <BellPlus size={14} aria-hidden="true" /> {L("Watch", "Takip et")}
              </button>
            </div>
          )}
        </section>
      )}

      {error && <div className="alert mono">{error}</div>}
      <AnimatePresence>
        {toast && (
          <motion.div className="toast" role="status" initial={{ opacity: 0, y: 12 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0, y: 12 }}>
            {toast}
          </motion.div>
        )}
      </AnimatePresence>

      {!run ? (
        <Empty />
      ) : !isUser ? (
        <Lookup key={run.query + run.kind} query={run.query} kind={run.kind} onActivity={onActivity} onWatch={watch} onFlash={flash} />
      ) : (
        <>
          <div className="person__body">
            {view === "identity" && identity ? (
              <section className="clusters clusters--4" aria-label="Identity">
                {(["confirmed", "probable", "possible", "other"] as Group[]).map((g) => (
                  <div key={g} className={`cluster cluster--${g}`}>
                    <div className="cluster__head">
                      <span className="label">{groupLabel(g, L)}</span>
                      <span className="display cluster__n">{idGroups[g].length}</span>
                    </div>
                    <p className="cluster__hint">{groupHint(g, L)}</p>
                    <div className="cluster__list">
                      {idGroups[g].map((h) => (
                        <HitCard key={h.url} h={h} on={selected?.url === h.url} onSelect={() => setSelected(h)} face={h.face} why={h.why?.[0]?.detail} />
                      ))}
                    </div>
                  </div>
                ))}
              </section>
            ) : (
              <section className="clusters" aria-label="Results">
                {(["strong", "likely", "weak"] as const).map((k) => (
                  <div key={k} className={`cluster cluster--${k}`}>
                    <div className="cluster__head">
                      <span className="label">{t(`found.${k}` as any)}</span>
                      <span className="display cluster__n">{grouped[k].length}</span>
                    </div>
                    <div className="cluster__list">
                      <AnimatePresence initial={false}>
                        {grouped[k].map((h) => (
                          <HitCard key={h.url} h={h} on={selected?.url === h.url} onSelect={() => setSelected(h)} />
                        ))}
                      </AnimatePresence>
                    </div>
                  </div>
                ))}
              </section>
            )}
            <Evidence h={selected} why={whyFor(selected)} />
          </div>
          {run.phase === "done" && !busy && (
            <Insights seed={run.query.replace(/^@/, "")} hits={hits} unknown={unknown} identity={identity} onInvestigate={(v) => start(v)} />
          )}
        </>
      )}
    </div>
  );
}

export function groupLabel(g: Group, L: (a: string, b: string) => string) {
  return {
    confirmed: L("Same person", "Kesin aynı kişi"),
    probable: L("Probably", "Muhtemelen"),
    possible: L("Same handle only", "Yalnızca aynı ad"),
    other: L("Other namesakes", "Diğer adaşlar"),
  }[g];
}
function groupHint(g: Group, L: (a: string, b: string) => string) {
  return {
    confirmed: L("face, photo, links or shared e-mail tie these together", "yüz, fotoğraf, bağlantı veya ortak e-posta ile bağlı"),
    probable: L("name, bio or location match — nothing contradicts", "ad, biyografi veya konum uyuşuyor; çelişki yok"),
    possible: L("account exists, no evidence either way", "hesap var; lehte ya da aleyhte kanıt yok"),
    other: L("different face or name: someone else", "farklı yüz veya ad: başka biri"),
  }[g];
}

let counts: Record<string, number> | null = null;
function fmtCount(p: Profile) {
  if (!counts) counts = useApp.getState().health?.sites ?? null;
  const n = counts?.[p];
  return n ? n.toLocaleString() : "";
}

function Monogram({ name, src }: { name: string; src?: string }) {
  const [bad, setBad] = useState(false);
  const letters = name.replace(/[^\p{L}\p{N}]/gu, "").slice(0, 2).toUpperCase() || "?";
  if (src && !bad) return <img className="mono-av" src={src} alt="" loading="lazy" referrerPolicy="no-referrer" onError={() => setBad(true)} />;
  return (
    <span className="mono-av mono-av--txt mono" aria-hidden="true">
      {letters}
    </span>
  );
}

function HitCard({ h, on, onSelect, face, why }: { h: Hit; on: boolean; onSelect: () => void; face?: boolean; why?: string }) {
  const t = useT();
  return (
    <motion.button
      layout="position"
      initial={{ opacity: 0, y: 8, scale: 0.98 }}
      animate={{ opacity: 1, y: 0, scale: 1 }}
      exit={{ opacity: 0 }}
      transition={{ duration: 0.32, ease: [0.22, 1, 0.36, 1] }}
      className={`hit ${on ? "is-on" : ""}`}
      onClick={onSelect}
    >
      <Monogram name={h.name} src={h.profile?.avatar} />
      <span className="hit__main">
        <span className="hit__name">
          {h.name}
          {face && <ScanFace size={12} className="hit__face" aria-label="face" />}
        </span>
        <span className="hit__url mono">{safeHost(h.url)}</span>
      </span>
      <span className="hit__conf mono">
        {h.confidence.toFixed(2)}
        {h.verified && <BadgeCheck size={13} aria-label={t("verified")} />}
      </span>
      {why ? <span className="hit__bio hit__why">{why}</span> : h.profile?.bio && <span className="hit__bio">{h.profile.bio}</span>}
    </motion.button>
  );
}

function Evidence({ h, why }: { h: Hit | null; why: (Identity["groups"]["confirmed"][number] & { group: Group }) | null }) {
  const L = useL();
  const goWith = useApp((s) => s.goWith);
  if (!h)
    return (
      <aside className="evidence evidence--empty">
        <span className="label">{L("Evidence", "Kanıt")}</span>
        <p className="display evidence__lead">{L("Select a result to inspect its evidence.", "Ayrıntıları görmek için bir sonuç seç.")}</p>
      </aside>
    );
  const p = h.profile || {};
  const rows: [string, React.ReactNode][] = [
    ["name", p.name],
    ["location", p.location],
    ["created", p.created],
    ["followers", p.followers],
    ["bio", p.bio],
  ];
  return (
    <aside className="evidence" aria-label="Evidence">
      <span className="label">
        {L("Evidence", "Kanıt")} · {h.name}
      </span>
      {p.avatar && <img className="evidence__avatar" src={p.avatar} alt="" referrerPolicy="no-referrer" />}
      <p className="display evidence__lead">
        {why
          ? groupLabel(why.group, L)
          : h.verified
            ? L("Account exists — passed the decoy-name check.", "Hesap mevcut, sahte isim kontrolü geçti.")
            : L("Account appears to exist.", "Hesap mevcut görünüyor.")}
      </p>
      {why && why.why.length > 0 && (
        <ul className="whylist">
          {why.why.map((w, i) => (
            <li key={i} className={w.w > 0 ? "is-pos" : w.w < 0 ? "is-neg" : ""}>
              <span className="mono whylist__k">{w.kind}</span> {w.detail}
            </li>
          ))}
        </ul>
      )}
      <dl className="facts">
        {rows
          .filter(([, v]) => v)
          .map(([k, v]) => (
            <FactPair key={k} k={k} v={v} />
          ))}
        {p.emails?.length ? (
          <>
            <dt>emails</dt>
            <dd className="facts__links">
              {p.emails.map((e) => (
                <button key={e} className="linklike mono" onClick={() => goWith("person", { query: e, autostart: true })}>
                  {e}
                </button>
              ))}
            </dd>
          </>
        ) : null}
        {p.links?.length ? (
          <>
            <dt>links</dt>
            <dd className="facts__links">
              {p.links.map((l) => (
                <button key={l} className="linklike mono" onClick={() => openExternal(l)}>
                  {l.replace(/^https?:\/\//, "")}
                </button>
              ))}
            </dd>
          </>
        ) : null}
        <dt>confidence</dt>
        <dd className="mono">{h.confidence.toFixed(2)}</dd>
      </dl>
      <div className="evidence__actions">
        <button className="btn btn--accent" onClick={() => openExternal(h.url)}>
          {L("Open profile", "Profili aç")} <ArrowUpRight size={14} aria-hidden="true" />
        </button>
        {p.avatar && (
          <button className="btn btn--ghost btn--sm" onClick={() => goWith("image", { url: p.avatar })}>
            {L("Reverse-search photo", "Fotoğrafı ara")}
          </button>
        )}
      </div>
      {h.tags?.length ? (
        <div className="chips">
          {h.tags.slice(0, 6).map((x) => (
            <Chip key={x}>{x}</Chip>
          ))}
        </div>
      ) : null}
    </aside>
  );
}

function FactPair({ k, v }: { k: string; v: React.ReactNode }) {
  return (
    <>
      <dt>{k}</dt>
      <dd>{v}</dd>
    </>
  );
}

function Empty() {
  const t = useT();
  const L = useL();
  const goWith = useApp((s) => s.goWith);
  return (
    <section className="empty">
      <h2 className="display empty__title">{t("empty.title")}</h2>
      <p className="empty__body">{t("empty.body")}</p>
      <div className="empty__try">
        <span className="label">{L("Try", "Dene")}</span>
        {["torvalds", "Linus Torvalds", "kernel.org", "1.1.1.1", "+14155552671"].map((x) => (
          <button key={x} className="chip chip--btn" onClick={() => goWith("person", { query: x, autostart: false })}>
            {x}
          </button>
        ))}
      </div>
    </section>
  );
}

function safeHost(u: string) {
  try {
    const x = new URL(u);
    return x.hostname.replace(/^www\./, "") + (x.pathname.length > 1 ? x.pathname : "");
  } catch {
    return u;
  }
}
