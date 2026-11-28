import { useEffect, useRef, useState } from "react";
import { motion } from "motion/react";
import { Bot, Network, Play, Square } from "lucide-react";
import type { EngineEvent } from "../../lib/backend";
import { useApp } from "../../lib/store";
import { useL } from "../../lib/l";
import { useTask } from "../../lib/task";
import { openExternal } from "../../lib/open";
import { Chip, Page, PageHead, Panel, Seg, Spinner, Toggle } from "../../components/ui";

const EXAMPLES_EN = [
  "find everything on torvalds",
  "who is behind @someone — check github and reddit too",
  "find jane doe from izmir, her mail is jane.doe@example.com",
];
const EXAMPLES_TR = [
  "torvalds hakkında her şeyi bul",
  "İzmir'de yaşayan Ahmet Yılmaz isimli kişiyi bul, numarası 0532 000 00 00",
  "jane.doe@example.com adresinin sahibini ve sızıntılarını bul",
];

export function Autopilot({ onActivity }: { onActivity: (b: boolean) => void }) {
  const L = useL();
  const lang = useApp((s) => s.lang);
  const takeIntent = useApp((s) => s.takeIntent);
  const intent = useApp((s) => s.intent);
  const setCase = useApp((s) => s.setCase);
  const go = useApp((s) => s.go);
  const { run, busy, cancel, error } = useTask();
  const [text, setText] = useState("");
  const [depth, setDepth] = useState<"1" | "2" | "3">("2");
  const [profile, setProfile] = useState<"quick" | "standard">("quick");
  const [useAi, setUseAi] = useState(true);
  const [log, setLog] = useState<EngineEvent[]>([]);
  const [accounts, setAccounts] = useState<EngineEvent[]>([]);
  const [progress, setProgress] = useState<any>(null);
  const logRef = useRef<HTMLOListElement>(null);

  const start = async (t = text) => {
    if (!t.trim()) return;
    setLog([]);
    setAccounts([]);
    setProgress(null);
    onActivity(true);
    await run("autopilot.run", { text: t, depth: Number(depth), profile, use_ai: useAi, lang }, (e) => {
      if (e.type === "auto.account") setAccounts((a) => [...a, e]);
      else if (e.type === "auto.progress") setProgress(e);
      else setLog((l) => [...l, e]);
    });
    onActivity(false);
  };

  useEffect(() => {
    const p = takeIntent("autopilot");
    if (p?.text) {
      setText(p.text);
      if (p.autostart) start(p.text);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [intent]);
  useEffect(() => {
    logRef.current?.scrollTo({ top: logRef.current.scrollHeight, behavior: "smooth" });
  }, [log]);

  const plan = log.find((e) => e.type === "auto.plan");
  const identity = [...log].reverse().find((e) => e.type === "auto.identity");
  const done = log.find((e) => e.type === "auto.done");
  const summary = done?.summary;

  return (
    <Page>
      <PageHead
        label={L("Autopilot", "Otopilot")}
        title={L("Describe the target. CORVID runs the case.", "Hedefi anlat. Davayı CORVID yürütsün.")}
        sub={L(
          "Plain language in, investigation out: it extracts seeds, runs the right modules, resolves identity, follows new handles/e-mails/domains it discovers, saves everything to a case and writes a summary.",
          "Düz cümle yaz, soruşturma çıksın: ipuçlarını ayıklar, doğru modülleri çalıştırır, kimliği çözümler, bulduğu yeni kullanıcı adı/e-posta/alan adlarını takip eder, her şeyi bir davaya kaydeder ve özet yazar.",
        )}
      />
      <div className="auto">
        <section className="auto__input">
          <textarea
            className="auto__text"
            value={text}
            onChange={(e) => setText(e.target.value)}
            placeholder={L("e.g. find everything on @handle, she lives in Izmir and her mail is …", "ör. @kullanici hakkında her şeyi bul, İzmir'de yaşıyor, e-postası …")}
            onKeyDown={(e) => e.key === "Enter" && (e.ctrlKey || e.metaKey) && start()}
          />
          <div className="auto__examples">
            {(lang === "tr" ? EXAMPLES_TR : EXAMPLES_EN).map((x) => (
              <button key={x} className="chip chip--btn" onClick={() => setText(x)}>
                {x}
              </button>
            ))}
          </div>
          <div className="auto__opts">
            <span className="label">{L("pivot depth", "takip derinliği")}</span>
            <Seg value={depth} onChange={setDepth} options={[{ id: "1", label: "1" }, { id: "2", label: "2" }, { id: "3", label: "3" }]} />
            <span className="label">{L("scan", "tarama")}</span>
            <Seg value={profile} onChange={setProfile} options={[{ id: "quick", label: L("quick", "hızlı") }, { id: "standard", label: L("standard", "standart") }]} />
            <Toggle on={useAi} onChange={setUseAi} label={L("AI adjudication & summary", "AI değerlendirmesi ve özet")} />
            <span className="grow" />
            {busy ? (
              <button className="btn btn--ghost" onClick={cancel}>
                <Square size={14} aria-hidden="true" /> {L("Stop", "Durdur")}
              </button>
            ) : (
              <button className="btn btn--accent" onClick={() => start()} disabled={!text.trim()}>
                <Play size={14} aria-hidden="true" /> {L("Run", "Başlat")}
              </button>
            )}
          </div>
          {error && <div className="alert mono">{error}</div>}
        </section>

        {(plan || busy) && (
          <div className="auto__body">
            <Panel title={L("Agent log", "Ajan günlüğü")} className="auto__log">
              {plan && (
                <div className="auto__plan">
                  {plan.seeds.map((s: any) => (
                    <Chip key={s.kind + s.value} tone="accent">
                      {s.kind}: {s.value}
                    </Chip>
                  ))}
                  {plan.location && <Chip>📍 {plan.location}</Chip>}
                </div>
              )}
              <ol className="agentlog" ref={logRef}>
                {log.map((e, i) => (
                  <LogLine key={i} e={e} />
                ))}
                {busy && progress && (
                  <li className="agentlog__i mono small muted">
                    @{progress.seed} · {progress.done}/{progress.total}
                  </li>
                )}
                {busy && (
                  <li>
                    <Spinner label={L("working", "çalışıyor")} />
                  </li>
                )}
              </ol>
            </Panel>
            <div className="auto__results">
              {summary && !summary.error && (
                <motion.section className="dossier" initial={{ opacity: 0, y: 10 }} animate={{ opacity: 1, y: 0 }}>
                  <span className="label">
                    <Bot size={12} /> {L("Case summary", "Dava özeti")} · {summary.provider} · {L("confidence", "güven")} {summary.confidence}
                  </span>
                  <h2 className="display dossier__h">{summary.headline}</h2>
                  {String(summary.summary || "")
                    .split(/\n+/)
                    .map((p: string, i: number) => (
                      <p key={i}>{p}</p>
                    ))}
                  {summary.key_facts?.length > 0 && (
                    <ul className="dossier__facts">
                      {summary.key_facts.map((f: string, i: number) => (
                        <li key={i}>{f}</li>
                      ))}
                    </ul>
                  )}
                  {summary.next_steps?.length > 0 && (
                    <>
                      <span className="label">{L("Next steps", "Sonraki adımlar")}</span>
                      <ul className="dossier__facts">
                        {summary.next_steps.map((f: string, i: number) => (
                          <li key={i}>{f}</li>
                        ))}
                      </ul>
                    </>
                  )}
                </motion.section>
              )}
              {summary?.error && <p className="muted small">AI: {summary.error}</p>}
              {done && (
                <Panel title={L("Result", "Sonuç")}>
                  <div className="kpis">
                    <div className="kpi">
                      <span className="display kpi__n">{done.seeds_run}</span>
                      <span className="label">{L("seeds run", "ipucu işlendi")}</span>
                    </div>
                    <div className="kpi">
                      <span className="display kpi__n">{done.accounts}</span>
                      <span className="label">{L("accounts", "hesap")}</span>
                    </div>
                    <div className="kpi">
                      <span className="display kpi__n">{done.breaches}</span>
                      <span className="label">{L("breaches", "sızıntı")}</span>
                    </div>
                    <div className="kpi">
                      <span className="display kpi__n">{done.elapsed}s</span>
                      <span className="label">{L("elapsed", "süre")}</span>
                    </div>
                  </div>
                  <button
                    className="btn btn--accent"
                    onClick={() => {
                      setCase(done.case_id);
                      go("board");
                    }}
                  >
                    <Network size={14} aria-hidden="true" /> {L(`Open case #${done.case_id}`, `Dava #${done.case_id} dosyasını aç`)}
                  </button>
                </Panel>
              )}
              {identity && (
                <Panel title={L("Identity", "Kimlik")} meta={`${identity.faces} ${L("face matches", "yüz eşleşmesi")}`}>
                  <p className="display big">{identity.summary.names[0] || "—"}</p>
                  {identity.summary.locations.length > 0 && <p className="muted">📍 {identity.summary.locations.join(" · ")}</p>}
                  <div className="idsum">
                    {(["confirmed", "probable", "possible", "other"] as const).map((g) => (
                      <div key={g} className={`idsum__g idsum__g--${g}`}>
                        <span className="display">{identity.groups[g].length}</span>
                        <span className="label">{({ confirmed: L("same person", "aynı kişi"), probable: L("probable", "muhtemel"), possible: L("handle only", "yalnız ad"), other: L("namesakes", "adaşlar") } as any)[g]}</span>
                      </div>
                    ))}
                  </div>
                  <ul className="mini-acc">
                    {identity.groups.confirmed.concat(identity.groups.probable).slice(0, 24).map((a: any) => (
                      <li key={a.url}>
                        <button className="linklike" onClick={() => openExternal(a.url)}>
                          {a.name}
                        </button>
                        <span className="muted small">{a.why?.[0]?.detail}</span>
                      </li>
                    ))}
                  </ul>
                </Panel>
              )}
              {!identity && accounts.length > 0 && (
                <Panel title={L("Accounts so far", "Şu ana kadarki hesaplar")} meta={accounts.length}>
                  <ul className="mini-acc">
                    {accounts.slice(-30).map((a, i) => (
                      <li key={i}>
                        <button className="linklike" onClick={() => openExternal(a.url)}>
                          {a.name}
                        </button>
                        <span className="mono muted small">{a.seed}</span>
                      </li>
                    ))}
                  </ul>
                </Panel>
              )}
            </div>
          </div>
        )}
      </div>
    </Page>
  );
}

function LogLine({ e }: { e: EngineEvent }) {
  const L = useL();
  let body: React.ReactNode = null;
  switch (e.type) {
    case "auto.plan":
      body = L(`plan: ${e.seeds.length} seed(s), depth ${e.depth}, case #${e.case_id}`, `plan: ${e.seeds.length} ipucu, derinlik ${e.depth}, dava #${e.case_id}`);
      break;
    case "auto.step":
      body =
        e.status === "running" ? (
          <>
            ▸ {e.seed.kind} <b>{e.seed.value}</b> <span className="muted">(d{e.depth})</span>
          </>
        ) : (
          <span className="muted">
            ✓ {e.seed.value}: {e.found} {L("findings", "bulgu")}
          </span>
        );
      break;
    case "auto.pivot":
      body = (
        <>
          ↳ {L("new leads from", "yeni ipuçları:")} {e.from}: {e.pivots.usernames.map((u: any) => "@" + u.value).concat(e.pivots.emails).slice(0, 6).join(", ")}
        </>
      );
      break;
    case "auto.leaks":
      body = `${e.seed}: ${e.breaches.length} ${L("breaches", "sızıntı")}${e.stealers ? `, ${e.stealers} stealer` : ""}`;
      break;
    case "auto.web":
      body = `${e.seed}: ${e.results.length} ${L("web results", "web sonucu")}`;
      break;
    case "auto.identity":
      body = L(`identity: ${e.groups.confirmed.length} confirmed, ${e.groups.probable.length} probable`, `kimlik: ${e.groups.confirmed.length} kesin, ${e.groups.probable.length} muhtemel`);
      break;
    case "auto.stage":
      body = e.stage === "summary" ? L("writing case summary…", "dava özeti yazılıyor…") : L("final identity resolution…", "son kimlik çözümlemesi…");
      break;
    case "auto.done":
      body = <b>{L(`done in ${e.elapsed}s`, `${e.elapsed} sn'de tamamlandı`)}</b>;
      break;
    case "auto.domain":
      body = `${e.seed}: ${L("domain profiled", "alan adı incelendi")}`;
      break;
    case "error":
      body = <span className="danger">{e.message}</span>;
      break;
    default:
      return null;
  }
  return <li className={`agentlog__i agentlog__i--${e.type.replace(".", "-")}`}>{body}</li>;
}
