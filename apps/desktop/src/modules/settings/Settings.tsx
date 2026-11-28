import { useCallback, useEffect, useState } from "react";
import { ArrowDown, ArrowUp, Check, ExternalLink, FolderOpen, RefreshCw, X } from "lucide-react";
import { backend } from "../../lib/backend";
import { useApp, type Theme } from "../../lib/store";
import { useL } from "../../lib/l";
import { openPath } from "../../lib/task";
import { openExternal } from "../../lib/open";
import { Chip, CopyBtn, Page, PageHead, Panel, Seg, Spinner, Toggle } from "../../components/ui";

const AI_KEYS: Record<string, { url: string; note: [string, string] }> = {
  gemini: { url: "https://aistudio.google.com/apikey", note: ["Best for geolocation & identity (small free quota — used only for high-value steps)", "Konum ve kimlik için en iyisi (ücretsiz kota küçük — yalnızca değerli adımlarda kullanılır)"] },
  groq: { url: "https://console.groq.com/keys", note: ["Very fast, generous free tier — bulk work", "Çok hızlı, cömert ücretsiz kota — toplu işler"] },
  cerebras: { url: "https://cloud.cerebras.ai/", note: ["Fast free trial models", "Hızlı ücretsiz deneme modelleri"] },
  openrouter: { url: "https://openrouter.ai/keys", note: ["Only :free models are used", "Yalnızca :free modeller kullanılır"] },
  mistral: { url: "https://console.mistral.ai/api-keys", note: ["Free experiment tier", "Ücretsiz deneme katmanı"] },
  ollama: { url: "https://ollama.com/download", note: ["Local, private, no key — install & pull a model (e.g. qwen3, gemma3)", "Yerel, gizli, anahtarsız — kur ve bir model indir (ör. qwen3, gemma3)"] },
};
const DATA_KEYS: { id: string; name: string; url: string; note: [string, string] }[] = [
  { id: "hibp", name: "Have I Been Pwned", url: "https://haveibeenpwned.com/API/Key", note: ["breached-account search (paid key)", "ihlal edilmiş hesap araması (ücretli anahtar)"] },
  { id: "brave", name: "Brave Search API", url: "https://api-dashboard.search.brave.com/", note: ["2,000 free web queries / month", "ayda 2.000 ücretsiz sorgu"] },
  { id: "google", name: "Google Programmable Search key", url: "https://developers.google.com/custom-search/v1/introduction", note: ["100 free queries / day", "günde 100 ücretsiz sorgu"] },
  { id: "google_cx", name: "Google search engine ID (cx)", url: "https://programmablesearchengine.google.com/", note: ["pair with the key above", "üstteki anahtarla birlikte"] },
  { id: "mapillary", name: "Mapillary token", url: "https://www.mapillary.com/dashboard/developers", note: ["street-level matching in Geolocate (free)", "Konum Bul'da sokak görüntüsü eşleştirme (ücretsiz)"] },
  { id: "saucenao", name: "SauceNAO", url: "https://saucenao.com/user.php?page=search-api", note: ["reverse image API (free)", "tersine görsel API (ücretsiz)"] },
  { id: "ipinfo", name: "ipinfo.io", url: "https://ipinfo.io/signup", note: ["VPN / proxy / hosting detection", "VPN / proxy / barındırma tespiti"] },
  { id: "shodan", name: "Shodan", url: "https://account.shodan.io/", note: ["full host data (InternetDB works without)", "tam sunucu verisi (InternetDB anahtarsız çalışır)"] },
  { id: "leakcheck", name: "LeakCheck", url: "https://leakcheck.io/", note: ["pro breach API (public one works without)", "pro sızıntı API'si (genel API anahtarsız çalışır)"] },
  { id: "intelx", name: "Intelligence X", url: "https://intelx.io/account?tab=developer", note: ["optional", "isteğe bağlı"] },
];

export function Settings() {
  const L = useL();
  const lang = useApp((s) => s.lang);
  const { theme, setTheme, setLang, setSettings } = useApp();
  const [s, setS] = useState<any>(null);
  const [ai, setAi] = useState<any>(null);
  const [paths, setPaths] = useState<any>(null);
  const [sites, setSites] = useState<any>(null);
  const [msg, setMsg] = useState<string | null>(null);

  const load = useCallback(async () => {
    const st = await backend.api("/api/settings");
    setS(st);
    setSettings(st);
    const a = await backend.call("ai.status");
    setAi(a.find((e) => e.type === "ai.status"));
    setPaths(await backend.api("/api/paths"));
    const si = await backend.call("sites.info");
    setSites(si.find((e) => e.type === "sites.info"));
  }, [setSettings]);
  useEffect(() => {
    load();
  }, [load]);

  const save = async (patch: any) => {
    const st = await backend.api("/api/settings", { method: "POST", body: JSON.stringify(patch) });
    setS(st);
    setSettings(st);
    setMsg(L("Saved", "Kaydedildi"));
    setTimeout(() => setMsg(null), 1500);
  };
  const saveSecret = async (name: string, value: string) => {
    await backend.api(`/api/secrets/${name}`, { method: "POST", body: JSON.stringify({ value }) });
    await load();
  };

  if (!s) return <Spinner />;
  const order: string[] = s.ai_order;
  const move = (i: number, d: number) => {
    const o = [...order];
    const j = i + d;
    if (j < 0 || j >= o.length) return;
    [o[i], o[j]] = [o[j], o[i]];
    save({ ai_order: o });
  };

  return (
    <Page>
      <PageHead label={L("Settings", "Ayarlar")} title={L("Make it yours.", "Kendine göre ayarla.")} sub={L("Keys are stored in the Windows Credential Manager, never in plain files.", "Anahtarlar Windows Kimlik Bilgileri Yöneticisi'nde saklanır, asla düz dosyada tutulmaz.")}>
        {msg && <Chip tone="ok">{msg}</Chip>}
      </PageHead>
      <div className="settings">
        <Panel title={L("AI providers — all free", "AI sağlayıcıları — hepsi ücretsiz")} className="panel--wide" meta={L("order = preference; Gemini is saved for high-value steps", "sıra = tercih; Gemini yalnızca değerli adımlar için ayrılır")}>
          <ul className="providers">
            {order.map((p, i) => {
              const st = ai?.providers.find((x: any) => x.id === p);
              return <Provider key={p} id={p} st={st} idx={i} last={i === order.length - 1} onMove={move} onKey={saveSecret} s={s} save={save} />;
            })}
          </ul>
        </Panel>

        <Panel title={L("Data sources (optional keys)", "Veri kaynakları (isteğe bağlı anahtarlar)")} className="panel--wide">
          <ul className="keys">
            {DATA_KEYS.map((k) => (
              <KeyRow key={k.id} id={k.id} name={k.name} url={k.url} note={k.note[lang === "tr" ? 1 : 0]} set={s.secrets[k.id]} onSave={saveSecret} />
            ))}
          </ul>
        </Panel>

        <Panel title={L("Network & stealth", "Ağ ve gizlilik")}>
          <label className="set">
            <span className="label">{L("proxy (http / socks5h)", "proxy (http / socks5h)")}</span>
            <input className="input mono" defaultValue={s.proxy || ""} placeholder="socks5h://127.0.0.1:9050" onBlur={(e) => save({ proxy: e.target.value.trim() || null })} />
          </label>
          <label className="set">
            <span className="label">DNS-over-HTTPS</span>
            <select className="input input--sel" value={s.doh || ""} onChange={(e) => save({ doh: e.target.value })}>
              <option value="https://cloudflare-dns.com/dns-query">Cloudflare</option>
              <option value="https://dns.google/dns-query">Google</option>
              <option value="https://dns.quad9.net/dns-query">Quad9</option>
              <option value="">{L("system resolver", "sistem çözümleyici")}</option>
            </select>
          </label>
          <div className="set set--row">
            <Num label={L("parallel requests", "paralel istek")} v={s.concurrency} min={4} max={128} onSave={(v) => save({ concurrency: v })} />
            <Num label={L("per site", "site başına")} v={s.per_host} min={1} max={6} onSave={(v) => save({ per_host: v })} />
            <Num label={L("timeout s", "zaman aşımı sn")} v={s.timeout} min={4} max={40} onSave={(v) => save({ timeout: v })} />
          </div>
          <p className="muted small">{L("Low-end PC or slow line: 24 parallel / 1 per site. Changes apply to the next search.", "Zayıf bilgisayar ya da yavaş hat: 24 paralel / site başına 1. Değişiklikler bir sonraki aramada geçerli olur.")}</p>
        </Panel>

        <Panel title={L("Behaviour", "Davranış")}>
          <Toggle on={s.nsfw} onChange={(v) => save({ nsfw: v })} label={L("Include adult sites in scans", "Taramalara yetişkin siteleri dahil et")} />
          <Toggle on={s.temp_upload} onChange={(v) => save({ temp_upload: v })} label={L("Allow temporary image upload for reverse search", "Tersine arama için geçici görsel yüklemeye izin ver")} hint={L("litterbox.catbox.moe, auto-deleted after 1 hour", "litterbox.catbox.moe, 1 saat sonra otomatik silinir")} />
          <Toggle on={s.monitor_enabled} onChange={(v) => save({ monitor_enabled: v })} label={L("Run monitors in the background", "Takipleri arka planda çalıştır")} />
          <div className="set set--row">
            <span className="label">{L("theme", "tema")}</span>
            <Seg value={theme} onChange={(t: Theme) => setTheme(t)} options={[{ id: "dossier", label: "dossier" }, { id: "signal", label: "signal" }, { id: "atlas", label: "atlas" }]} />
            <span className="label">{L("language", "dil")}</span>
            <Seg value={lang} onChange={(l: "en" | "tr") => setLang(l)} options={[{ id: "en", label: "EN" }, { id: "tr", label: "TR" }]} />
          </div>
        </Panel>

        <Panel title={L("Site database", "Site veritabanı")} meta={sites ? `${sites.active?.toLocaleString()} ${L("active", "aktif")}` : undefined}>
          {sites && (
            <p className="small">
              {L("Version", "Sürüm")} <span className="mono">{sites.generated}</span> · {sites.source === "update" ? L("updated copy", "güncellenmiş kopya") : L("bundled", "paketle gelen")} · {sites.count?.toLocaleString()} {L("sites", "site")}
            </p>
          )}
          <p className="muted small">{L("A nightly job re-tests every detector and publishes fixes — no app update needed.", "Her gece tüm dedektörler yeniden test edilir ve düzeltmeler yayımlanır; uygulama güncellemesi gerekmez.")}</p>
          <SitesUpdate onDone={load} />
        </Panel>

        <Panel title={L("Use CORVID from Claude / Cursor (MCP)", "CORVID'i Claude / Cursor'dan kullan (MCP)")}>
          <p className="muted small">{L("Add this to your MCP client config:", "Bunu MCP istemci yapılandırmana ekle:")}</p>
          <pre className="code">{MCP_SNIPPET}</pre>
          <CopyBtn text={MCP_SNIPPET} />
        </Panel>

        {paths && (
          <Panel title={L("Your data", "Verilerin")}>
            <ul className="paths">
              {Object.entries(paths).map(([k, v]) => (
                <li key={k}>
                  <span className="label">{k}</span>
                  <button className="linklike mono small" onClick={() => openPath(v as string)}>
                    <FolderOpen size={12} /> {v as string}
                  </button>
                </li>
              ))}
            </ul>
          </Panel>
        )}
      </div>
    </Page>
  );
}

const MCP_SNIPPET = `{
  "mcpServers": {
    "corvid": { "command": "corvid", "args": ["mcp"] }
  }
}`;

function Provider({ id, st, idx, last, onMove, onKey, s, save }: any) {
  const L = useL();
  const lang = useApp((x) => x.lang);
  const meta = AI_KEYS[id];
  const [test, setTest] = useState<any>(null);
  const [testing, setTesting] = useState(false);
  const [models, setModels] = useState<any[] | null>(null);
  const runTest = async () => {
    setTesting(true);
    const ev = await backend.call("ai.test", { provider: id });
    setTest(ev.find((e) => e.type === "ai.test"));
    setTesting(false);
  };
  const loadModels = async () => {
    const ev = await backend.call("ai.models", { provider: id }).catch(() => []);
    setModels((ev as any[]).find((e) => e.type === "ai.models")?.models ?? []);
  };
  return (
    <li className={`provider ${st?.configured ? "is-on" : ""}`}>
      <div className="provider__order">
        <button className="iconbtn" disabled={idx === 0} onClick={() => onMove(idx, -1)} aria-label="up">
          <ArrowUp size={12} />
        </button>
        <button className="iconbtn" disabled={last} onClick={() => onMove(idx, 1)} aria-label="down">
          <ArrowDown size={12} />
        </button>
      </div>
      <div className="provider__main">
        <span className="provider__name">
          {st?.label || id} {st?.configured ? <Check size={13} className="ok" /> : <X size={13} className="muted" />}
        </span>
        <span className="muted small">{meta?.note[lang === "tr" ? 1 : 0]}</span>
        <span className="mono small muted">
          {st?.model ? `${st.model}` : L("model: auto", "model: otomatik")}
          {st?.vision_model ? ` · vision ${st.vision_model}` : ""} · {st?.used_today ?? 0}/{st?.daily_limit} {L("today", "bugün")}
        </span>
      </div>
      <div className="provider__key">
        {id === "ollama" ? (
          <input className="input mono input--sm" defaultValue={s.ollama_url} onBlur={(e) => save({ ollama_url: e.target.value.trim() })} />
        ) : (
          <SecretInput set={st?.configured} onSave={(v: string) => onKey(id, v)} />
        )}
        <button className="linklike small" onClick={() => openExternal(meta.url)}>
          {L("get key", "anahtar al")} <ExternalLink size={11} />
        </button>
      </div>
      <div className="provider__test">
        {st?.configured && (
          <>
            <button className="btn btn--ghost btn--sm" onClick={runTest} disabled={testing}>
              {testing ? "…" : L("test", "test et")}
            </button>
            <button className="linklike small" onClick={loadModels}>
              {L("models", "modeller")}
            </button>
          </>
        )}
        {test && <span className={`small ${test.ok ? "ok" : "danger"}`}>{test.ok ? `✓ ${test.model}` : test.error?.slice(0, 90)}</span>}
      </div>
      {models && (
        <div className="provider__models">
          <select
            className="input input--sel input--sm mono"
            value={s.models?.[id] || ""}
            onChange={(e) => save({ models: { ...(s.models || {}), [id]: e.target.value || undefined } })}
          >
            <option value="">{L("text model: auto", "metin modeli: otomatik")}</option>
            {models.map((m) => (
              <option key={m.id} value={m.id}>
                {m.id}
              </option>
            ))}
          </select>
          <select
            className="input input--sel input--sm mono"
            value={s.vision_models?.[id] || ""}
            onChange={(e) => save({ vision_models: { ...(s.vision_models || {}), [id]: e.target.value || undefined } })}
          >
            <option value="">{L("vision model: auto", "görsel modeli: otomatik")}</option>
            {models
              .filter((m) => m.vision)
              .map((m) => (
                <option key={m.id} value={m.id}>
                  {m.id}
                </option>
              ))}
          </select>
        </div>
      )}
    </li>
  );
}

function SecretInput({ set, onSave }: { set: boolean; onSave: (v: string) => void }) {
  const L = useL();
  const [v, setV] = useState("");
  return (
    <form
      className="secret"
      onSubmit={(e) => {
        e.preventDefault();
        onSave(v);
        setV("");
      }}
    >
      <input className="input mono input--sm" type="password" autoComplete="off" value={v} onChange={(e) => setV(e.target.value)} placeholder={set ? "••••••••  (" + L("saved", "kayıtlı") + ")" : L("paste key", "anahtarı yapıştır")} />
      <button className="btn btn--ghost btn--sm" disabled={!v}>
        {L("save", "kaydet")}
      </button>
      {set && (
        <button type="button" className="linklike small" onClick={() => onSave("")}>
          {L("remove", "kaldır")}
        </button>
      )}
    </form>
  );
}

function KeyRow({ id, name, url, note, set, onSave }: { id: string; name: string; url: string; note: string; set: boolean; onSave: (n: string, v: string) => void }) {
  return (
    <li className={`keyrow ${set ? "is-on" : ""}`}>
      <span className="keyrow__name">
        {name} {set ? <Check size={13} className="ok" /> : null}
      </span>
      <span className="muted small">{note}</span>
      <SecretInput set={set} onSave={(v) => onSave(id, v)} />
      <button className="linklike small" onClick={() => openExternal(url)}>
        <ExternalLink size={11} />
      </button>
    </li>
  );
}

function Num({ label, v, min, max, onSave }: { label: string; v: number; min: number; max: number; onSave: (v: number) => void }) {
  return (
    <label className="num">
      <span className="label">{label}</span>
      <input className="input mono input--sm" type="number" min={min} max={max} defaultValue={v} onBlur={(e) => onSave(Math.max(min, Math.min(max, Number(e.target.value) || v)))} />
    </label>
  );
}

function SitesUpdate({ onDone }: { onDone: () => void }) {
  const L = useL();
  const [busy, setBusy] = useState(false);
  const [res, setRes] = useState<any>(null);
  return (
    <div className="row">
      <button
        className="btn btn--ghost btn--sm"
        disabled={busy}
        onClick={async () => {
          setBusy(true);
          const ev = await backend.call("sites.update").catch((e) => [{ type: "sites.update", ok: false, message: String(e) }]);
          setRes((ev as any[]).find((e) => e.type === "sites.update"));
          setBusy(false);
          onDone();
        }}
      >
        <RefreshCw size={13} /> {busy ? L("checking…", "kontrol ediliyor…") : L("Check for updates", "Güncellemeleri denetle")}
      </button>
      {res && <span className={`small ${res.ok ? "ok" : "muted"}`}>{res.ok ? (res.updated ? L("updated", "güncellendi") : L("already up to date", "zaten güncel")) : res.message}</span>}
    </div>
  );
}
