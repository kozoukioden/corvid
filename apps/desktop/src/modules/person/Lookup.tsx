import { useEffect, useState, type ReactNode } from "react";
import { BellPlus, Check, FolderPlus, HelpCircle, Search, X } from "lucide-react";
import type { EngineEvent } from "../../lib/backend";
import type { QueryKind } from "../../lib/detect";
import { useApp } from "../../lib/store";
import { useL, fmtNum } from "../../lib/l";
import { addToCase, useTask } from "../../lib/task";
import { openExternal } from "../../lib/open";
import { Chip, CopyBtn, Ext, Facts, Panel, Spinner, Thumb } from "../../components/ui";
import { MapView } from "../../components/MapView";

/** Results for every query kind except usernames. */
export function Lookup({
  query,
  kind,
  onActivity,
  onWatch,
  onFlash,
}: {
  query: string;
  kind: QueryKind;
  onActivity: (b: boolean) => void;
  onWatch: () => void;
  onFlash: (m: string) => void;
}) {
  const L = useL();
  const { run, busy, error } = useTask();
  const [events, setEvents] = useState<EngineEvent[]>([]);
  const goWith = useApp((s) => s.goWith);

  useEffect(() => {
    if (kind === "url" && /\.(jpe?g|png|webp|gif|bmp|heic)(\?|$)/i.test(query)) {
      goWith("image", { url: query });
      return;
    }
    const push = (e: EngineEvent) => setEvents((x) => [...x, e]);
    onActivity(true);
    (async () => {
      if (kind === "email") {
        await Promise.all([run("email.lookup", { email: query }, push), run("leaks.check", { query, kind: "email" }, push)]);
      } else if (kind === "phone") await run("phone.lookup", { phone: query }, push);
      else if (kind === "name") await run("name.lookup", { name: query }, push);
      else if (kind === "domain") await run("domain.lookup", { domain: query }, push);
      else if (kind === "ip") await run("ip.lookup", { ip: query }, push);
      else if (kind === "url") await run("archive.lookup", { url: query }, push);
      onActivity(false);
    })();
    return () => onActivity(false);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [query, kind]);

  const save = async () => {
    const nodes: any[] = [{ kind: kind === "url" ? "url" : kind, value: query, data: { seed: true } }];
    const edges: any[] = [];
    for (const e of events) {
      if (e.type === "email.account" && e.status === "registered") {
        nodes.push({ kind: "account", value: `${e.service}:${query}`, label: e.service, data: { site: e.site, ...(e.details || {}) } });
        edges.push({ src: `email:${query}`, dst: `account:${e.service}:${query}`, kind: "registered" });
      }
      if (e.type === "leaks.breach") {
        nodes.push({ kind: "breach", value: e.name, data: { date: e.date, data: e.data, domain: e.domain } });
        edges.push({ src: `${kind}:${query}`, dst: `breach:${e.name}`, kind: "exposed_in" });
      }
      if (e.type === "ip.info" && e.city) {
        const loc = `${e.city}, ${e.country}`;
        nodes.push({ kind: "location", value: loc, data: { lat: e.lat, lon: e.lon } });
        edges.push({ src: `${kind}:${query}`, dst: `location:${loc}`, kind: "located_at" });
      }
    }
    const r = await addToCase(query, nodes, edges);
    if (r) onFlash(L(`Saved to case #${r.id}`, `Dava #${r.id} dosyasına kaydedildi`));
  };

  return (
    <div className="lookup">
      <div className="lookup__bar">
        {busy ? <Spinner label={L("collecting", "toplanıyor")} /> : <span className="label">{L("complete", "tamamlandı")}</span>}
        <span className="grow" />
        <button className="btn btn--ghost btn--sm" onClick={save} disabled={busy}>
          <FolderPlus size={14} aria-hidden="true" /> {L("Save to case", "Davaya kaydet")}
        </button>
        {["email", "domain", "url"].includes(kind) && (
          <button className="btn btn--ghost btn--sm" onClick={onWatch}>
            <BellPlus size={14} aria-hidden="true" /> {L("Watch", "Takip et")}
          </button>
        )}
      </div>
      {error && <div className="alert mono">{error}</div>}
      <div className="lookup__grid">
        {kind === "email" && <EmailView events={events} />}
        {kind === "phone" && <PhoneView events={events} />}
        {kind === "name" && <NameView events={events} query={query} />}
        {kind === "domain" && <DomainView events={events} />}
        {kind === "ip" && <IpView events={events} />}
        {kind === "url" && <ArchiveSummary events={events} />}
      </div>
    </div>
  );
}

function StatusIcon({ s }: { s: string }) {
  if (s === "registered") return <Check size={14} className="ok" aria-label="registered" />;
  if (s === "not_registered") return <X size={14} className="muted" aria-label="not registered" />;
  return <HelpCircle size={14} className="muted" aria-label="unknown" />;
}

function EmailView({ events }: { events: EngineEvent[] }) {
  const L = useL();
  const goWith = useApp((s) => s.goWith);
  const meta = events.find((e) => e.type === "email.meta");
  const accounts = events.filter((e) => e.type === "email.account");
  const grav = accounts.find((a) => a.service === "Gravatar" && a.details);
  const sum = events.find((e) => e.type === "leaks.summary");
  const breaches = events.filter((e) => e.type === "leaks.breach");
  const stealers = events.filter((e) => e.type === "leaks.stealer");
  const reg = accounts.filter((a) => a.status === "registered");
  return (
    <>
      <Panel title={L("Mailbox", "Posta kutusu")}>
        {meta ? (
          <Facts
            rows={[
              ["provider", meta.provider || "—"],
              ["deliverable", meta.deliverable ? L("yes (MX records)", "evet (MX kaydı var)") : L("no MX — address can't receive mail", "MX yok — posta alamaz")],
              ["type", meta.disposable ? L("disposable", "tek kullanımlık") : meta.free ? L("free webmail", "ücretsiz e-posta") : L("custom / corporate domain", "özel / kurumsal alan adı")],
              ["mx", <span className="mono small">{(meta.mx || []).slice(0, 3).join(", ")}</span>],
            ]}
          />
        ) : (
          <Spinner />
        )}
        {meta?.pivots && (
          <div className="chips">
            {meta.pivots.usernames.map((u: string) => (
              <button key={u} className="chip chip--btn" onClick={() => goWith("person", { query: u, autostart: true })}>
                <Search size={11} /> @{u}
              </button>
            ))}
            {meta.pivots.domain && (
              <button className="chip chip--btn" onClick={() => goWith("infra", { query: meta.pivots.domain, autostart: true })}>
                <Search size={11} /> {meta.pivots.domain}
              </button>
            )}
          </div>
        )}
      </Panel>
      <Panel title={L("Registered on", "Kayıtlı olduğu servisler")} meta={`${reg.length}/${accounts.length}`}>
        <ul className="svc">
          {accounts.map((a) => (
            <li key={a.service} className={`svc__i is-${a.status}`}>
              <StatusIcon s={a.status} />
              <span>{a.service}</span>
              <span className="mono muted small">{a.site}</span>
            </li>
          ))}
        </ul>
      </Panel>
      {grav && (
        <Panel title="Gravatar" className="panel--profile">
          <div className="prof">
            <Thumb src={grav.details.avatar} className="prof__av" />
            <div>
              <p className="display prof__name">{grav.details.name || grav.details.username}</p>
              <Facts rows={[["location", grav.details.location], ["bio", grav.details.bio]]} />
              <div className="chips">
                {(grav.details.accounts || []).map((a: any) => (
                  <Ext key={a.url} href={a.url}>
                    {a.name}
                  </Ext>
                ))}
              </div>
            </div>
          </div>
        </Panel>
      )}
      <Panel
        title={L("Breach exposure", "Sızıntı durumu")}
        meta={sum ? `${sum.breaches} · ${sum.level}` : undefined}
        actions={
          <button className="linklike small" onClick={() => goWith("leaks", { query: meta?.email, autostart: true })}>
            {L("open in Leak Center", "Sızıntı Merkezi'nde aç")}
          </button>
        }
      >
        {!sum ? (
          <Spinner />
        ) : breaches.length === 0 && stealers.length === 0 ? (
          <p className="muted">{L("No known breach for this address.", "Bu adres için bilinen sızıntı yok.")}</p>
        ) : (
          <>
            {stealers.length > 0 && (
              <p className="danger">
                {L("Infostealer infection(s): ", "Bilgi hırsızı enfeksiyonu: ")}
                {stealers.map((s) => s.date).join(", ")}
              </p>
            )}
            <ul className="mini-breaches">
              {breaches.slice(0, 12).map((b) => (
                <li key={b.name}>
                  <span>{b.name}</span>
                  <span className="mono muted small">{b.date || "—"}</span>
                </li>
              ))}
            </ul>
          </>
        )}
      </Panel>
    </>
  );
}

function SearchResults({ ev, title }: { ev: EngineEvent; title?: string }) {
  const L = useL();
  return (
    <Panel
      title={title || L("Web", "Web")}
      meta={Object.entries(ev.engines || {})
        .map(([k, v]) => `${k}:${v}`)
        .join(" ")}
      className="panel--wide"
    >
      {ev.results?.length ? (
        <ol className="serp">
          {ev.results.map((r: any) => (
            <li key={r.url}>
              <button className="linklike serp__t" onClick={() => openExternal(r.url)}>
                {r.title || r.url}
              </button>
              <span className="mono muted small serp__u">{r.url}</span>
              {r.snippet && <p className="serp__s">{r.snippet}</p>}
            </li>
          ))}
        </ol>
      ) : (
        <p className="muted">{L("No results from keyless engines — use the engines below.", "Anahtarsız motorlardan sonuç yok — aşağıdaki motorları kullan.")}</p>
      )}
      {ev.links && (
        <div className="chips">
          {Object.entries(ev.links).map(([k, v]) => (
            <Ext key={k} href={v as string}>
              {k}
            </Ext>
          ))}
        </div>
      )}
    </Panel>
  );
}

function PhoneView({ events }: { events: EngineEvent[] }) {
  const L = useL();
  const m = events.find((e) => e.type === "phone.meta");
  const web = events.find((e) => e.type === "search.results");
  if (!m) return <Spinner />;
  if (!m.valid && !m.possible) return <div className="alert mono">{m.error || L("Not a valid phone number", "Geçerli bir telefon numarası değil")}</div>;
  return (
    <>
      <Panel title={L("Number", "Numara")}>
        <p className="display big">{m.international}</p>
        <Facts
          rows={[
            ["valid", m.valid ? L("yes", "evet") : L("possible only", "yalnızca olası")],
            ["country", `${m.region} (+${m.country_code})`],
            ["location", m.location],
            ["carrier", m.carrier || L("unknown / ported", "bilinmiyor / taşınmış")],
            ["line", m.line_type],
            ["timezone", m.timezones?.join(", ")],
          ]}
        />
        <div className="chips">
          <Ext href={m.links.whatsapp}>WhatsApp</Ext>
          <Ext href={m.links.telegram}>Telegram</Ext>
          <Ext href={`https://www.google.com/search?q=${encodeURIComponent('"' + m.e164 + '" OR "' + m.national + '"')}`}>Google</Ext>
          <Ext href={`https://yandex.com/search/?text=${encodeURIComponent(m.e164)}`}>Yandex</Ext>
        </div>
      </Panel>
      <Panel title={L("Formats to search", "Aranacak biçimler")}>
        <ul className="fmts">
          {m.formats.map((f: string) => (
            <li key={f} className="mono">
              {f} <CopyBtn text={f} />
            </li>
          ))}
        </ul>
      </Panel>
      {web ? <SearchResults ev={web} title={L("Mentions on the web", "Webde geçtiği yerler")} /> : <Spinner label="web" />}
    </>
  );
}

function NameView({ events, query }: { events: EngineEvent[]; query: string }) {
  const L = useL();
  const goWith = useApp((s) => s.goWith);
  const variants = events.find((e) => e.type === "name.variants");
  const orcid = events.find((e) => e.type === "name.orcid");
  const webs = events.filter((e) => e.type === "search.results");
  return (
    <>
      <Panel title={L("Likely usernames", "Olası kullanıcı adları")} meta={variants?.items?.length}>
        <p className="muted small">{L("Click one to scan 11,000 sites for it.", "11.000 sitede taramak için birine tıkla.")}</p>
        <div className="chips">
          {(variants?.items || []).slice(0, 24).map((u: string) => (
            <button key={u} className="chip chip--btn mono" onClick={() => goWith("person", { query: u, autostart: true })}>
              {u}
            </button>
          ))}
        </div>
        <button className="btn btn--ghost btn--sm" onClick={() => goWith("autopilot", { text: `find everything on ${query}`, autostart: false })}>
          {L("Let Autopilot try the top variants", "En olası adları Otopilot denesin")}
        </button>
      </Panel>
      {orcid && (
        <Panel title="ORCID">
          <ul className="svc">
            {orcid.results.map((r: any) => (
              <li key={r.orcid}>
                <button className="linklike" onClick={() => openExternal(r.url)}>
                  {r.name}
                </button>
                <span className="muted small">{r.institutions.join(", ")}</span>
              </li>
            ))}
          </ul>
        </Panel>
      )}
      {webs.length === 0 && <Spinner label={L("searching engines", "motorlarda aranıyor")} />}
      {webs.map((w) => (
        <SearchResults key={w.tag + w.query} ev={w} title={tagTitle(w.tag)} />
      ))}
    </>
  );
}

const tagTitle = (t: string) => ({ web: "Web", linkedin: "LinkedIn", instagram: "Instagram", facebook: "Facebook", x: "X / Twitter", tiktok: "TikTok", github: "GitHub", documents: "Documents", news: "News" })[t] || t;

export function DomainView({ events }: { events: EngineEvent[] }) {
  const L = useL();
  const goWith = useApp((s) => s.goWith);
  const dns = events.find((e) => e.type === "domain.dns");
  const rdap = events.find((e) => e.type === "domain.rdap")?.data;
  const subs = events.find((e) => e.type === "domain.subdomains");
  const arch = events.find((e) => e.type === "domain.archive");
  const ips = events.filter((e) => e.type === "ip.info");
  const [filter, setFilter] = useState("");
  return (
    <>
      <Panel title={L("Registration", "Kayıt")}>
        {rdap ? (
          <Facts
            rows={[
              ["registered", rdap.registered?.slice(0, 10)],
              ["expires", rdap.expires?.slice(0, 10)],
              ["updated", rdap.updated?.slice(0, 10)],
              ["status", rdap.status?.join(", ")],
              ["ns", rdap.nameservers?.join(", ")],
              ["contacts", rdap.entities?.map((e: any) => `${e.name} (${(e.roles || []).join("/")})`).join("; ")],
            ]}
          />
        ) : events.some((e) => e.type === "domain.rdap") ? (
          <p className="muted">{L("No RDAP data (TLD may not support it).", "RDAP verisi yok (uzantı desteklemiyor olabilir).")}</p>
        ) : (
          <Spinner />
        )}
        {arch && (
          <p className="small">
            {L("Archived", "Arşivde")}: {fmtWb(arch.first)} → {fmtWb(arch.last)} · <Ext href={arch.url}>Wayback</Ext>
          </p>
        )}
      </Panel>
      <Panel title="DNS">
        {dns ? (
          <dl className="facts">
            {Object.entries(dns.records || {}).map(([k, v]) => (
              <RecordRow key={k} k={k} v={v as string[]} />
            ))}
          </dl>
        ) : (
          <Spinner />
        )}
      </Panel>
      <Panel title={L("Hosting", "Barındırma")} className="panel--map">
        {ips.length ? <IpCards ips={ips} /> : <Spinner />}
      </Panel>
      <Panel
        title={L("Subdomains (certificate transparency)", "Alt alan adları (sertifika kayıtları)")}
        meta={subs ? subs.items.length : undefined}
        className="panel--wide"
        actions={<input className="input input--sm mono" placeholder="filter" value={filter} onChange={(e) => setFilter(e.target.value)} />}
      >
        {!subs ? (
          <Spinner label="crt.sh" />
        ) : (
          <div className="subs">
            {subs.items
              .filter((s: string) => s.includes(filter.toLowerCase()))
              .slice(0, 400)
              .map((s: string) => (
                <button key={s} className="sub mono" onClick={() => goWith("archive", { url: `https://${s}`, autostart: true })}>
                  {s}
                </button>
              ))}
          </div>
        )}
      </Panel>
    </>
  );
}

function RecordRow({ k, v }: { k: string; v: string[] }) {
  return (
    <>
      <dt>{k}</dt>
      <dd className="mono small">{v.length ? v.join("\n") : "—"}</dd>
    </>
  );
}

const fmtWb = (s?: string) => (s && s.length >= 8 ? `${s.slice(0, 4)}-${s.slice(4, 6)}-${s.slice(6, 8)}` : "—");

function IpCards({ ips }: { ips: EngineEvent[] }) {
  const L = useL();
  const lang = useApp((s) => s.lang);
  const pins = ips.filter((i) => i.lat !== undefined && i.lat !== null).map((i) => ({ id: i.ip, lat: i.lat, lon: i.lon, label: `${i.ip} · ${i.city || ""}`, radius_km: 8 }));
  return (
    <div className="ipcards">
      {pins.length > 0 && <MapView pins={pins} height={200} />}
      {ips.map((i) => (
        <div key={i.ip} className="ipcard">
          <p className="mono ipcard__ip">
            {i.ip} <CopyBtn text={i.ip} />
          </p>
          {i.note ? (
            <p className="muted">{i.note}</p>
          ) : (
            <Facts
              rows={[
                ["place", [i.city, i.region, i.country].filter(Boolean).join(", ")],
                ["network", [i.org, i.isp].filter(Boolean).filter((x, n, a) => a.indexOf(x) === n).join(" · ")],
                ["asn", i.asn ? `AS${i.asn}` : undefined],
                ["ptr", i.ptr?.join(", ")],
                ["hostnames", i.hostnames?.slice(0, 6).join(", ")],
                ["ports", i.ports?.length ? <span className="mono">{i.ports.join(", ")}</span> : undefined],
                ["vulns", i.vulns?.length ? <span className="danger mono small">{i.vulns.slice(0, 10).join(", ")}</span> : undefined],
                ["tags", i.tags?.join(", ")],
                ["privacy", i.privacy ? Object.entries(i.privacy).filter(([, v]) => v === true).map(([k]) => k).join(", ") || L("clean", "temiz") : undefined],
              ]}
            />
          )}
          <div className="chips">
            <Ext href={`https://www.shodan.io/host/${i.ip}`}>Shodan</Ext>
            <Ext href={`https://search.censys.io/hosts/${i.ip}`}>Censys</Ext>
            <Ext href={`https://www.abuseipdb.com/check/${i.ip}`}>AbuseIPDB</Ext>
            <Ext href={`https://www.virustotal.com/gui/ip-address/${i.ip}`}>VirusTotal</Ext>
          </div>
          {lang === "tr" ? null : null}
        </div>
      ))}
    </div>
  );
}

export function IpView({ events }: { events: EngineEvent[] }) {
  const ips = events.filter((e) => e.type === "ip.info");
  const L = useL();
  return (
    <Panel title={L("IP address", "IP adresi")} className="panel--wide">
      {ips.length ? <IpCards ips={ips} /> : <Spinner />}
    </Panel>
  );
}

function ArchiveSummary({ events }: { events: EngineEvent[] }) {
  const L = useL();
  const goWith = useApp((s) => s.goWith);
  const wb = events.find((e) => e.type === "archive.wayback");
  if (!wb) return <Spinner />;
  return (
    <Panel title={L("Page history", "Sayfa geçmişi")} className="panel--wide">
      <Facts
        rows={[
          [L("first", "ilk"), wb.first],
          [L("last", "son"), wb.last],
          [L("versions", "sürüm"), fmtNum(wb.changes)],
        ]}
      />
      <button className="btn btn--ghost btn--sm" onClick={() => goWith("archive", { url: wb.url, autostart: true })}>
        {L("Open in Archive", "Arşiv'de aç")}
      </button>
    </Panel>
  );
}

export function Section({ children }: { children: ReactNode }) {
  return <div className="lookup__grid">{children}</div>;
}

export { Chip };
