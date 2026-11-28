import { useEffect, useMemo, useState } from "react";
import { motion } from "motion/react";
import { Crosshair, Satellite, Sun } from "lucide-react";
import type { EngineEvent } from "../../lib/backend";
import { useApp } from "../../lib/store";
import { useL } from "../../lib/l";
import { addToCase, useTask } from "../../lib/task";
import { openExternal } from "../../lib/open";
import { useImageSource } from "../../lib/image";
import { Chip, CopyBtn, Dropzone, Ext, Facts, Page, Panel, Spinner, Thumb, Toggle } from "../../components/ui";
import { MapView, type Pin } from "../../components/MapView";

const SRC_LABEL: Record<string, [string, string]> = {
  exif: ["camera GPS", "kamera GPS"],
  ai: ["AI estimate", "AI tahmini"],
  area: ["area", "bölge"],
  landmark: ["landmark", "simge yapı"],
  business: ["storefront", "işletme"],
  street: ["street sign", "sokak tabelası"],
  mapillary: ["street-level match", "sokak görüntüsü eşleşmesi"],
};

export function Geolocate() {
  const L = useL();
  const lang = useApp((s) => s.lang);
  const takeIntent = useApp((s) => s.takeIntent);
  const intent = useApp((s) => s.intent);
  const img = useImageSource();
  const { run, busy, error, cancel } = useTask();
  const [events, setEvents] = useState<EngineEvent[]>([]);
  const [hint, setHint] = useState("");
  const [deep, setDeep] = useState(false);
  const [sel, setSel] = useState<string | null>(null);
  const [sat, setSat] = useState(false);
  const [saved, setSaved] = useState<string | null>(null);

  const locate = async (src = img.src) => {
    if (!src) return;
    setEvents([]);
    setSel(null);
    setSaved(null);
    await run("geo.locate", { ...src, hint, deep }, (e) => {
      setEvents((x) => [...x, e]);
      if (e.type === "geo.done" && e.best) setSel(e.best.id);
    });
  };

  useEffect(() => {
    const p = takeIntent("geo");
    if (p?.file_id || p?.url) {
      if (p.url && !p.file_id) img.setUrl(p.url);
      locate(p);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [intent]);

  const exif = events.find((e) => e.type === "geo.exif");
  const clues = events.find((e) => e.type === "geo.clues");
  const stage = [...events].reverse().find((e) => e.type === "geo.stage");
  const mapillary = events.find((e) => e.type === "geo.mapillary");
  const done = events.find((e) => e.type === "geo.done");
  const cands = useMemo(() => {
    const m = new Map<string, any>();
    for (const e of events) if (e.type === "geo.candidate") m.set(e.id, e);
    return [...m.values()].sort((a, b) => b.confidence - a.confidence);
  }, [events]);
  const pins: Pin[] = cands.map((c, i) => ({
    id: c.id,
    lat: c.lat,
    lon: c.lon,
    label: `${i + 1}. ${c.label}`,
    confidence: c.confidence,
    radius_km: c.radius_km,
    bearing: c.bearing,
    tone: i === 0 ? "accent" : "muted",
  }));
  const current = cands.find((c) => c.id === sel) || cands[0];

  const save = async () => {
    if (!current) return;
    const v = `${current.lat.toFixed(6)}, ${current.lon.toFixed(6)}`;
    const r = await addToCase(L("Geolocation", "Konum tespiti"), [
      { kind: "image", value: img.src?.file_id || img.src?.url || "image", data: { taken: exif?.taken, camera: exif?.camera } },
      { kind: "location", value: v, label: current.label, data: { lat: current.lat, lon: current.lon, confidence: current.confidence, sources: current.sources, url: current.links.google } },
    ], [{ src: `image:${img.src?.file_id || img.src?.url || "image"}`, dst: `location:${v}`, kind: "taken_at" }]);
    if (r) setSaved(L(`Saved to case #${r.id}`, `Dava #${r.id} dosyasına kaydedildi`));
  };

  return (
    <Page className="page--geo">
      <div className="geo">
        <aside className="geo__side">
          <div className="geo__head">
            <span className="label">{L("Geolocate", "Konum Bul")}</span>
            <h1 className="display geo__h1">{L("Where was this taken?", "Bu nerede çekildi?")}</h1>
          </div>
          <Dropzone
            preview={img.preview}
            compact={!!img.preview}
            onFile={async (f) => {
              const s = await img.setFile(f);
              if (s) locate(s);
            }}
            onUrl={(u) => locate(img.setUrl(u))}
          />
          <input className="input" value={hint} onChange={(e) => setHint(e.target.value)} placeholder={L("Optional hint: “probably Turkey, summer 2023”", "İsteğe bağlı ipucu: “muhtemelen İzmir, 2023 yazı”")} />
          <Toggle on={deep} onChange={setDeep} label={L("Keep searching even if GPS is embedded", "Fotoğrafta GPS olsa bile analize devam et")} />
          <div className="row">
            {busy ? (
              <button className="btn btn--ghost" onClick={cancel}>
                {L("Stop", "Durdur")}
              </button>
            ) : (
              <button className="btn btn--accent" disabled={!img.src} onClick={() => locate()}>
                <Crosshair size={14} aria-hidden="true" /> {L("Locate", "Konumu bul")}
              </button>
            )}
            {busy && <Spinner label={stageLabel(stage?.stage, L)} />}
          </div>
          {(img.err || error) && <div className="alert mono">{img.err || error}</div>}

          {exif && (
            <Panel title="EXIF">
              <Facts
                rows={[
                  [L("camera", "kamera"), exif.camera],
                  [L("taken", "çekim"), exif.taken && `${exif.taken}${exif.offset ? ` (${exif.offset})` : ""}`],
                  ["software", exif.software],
                  ["GPS", exif.gps ? `${exif.gps.lat}, ${exif.gps.lon}` : L("none — stripped or never recorded", "yok — silinmiş ya da hiç kaydedilmemiş")],
                ]}
              />
            </Panel>
          )}

          <div className="cands">
            {cands.map((c, i) => (
              <motion.button
                key={c.id}
                layout="position"
                initial={{ opacity: 0, x: -8 }}
                animate={{ opacity: 1, x: 0 }}
                className={`cand ${current?.id === c.id ? "is-on" : ""}`}
                onClick={() => setSel(c.id)}
              >
                <span className="cand__n display">{i + 1}</span>
                <span className="cand__main">
                  <span className="cand__t">{c.label}</span>
                  <span className="mono small muted">
                    {c.lat.toFixed(5)}, {c.lon.toFixed(5)} · ±{c.radius_km < 1 ? `${Math.round(c.radius_km * 1000)} m` : `${c.radius_km.toFixed(1)} km`}
                  </span>
                  <span className="chips">
                    {c.sources.map((s: string) => (
                      <Chip key={s}>{(SRC_LABEL[s] || [s, s])[lang === "tr" ? 1 : 0]}</Chip>
                    ))}
                  </span>
                </span>
                <span className="cand__conf mono">{Math.round(c.confidence * 100)}%</span>
              </motion.button>
            ))}
            {done && !cands.length && (
              <p className="muted">
                {L(
                  "No location could be derived. Add an AI key in Settings (Gemini works best) or give a hint.",
                  "Konum çıkarılamadı. Ayarlar'dan bir AI anahtarı ekle (en iyi Gemini çalışır) ya da bir ipucu ver.",
                )}
              </p>
            )}
          </div>
        </aside>

        <section className="geo__map">
          <MapView pins={pins} selected={current?.id} onSelect={setSel} satellite={sat} />
          <button className={`mapbtn ${sat ? "is-on" : ""}`} onClick={() => setSat(!sat)} aria-pressed={sat}>
            <Satellite size={14} aria-hidden="true" /> {L("satellite", "uydu")}
          </button>
          {current && (
            <motion.div className="geo__card" key={current.id} initial={{ opacity: 0, y: 12 }} animate={{ opacity: 1, y: 0 }}>
              <div className="geo__card-head">
                <span className="display geo__coords">
                  {current.lat.toFixed(6)}, {current.lon.toFixed(6)}
                </span>
                <CopyBtn text={`${current.lat}, ${current.lon}`} />
              </div>
              {current.reasoning && <p className="small">{current.reasoning}</p>}
              <div className="geo__links">
                <Ext href={current.links.google}>Google Maps</Ext>
                <Ext href={current.links.streetview}>Street View</Ext>
                <Ext href={current.links.satellite}>{L("Satellite", "Uydu")}</Ext>
                <Ext href={current.links.yandex}>Yandex</Ext>
                <Ext href={current.links.yandex_panorama}>{L("Yandex panorama", "Yandex panorama")}</Ext>
                <Ext href={current.links.apple}>Apple</Ext>
                <Ext href={current.links.osm}>OSM</Ext>
                <Ext href={current.links.mapillary}>Mapillary</Ext>
              </div>
              {current.sun && (
                <p className="small sun">
                  <Sun size={13} aria-hidden="true" /> {L("Sun at capture", "Çekim anında güneş")}: az {current.sun.azimuth}° · {L("elev", "yükseklik")} {current.sun.elevation}°
                  {current.sun.shadow && ` · ${L("shadows point", "gölgeler")} ${current.sun.shadow.azimuth}° (${L("length", "boy")} ×${current.sun.shadow.length_ratio})`}
                </p>
              )}
              <div className="row">
                <button className="btn btn--ghost btn--sm" onClick={save}>
                  {L("Save to case", "Davaya kaydet")}
                </button>
                {saved && <span className="ok small">{saved}</span>}
              </div>
            </motion.div>
          )}
        </section>

        {(clues || mapillary) && (
          <aside className="geo__clues">
            {clues && !clues.error && (
              <>
                <span className="label">
                  {L("Analyst notes", "Analist notları")} · {clues.provider}
                </span>
                <p className="display geo__guess">{[clues.city, clues.region, clues.country].filter(Boolean).join(", ")}</p>
                {clues.visible_text?.length > 0 && <p className="mono small">“{clues.visible_text.slice(0, 8).join("” · “")}”</p>}
                <ul className="clues">
                  {(clues.clues || []).map((c: any, i: number) => (
                    <li key={i}>
                      <span className="mono clues__k">{c.type}</span> {c.detail}
                    </li>
                  ))}
                </ul>
              </>
            )}
            {clues?.error && <p className="muted small">{clues.error}</p>}
            {mapillary && mapillary.images?.length > 0 && (
              <>
                <span className="label">{L("Street-level candidates", "Sokak düzeyi adaylar")}</span>
                <div className="mly">
                  {mapillary.images.map((m: any) => (
                    <button key={m.id} className="mly__i" onClick={() => openExternal(m.url)}>
                      <Thumb src={m.thumb} />
                      <span className="mono small">{Math.round((m.match || 0) * 100)}%</span>
                    </button>
                  ))}
                </div>
              </>
            )}
          </aside>
        )}
      </div>
    </Page>
  );
}

function stageLabel(s: string | undefined, L: (a: string, b: string) => string) {
  return ({ ai: L("reading visual clues", "görsel ipuçları okunuyor"), osm: L("matching OpenStreetMap", "OpenStreetMap ile eşleştiriliyor"), mapillary: L("comparing street imagery", "sokak görüntüleri karşılaştırılıyor") } as any)[s || ""] || L("reading metadata", "üst veri okunuyor");
}
