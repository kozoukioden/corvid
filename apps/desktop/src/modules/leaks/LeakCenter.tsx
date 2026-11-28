import { useEffect, useMemo, useState } from "react";
import { motion } from "motion/react";
import { KeyRound, ShieldAlert } from "lucide-react";
import type { EngineEvent } from "../../lib/backend";
import { useApp } from "../../lib/store";
import { useL, fmtNum } from "../../lib/l";
import { addToCase, useTask } from "../../lib/task";
import { Chip, Empty, Ext, Field, Meter, Page, PageHead, Panel, Spinner, levelTone } from "../../components/ui";

const SENSITIVE = new Set(["passwords", "password hints", "phone numbers", "physical addresses", "dates of birth", "government issued ids", "credit cards", "partial credit card data", "security questions and answers", "bank account numbers", "auth tokens"]);

export function LeakCenter() {
  const L = useL();
  const lang = useApp((s) => s.lang);
  const takeIntent = useApp((s) => s.takeIntent);
  const intent = useApp((s) => s.intent);
  const { run, busy, error, cancel } = useTask();
  const [q, setQ] = useState("");
  const [events, setEvents] = useState<EngineEvent[]>([]);
  const [filter, setFilter] = useState<string | null>(null);
  const [saved, setSaved] = useState<string | null>(null);

  const go = async (query?: string) => {
    const v = (query ?? q).trim();
    if (!v) return;
    if (query) setQ(v);
    setEvents([]);
    setFilter(null);
    setSaved(null);
    await run("leaks.check", { query: v }, (e) => setEvents((x) => [...x, e]));
  };

  useEffect(() => {
    const p = takeIntent("leaks");
    if (p?.query) {
      setQ(p.query);
      if (p.autostart) go(p.query);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [intent]);

  const start = events.find((e) => e.type === "leaks.start");
  const sources = events.filter((e) => e.type === "leaks.source");
  const breaches = events.filter((e) => e.type === "leaks.breach");
  const stealers = events.filter((e) => e.type === "leaks.stealer");
  const summary = events.find((e) => e.type === "leaks.summary");
  const domain = events.find((e) => e.type === "leaks.domain");
  const shown = useMemo(() => (filter ? breaches.filter((b) => (b.data || []).includes(filter)) : breaches), [breaches, filter]);

  const save = async () => {
    const kind = start?.kind || "email";
    const nodes: any[] = [{ kind, value: start?.query }];
    const edges: any[] = [];
    for (const b of breaches) {
      nodes.push({ kind: "breach", value: b.name, data: { date: b.date, data: b.data, domain: b.domain, records: b.records } });
      edges.push({ src: `${kind}:${start?.query}`, dst: `breach:${b.name}`, kind: "exposed_in" });
    }
    for (const s of stealers) {
      const v = `${s.date} ${s.computer || ""}`.trim();
      nodes.push({ kind: "stealer", value: v, data: s });
      edges.push({ src: `${kind}:${start?.query}`, dst: `stealer:${v}`, kind: "infected" });
    }
    const r = await addToCase(start?.query || "leaks", nodes, edges);
    if (r) setSaved(L(`Saved to case #${r.id}`, `Dava #${r.id} dosyasına kaydedildi`));
  };

  return (
    <Page>
      <PageHead
        label={L("Leak Center", "Sızıntı Merkezi")}
        title={start ? start.query : L("Which breaches expose you?", "Hangi sızıntılarda varsın?")}
        sub={L(
          "E-mail, username or domain. Sources: XposedOrNot, LeakCheck, Hudson Rock (infostealers), Have I Been Pwned. Only metadata — never passwords.",
          "E-posta, kullanıcı adı veya alan adı. Kaynaklar: XposedOrNot, LeakCheck, Hudson Rock (bilgi hırsızları), Have I Been Pwned. Yalnızca üst veri — asla şifre gösterilmez.",
        )}
      >
        <Field value={q} onChange={setQ} onSubmit={() => go()} busy={busy} onStop={cancel} placeholder="name@mail.com · handle · company.com" cta={L("Check", "Kontrol et")} autoFocus />
      </PageHead>
      {error && <div className="alert mono">{error}</div>}
      {!start && !busy ? (
        <div className="page__split">
          <Empty
            title={L("Breaches are permanent. Knowing is the first fix.", "Sızıntılar kalıcıdır. Bilmek ilk adımdır.")}
            body={L(
              "CORVID merges several breach databases, deduplicates them, and tells you exactly which data classes leaked and how risky that is.",
              "CORVID birden çok sızıntı veritabanını birleştirir, tekrarları ayıklar ve hangi veri türlerinin sızdığını ve bunun ne kadar riskli olduğunu söyler.",
            )}
          />
          <PasswordCheck />
        </div>
      ) : (
        <div className="leak">
          <div className="leak__top">
            <Panel title={L("Sources", "Kaynaklar")}>
              <ul className="sources">
                {sources.map((s) => (
                  <li key={s.source}>
                    <span>{s.source}</span>
                    <Chip tone={s.status === "hit" ? "danger" : s.status === "clean" ? "ok" : "warn"}>
                      {s.status === "hit" ? `${s.count} ${L("hits", "kayıt")}` : s.status}
                    </Chip>
                  </li>
                ))}
                {busy && <Spinner label={L("querying", "sorgulanıyor")} />}
              </ul>
            </Panel>
            {summary && (
              <Panel title={L("Risk", "Risk")} className="leak__risk">
                <div className="risk">
                  <span className={`display risk__level tone-${levelTone(summary.level)}`}>{riskLabel(summary.level, L)}</span>
                  <span className="mono muted">score {summary.score}</span>
                </div>
                <Meter value={Math.min(100, summary.score)} tone={levelTone(summary.level)} />
                <p className="muted small">
                  {summary.breaches} {L("breaches", "sızıntı")} · {summary.stealers} {L("infostealer infections", "bilgi hırsızı enfeksiyonu")}
                </p>
                <button className="btn btn--ghost btn--sm" onClick={save}>
                  {L("Save to case", "Davaya kaydet")}
                </button>
                {saved && <span className="ok small">{saved}</span>}
              </Panel>
            )}
            {summary && summary.exposed_data?.length > 0 && (
              <Panel title={L("What leaked", "Ne sızdı")} meta={L("click to filter", "filtrelemek için tıkla")}>
                <div className="chips">
                  {summary.exposed_data.map((d: string) => (
                    <button key={d} className={`chip chip--btn ${SENSITIVE.has(d) ? "chip--danger" : ""} ${filter === d ? "is-on" : ""}`} onClick={() => setFilter(filter === d ? null : d)}>
                      {d}
                    </button>
                  ))}
                </div>
              </Panel>
            )}
          </div>

          {stealers.length > 0 && (
            <Panel title={L("Infostealer infections", "Bilgi hırsızı enfeksiyonları")} className="panel--danger">
              <p>
                <ShieldAlert size={16} className="danger" aria-hidden="true" />{" "}
                {L(
                  "Malware copied saved passwords, cookies and autofill data from a computer that used this identity. Change every password saved in that browser and revoke sessions.",
                  "Bir kötü amaçlı yazılım, bu kimliği kullanan bir bilgisayardan kayıtlı şifreleri, çerezleri ve otomatik doldurma verilerini kopyaladı. O tarayıcıda kayıtlı tüm şifreleri değiştir ve oturumları kapat.",
                )}
              </p>
              <div className="stealers">
                {stealers.map((s, i) => (
                  <div key={i} className="stealer">
                    <span className="display">{s.date || "—"}</span>
                    <span className="mono small">{s.os}</span>
                    <span className="mono small muted">{s.malware_path}</span>
                    <span className="small">
                      {s.computer && `${s.computer} · `}
                      {s.logins} logins · {s.user_services ?? 0} services
                    </span>
                  </div>
                ))}
              </div>
            </Panel>
          )}

          {domain && (
            <Panel title={L("Organisation exposure (Hudson Rock)", "Kurum maruziyeti (Hudson Rock)")}>
              {domain.data ? (
                <div className="kpis">
                  <Kpi n={domain.data.employees} l={L("compromised employees", "ele geçirilmiş çalışan")} />
                  <Kpi n={domain.data.users} l={L("compromised users", "ele geçirilmiş kullanıcı")} />
                  <Kpi n={domain.data.third_parties} l={L("third parties", "üçüncü taraf")} />
                  <Kpi n={domain.data.total} l={L("total credentials", "toplam kimlik bilgisi")} />
                </div>
              ) : (
                <p className="muted">{L("No data.", "Veri yok.")}</p>
              )}
            </Panel>
          )}

          {breaches.length > 0 && (
            <section className="breaches">
              {shown.map((b, i) => (
                <motion.article
                  key={b.name}
                  className="breach"
                  initial={{ opacity: 0, y: 10 }}
                  animate={{ opacity: 1, y: 0 }}
                  transition={{ delay: Math.min(i, 20) * 0.025, duration: 0.3 }}
                >
                  <header className="breach__head">
                    {b.logo ? <img className="breach__logo" src={b.logo} alt="" referrerPolicy="no-referrer" /> : <span className="breach__logo breach__logo--txt mono">{b.name.slice(0, 2)}</span>}
                    <div>
                      <h3 className="breach__name">{b.name}</h3>
                      <span className="mono muted small">
                        {b.date || "—"} {b.records ? `· ${fmtNum(b.records, lang)} ${L("records", "kayıt")}` : ""} {b.domain ? `· ${b.domain}` : ""}
                      </span>
                    </div>
                  </header>
                  {b.description && <p className="breach__desc" dangerouslySetInnerHTML={{ __html: sanitize(b.description) }} />}
                  <div className="chips">
                    {(b.data?.length ? b.data : b.fields_hint || []).slice(0, 12).map((d: string) => (
                      <Chip key={d} tone={SENSITIVE.has(d) ? "danger" : ""}>
                        {d}
                      </Chip>
                    ))}
                  </div>
                  <footer className="breach__foot mono small muted">
                    {b.sources.join(" · ")}
                    {b.verified === false && ` · ${L("unverified", "doğrulanmamış")}`}
                    {b.sensitive && ` · ${L("sensitive", "hassas")}`}
                  </footer>
                </motion.article>
              ))}
            </section>
          )}
          {summary && breaches.length === 0 && stealers.length === 0 && !domain && (
            <Empty title={L("Nothing found.", "Hiçbir şey bulunamadı.")} body={L("No known breach mentions this identifier in the sources that answered.", "Yanıt veren kaynaklarda bu tanımlayıcıyı içeren bilinen bir sızıntı yok.")} />
          )}
          <PasswordCheck />
        </div>
      )}
    </Page>
  );
}

function Kpi({ n, l }: { n?: number; l: string }) {
  const lang = useApp((s) => s.lang);
  return (
    <div className="kpi">
      <span className="display kpi__n">{n === undefined || n === null ? "—" : fmtNum(n, lang)}</span>
      <span className="label">{l}</span>
    </div>
  );
}

function riskLabel(l: string, L: (a: string, b: string) => string) {
  return ({ low: L("Low", "Düşük"), medium: L("Medium", "Orta"), high: L("High", "Yüksek"), critical: L("Critical", "Kritik") } as any)[l] || l;
}

function sanitize(html: string) {
  return html.replace(/<(?!\/?(a|b|em|strong|i)\b)[^>]*>/gi, "").replace(/on\w+="[^"]*"/gi, "").replace(/<a /gi, '<a target="_blank" rel="noopener noreferrer" ');
}

function PasswordCheck() {
  const L = useL();
  const [pw, setPw] = useState("");
  const [res, setRes] = useState<any>(null);
  const { run, busy } = useTask();
  return (
    <Panel title={L("Is a password in breach lists?", "Bir şifre sızıntı listelerinde mi?")} className="pwcheck">
      <p className="muted small">
        {L(
          "k-anonymity: only the first 5 characters of the password's SHA-1 hash leave your PC. The password itself is never sent or stored.",
          "k-anonimlik: şifrenin SHA-1 özetinin yalnızca ilk 5 karakteri bilgisayarından çıkar. Şifrenin kendisi asla gönderilmez veya saklanmaz.",
        )}
      </p>
      <form
        className="field"
        onSubmit={(e) => {
          e.preventDefault();
          if (pw) run("leaks.password", { password: pw }, (ev) => ev.type === "leaks.password" && setRes(ev));
        }}
      >
        <input className="input mono" type="password" autoComplete="off" value={pw} onChange={(e) => { setPw(e.target.value); setRes(null); }} placeholder="••••••••" />
        <button className="btn btn--ghost" disabled={!pw || busy}>
          <KeyRound size={14} aria-hidden="true" /> {L("Check", "Kontrol et")}
        </button>
      </form>
      {res && (
        <p className={res.pwned ? "danger" : "ok"}>
          {res.pwned
            ? L(`Seen ${res.count.toLocaleString()} times in breaches — never use it.`, `Sızıntılarda ${res.count.toLocaleString("tr-TR")} kez görülmüş — asla kullanma.`)
            : L("Not found in known breach corpora.", "Bilinen sızıntı derlemelerinde bulunmadı.")}
        </p>
      )}
      <Ext href="https://haveibeenpwned.com/Passwords">Pwned Passwords</Ext>
    </Panel>
  );
}
