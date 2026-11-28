import { useEffect, useMemo, useState } from "react";
import { ArrowUpRight, Search } from "lucide-react";
import type { EngineEvent } from "../../lib/backend";
import { backend } from "../../lib/backend";
import { useApp } from "../../lib/store";
import { useL } from "../../lib/l";
import { openExternal } from "../../lib/open";
import { Chip, Ext, levelTone, Spinner } from "../../components/ui";
import { MapView, type Pin } from "../../components/MapView";
import type { Hit, Identity } from "./PersonIntel";

type Tab = "pivots" | "timeline" | "places" | "puppet" | "unverified";

export function Insights({
  seed,
  hits,
  unknown,
  identity,
  onInvestigate,
}: {
  seed: string;
  hits: Hit[];
  unknown: EngineEvent[];
  identity: Identity | null;
  onInvestigate: (q: string) => void;
}) {
  const L = useL();
  const [tab, setTab] = useState<Tab>("pivots");
  const pivotsN = identity ? identity.pivots.usernames.length + identity.pivots.emails.length + identity.pivots.domains.length : 0;
  const tabs: { id: Tab; label: string; n?: number }[] = [
    { id: "pivots", label: L("Other handles & leads", "Diğer adlar ve ipuçları"), n: pivotsN },
    { id: "timeline", label: L("Digital birth", "Dijital doğum") },
    { id: "places", label: L("Places", "Konumlar") },
    { id: "puppet", label: L("Sock-puppet check", "Sahte hesap kontrolü") },
    { id: "unverified", label: L("Unverified sites", "Doğrulanamayan siteler"), n: unknown.length },
  ];
  return (
    <section className="insights">
      <div className="tabs" role="tablist">
        {tabs.map((x) => (
          <button key={x.id} role="tab" aria-selected={tab === x.id} className={`tab ${tab === x.id ? "is-on" : ""}`} onClick={() => setTab(x.id)}>
            {x.label}
            {x.n ? <span className="tab__n mono">{x.n}</span> : null}
          </button>
        ))}
      </div>
      <div className="insights__body">
        {tab === "pivots" && <Pivots identity={identity} onInvestigate={onInvestigate} />}
        {tab === "timeline" && <Timeline hits={hits} />}
        {tab === "places" && <Places hits={hits} identity={identity} />}
        {tab === "puppet" && <Puppet hits={hits} seed={seed} />}
        {tab === "unverified" && <Unverified items={unknown} />}
      </div>
    </section>
  );
}

function Pivots({ identity, onInvestigate }: { identity: Identity | null; onInvestigate: (q: string) => void }) {
  const L = useL();
  const goWith = useApp((s) => s.goWith);
  if (!identity) return <Spinner label={L("waiting for identity resolution…", "kimlik çözümlemesi bekleniyor…")} />;
  const { usernames, emails, domains } = identity.pivots;
  const s = identity.summary;
  return (
    <div className="pivots">
      <div className="pivots__col">
        <span className="label">{L("Who this seems to be", "Bu kişi kim gibi görünüyor")}</span>
        <p className="display pivots__who">{s.names[0] || L("No real name published", "Gerçek ad yayımlanmamış")}</p>
        {s.names.length > 1 && <p className="muted">{L("also: ", "ayrıca: ")}{s.names.slice(1).join(" · ")}</p>}
        {s.locations.length > 0 && <p className="muted">📍 {s.locations.join(" · ")}</p>}
        {s.bios[0] && <blockquote className="quote">{s.bios[0]}</blockquote>}
        <p className="muted mono small">
          {identity.faces} {L("faces matched across", "yüz,")} {identity.avatars} {L("profile photos", "profil fotoğrafı içinde eşlendi")}
        </p>
        {identity.ai?.length > 0 && (
          <p className="muted small">
            AI · {identity.ai[0].provider}: {identity.ai.length} {L("ambiguous accounts adjudicated", "belirsiz hesap değerlendirildi")}
          </p>
        )}
      </div>
      <div className="pivots__col">
        <span className="label">{L("Different handles found in linked profiles", "Bağlı profillerde bulunan farklı kullanıcı adları")}</span>
        {usernames.length === 0 && <p className="muted">{L("None found.", "Bulunamadı.")}</p>}
        <ul className="pivotlist">
          {usernames.map((u) => (
            <li key={u.value}>
              <button className="pivot" onClick={() => onInvestigate(u.value)}>
                <Search size={13} aria-hidden="true" /> <span className="mono">@{u.value}</span>
              </button>
              <span className="muted small">{u.seen_on.join(", ")}</span>
            </li>
          ))}
        </ul>
      </div>
      <div className="pivots__col">
        <span className="label">{L("E-mails & domains", "E-postalar ve alan adları")}</span>
        {emails.length + domains.length === 0 && <p className="muted">{L("None found.", "Bulunamadı.")}</p>}
        <ul className="pivotlist">
          {emails.map((e) => (
            <li key={e}>
              <button className="pivot" onClick={() => goWith("person", { query: e, autostart: true })}>
                <Search size={13} aria-hidden="true" /> <span className="mono">{e}</span>
              </button>
              <button className="linklike small" onClick={() => goWith("leaks", { query: e, autostart: true })}>
                {L("breaches", "sızıntılar")}
              </button>
            </li>
          ))}
          {domains.map((d) => (
            <li key={d}>
              <button className="pivot" onClick={() => goWith("infra", { query: d, autostart: true })}>
                <Search size={13} aria-hidden="true" /> <span className="mono">{d}</span>
              </button>
            </li>
          ))}
        </ul>
      </div>
    </div>
  );
}

function Timeline({ hits }: { hits: Hit[] }) {
  const L = useL();
  const [items, setItems] = useState<any[] | null>(null);
  const [birth, setBirth] = useState<any>(null);
  useEffect(() => {
    backend.call("timeline.build", { accounts: hits }).then((ev) => {
      const tl = ev.find((e) => e.type === "timeline");
      setItems(tl?.items ?? []);
      setBirth(tl?.birth ?? null);
    });
  }, [hits]);
  if (!items) return <Spinner />;
  if (!items.length)
    return <p className="muted">{L("No account in this set publishes a creation date.", "Bu hesapların hiçbiri açılış tarihi yayımlamıyor.")}</p>;
  return (
    <div className="tl">
      {birth && (
        <div className="tl__birth">
          <span className="label">{L("Earliest known account", "Bilinen en eski hesap")}</span>
          <span className="display tl__date">{birth.date}</span>
          <span>{birth.label}</span>
        </div>
      )}
      <ol className="tl__list">
        {items.map((i, n) => (
          <li key={n} className={`tl__item tl__item--${i.kind}`}>
            <span className="mono tl__d">{i.date}</span>
            <span className="tl__dot" aria-hidden="true" />
            <span>
              {i.url ? (
                <button className="linklike" onClick={() => openExternal(i.url)}>
                  {i.label}
                </button>
              ) : (
                i.label
              )}
            </span>
          </li>
        ))}
      </ol>
    </div>
  );
}

function Places({ hits, identity }: { hits: Hit[]; identity: Identity | null }) {
  const L = useL();
  const [pins, setPins] = useState<(Pin & { links?: any; sources?: string[] })[]>([]);
  const [busy, setBusy] = useState(true);
  const [sel, setSel] = useState<string | null>(null);
  const places = useMemo(() => {
    const confirmed = new Set([...(identity?.groups.confirmed ?? []), ...(identity?.groups.probable ?? [])].map((x) => x.url));
    return hits
      .filter((h) => h.profile?.location)
      .map((h) => ({ text: h.profile!.location!, source: h.name, weight: confirmed.has(h.url) ? 2 : 1 }));
  }, [hits, identity]);
  useEffect(() => {
    if (!places.length) {
      setBusy(false);
      return;
    }
    const out: any[] = [];
    const job = backend.run("geo.aggregate", { places }, (ev) => {
      if (ev.type === "geo.pin") {
        out.push({ id: ev.label, lat: ev.lat, lon: ev.lon, label: `${ev.label} (${ev.weight})`, radius_km: Math.min(ev.radius_km, 30), links: ev.links, sources: ev.sources });
        setPins([...out]);
      }
    });
    job.done.then(() => setBusy(false));
    return () => job.cancel();
  }, [places]);
  if (!places.length) return <p className="muted">{L("No profile publishes a location.", "Hiçbir profil konum yayımlamıyor.")}</p>;
  return (
    <div className="places">
      <div className="places__map">
        <MapView pins={pins} selected={sel} onSelect={setSel} height={340} />
      </div>
      <ul className="places__list">
        {busy && <Spinner label={L("geocoding…", "konumlar çözülüyor…")} />}
        {pins.map((p) => (
          <li key={p.id} className={sel === p.id ? "is-on" : ""}>
            <button className="linklike" onClick={() => setSel(p.id)}>
              {p.id}
            </button>
            <span className="muted small">{p.sources?.filter(Boolean).join(", ")}</span>
            {p.links && <Ext href={p.links.google}>Google Maps</Ext>}
          </li>
        ))}
      </ul>
    </div>
  );
}

function Puppet({ hits, seed }: { hits: Hit[]; seed: string }) {
  const L = useL();
  const [res, setRes] = useState<any>(null);
  const [busy, setBusy] = useState(false);
  const run = async () => {
    setBusy(true);
    const ev = await backend.call("sockpuppet.score", { accounts: hits.slice(0, 80), seed });
    setRes(ev.find((e) => e.type === "sockpuppet.result"));
    setBusy(false);
  };
  if (!res)
    return (
      <div className="puppet__intro">
        <p className="muted">
          {L(
            "Scores how likely each account is a throwaway / sock-puppet: default photo, generated-looking handle, empty profile, very young account, few followers, the same photo under different names, accounts created in the same burst.",
            "Her hesabın sahte/kukla olma olasılığını puanlar: varsayılan fotoğraf, üretilmiş gibi kullanıcı adı, boş profil, çok yeni hesap, az takipçi, farklı adla aynı fotoğraf, aynı dönemde açılmış hesaplar.",
          )}
        </p>
        <button className="btn btn--accent" onClick={run} disabled={busy}>
          {busy ? <Spinner label={L("analysing", "analiz ediliyor")} /> : L("Run check", "Kontrol et")}
        </button>
      </div>
    );
  return (
    <div className="puppet">
      <div className="puppet__score">
        <span className="label">{L("Network score", "Ağ skoru")}</span>
        <span className="display puppet__n">{res.network_score}</span>
      </div>
      <ul className="puppet__list">
        {res.accounts.slice(0, 40).map((a: any) => (
          <li key={a.key}>
            <Chip tone={levelTone(a.level === "high" ? "high" : a.level === "medium" ? "medium" : "")}>{a.score}</Chip>
            <button className="linklike" onClick={() => openExternal(a.url)}>
              {a.name}
            </button>
            <span className="muted small">{a.why.join(" · ")}</span>
          </li>
        ))}
      </ul>
    </div>
  );
}

function Unverified({ items }: { items: EngineEvent[] }) {
  const L = useL();
  if (!items.length) return <p className="muted">{L("Every site answered clearly.", "Her site net yanıt verdi.")}</p>;
  return (
    <div>
      <p className="muted">
        {L(
          "These sites blocked automated checks (Cloudflare, rate limits) or timed out. They are not counted as 'not found' — open them to check by hand.",
          "Bu siteler otomatik kontrolü engelledi (Cloudflare, hız sınırı) ya da zaman aşımına uğradı. 'Yok' sayılmadılar; elle kontrol etmek için aç.",
        )}
      </p>
      <div className="unv">
        {items.map((u) => (
          <button key={u.site} className="unv__item" onClick={() => openExternal(u.url)} title={u.reason}>
            <span>{u.name}</span>
            <span className="mono muted small">{u.reason || "unknown"}</span>
            <ArrowUpRight size={12} aria-hidden="true" />
          </button>
        ))}
      </div>
    </div>
  );
}
