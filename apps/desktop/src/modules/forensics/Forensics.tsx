import { useEffect, useState } from "react";
import { MapPin } from "lucide-react";
import type { EngineEvent } from "../../lib/backend";
import { useApp } from "../../lib/store";
import { useL } from "../../lib/l";
import { useTask } from "../../lib/task";
import { useImageSource } from "../../lib/image";
import { Chip, CopyBtn, Dropzone, Empty, Ext, Facts, Page, PageHead, Panel, Spinner, levelTone } from "../../components/ui";

export function Forensics() {
  const L = useL();
  const takeIntent = useApp((s) => s.takeIntent);
  const intent = useApp((s) => s.intent);
  const goWith = useApp((s) => s.goWith);
  const img = useImageSource();
  const { run, busy, error } = useTask();
  const [events, setEvents] = useState<EngineEvent[]>([]);
  const [split, setSplit] = useState(50);
  const [showFaces, setShowFaces] = useState(true);

  const analyse = async (src = img.src) => {
    if (!src) return;
    setEvents([]);
    await run("forensics.analyze", src, (e) => setEvents((x) => [...x, e]));
  };
  useEffect(() => {
    const p = takeIntent("forensics");
    if (p?.file_id || p?.url) {
      if (p.url && !p.file_id) img.setUrl(p.url);
      analyse(p);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [intent]);

  const r = events.find((e) => e.type === "forensics.result");
  const ela = events.find((e) => e.type === "forensics.ela");
  const ex = r?.exif || {};

  return (
    <Page>
      <PageHead
        label={L("Media Forensics", "Medya Adli Analiz")}
        title={L("Was it edited, generated, or where was it shot?", "Düzenlenmiş mi, üretilmiş mi, nerede çekilmiş?")}
        sub={L(
          "Full EXIF/XMP, GPS and bearing, AI-generation markers, C2PA credentials, JPEG quality, thumbnail mismatch and Error Level Analysis — all offline.",
          "Tam EXIF/XMP, GPS ve yön, AI üretim izleri, C2PA kimlik bilgileri, JPEG kalitesi, küçük resim uyuşmazlığı ve Hata Seviyesi Analizi — tamamı çevrimdışı.",
        )}
      />
      <div className="imgs">
        <aside className="imgs__side">
          <Dropzone
            preview={img.preview}
            onFile={async (f) => {
              const s = await img.setFile(f);
              if (s) analyse(s);
            }}
            onUrl={(u) => analyse(img.setUrl(u))}
          />
          {busy && <Spinner label={L("analysing", "analiz ediliyor")} />}
          {(img.err || error) && <div className="alert mono">{img.err || error}</div>}
          {r && !r.error && (
            <Panel title={L("File", "Dosya")}>
              <Facts
                rows={[
                  ["format", `${r.format} · ${r.width}×${r.height} · ${r.mode}${r.frames > 1 ? ` · ${r.frames} frames` : ""}`],
                  ["size", `${(r.size / 1024).toFixed(1)} KB`],
                  ["jpeg q", r.jpeg_quality ? `~${r.jpeg_quality}` : undefined],
                  ["faces", String(r.faces?.length ?? 0)],
                  ["md5", <span className="mono small">{r.md5}</span>],
                  ["sha256", <span className="mono small break">{r.sha256} <CopyBtn text={r.sha256} /></span>],
                  ["phash", <span className="mono small">{r.phash}</span>],
                ]}
              />
            </Panel>
          )}
        </aside>
        <div className="imgs__main">
          {!r ? (
            !busy && <Empty title={L("Every file has a past.", "Her dosyanın bir geçmişi var.")} />
          ) : r.error ? (
            <div className="alert mono">{r.error}</div>
          ) : (
            <>
              <Panel title={L("Findings", "Bulgular")} meta={r.findings.length}>
                {r.findings.length === 0 ? (
                  <p className="muted">{L("Nothing suspicious in metadata. ELA below shows compression consistency.", "Üst veride şüpheli bir şey yok. Aşağıdaki ELA sıkıştırma tutarlılığını gösterir.")}</p>
                ) : (
                  <ul className="findings">
                    {r.findings.map((f: any, i: number) => (
                      <li key={i} className={`finding tone-${levelTone(f.level)}`}>
                        <Chip tone={levelTone(f.level)}>{f.level}</Chip> {f.text}
                      </li>
                    ))}
                  </ul>
                )}
                {ex.gps && (
                  <div className="row">
                    <Ext href={`https://www.google.com/maps/search/?api=1&query=${ex.gps.lat},${ex.gps.lon}`}>Google Maps</Ext>
                    <button className="btn btn--ghost btn--sm" onClick={() => goWith("geo", img.src)}>
                      <MapPin size={13} /> {L("Open in Geolocate", "Konum Bul'da aç")}
                    </button>
                  </div>
                )}
              </Panel>
              {ela?.image && img.preview && (
                <Panel
                  title={L("Error Level Analysis", "Hata Seviyesi Analizi (ELA)")}
                  meta={L("drag to compare", "karşılaştırmak için kaydır")}
                  actions={
                    <label className="small">
                      <input type="checkbox" checked={showFaces} onChange={(e) => setShowFaces(e.target.checked)} /> {L("faces", "yüzler")}
                    </label>
                  }
                >
                  <div className="ela" style={{ ["--split" as any]: `${split}%` }}>
                    <img src={img.preview} alt="" className="ela__a" />
                    <img src={ela.image} alt="ELA" className="ela__b" />
                    {showFaces &&
                      r.faces?.map((f: any, i: number) => (
                        <span
                          key={i}
                          className="ela__face"
                          style={{ left: `${(f.box[0] / r.width) * 100}%`, top: `${(f.box[1] / r.height) * 100}%`, width: `${(f.box[2] / r.width) * 100}%`, height: `${(f.box[3] / r.height) * 100}%` }}
                        />
                      ))}
                    <input className="ela__range" type="range" min={0} max={100} value={split} onChange={(e) => setSplit(Number(e.target.value))} aria-label="split" />
                  </div>
                  <p className="muted small">
                    {L(
                      "Regions that were pasted or retouched often recompress differently and glow brighter than their surroundings. Uniform noise is normal; text and sharp edges are always bright.",
                      "Sonradan yapıştırılan veya rötuşlanan bölgeler çoğunlukla farklı sıkışır ve çevresinden daha parlak görünür. Düzgün dağılmış gürültü normaldir; yazılar ve keskin kenarlar her zaman parlaktır.",
                    )}
                  </p>
                </Panel>
              )}
              <div className="lookup__grid">
                <Panel title={L("Camera & capture", "Kamera ve çekim")}>
                  <Facts
                    rows={[
                      ["camera", [ex.make, ex.model].filter(Boolean).join(" ")],
                      ["lens", ex.lens],
                      ["serial", ex.serial],
                      ["taken", ex.taken && `${ex.taken}${ex.offset ? ` ${ex.offset}` : ""}`],
                      ["modified", ex.modified],
                      ["software", ex.software],
                      ["artist", ex.artist],
                      ["settings", [ex.focal, ex.fnumber && `f/${ex.fnumber}`, ex.exposure && `${ex.exposure}s`, ex.iso && `ISO ${ex.iso}`].filter(Boolean).join(" · ")],
                      ["GPS", ex.gps ? `${ex.gps.lat}, ${ex.gps.lon}${ex.gps.bearing !== undefined ? ` · ${L("facing", "yön")} ${ex.gps.bearing}°` : ""}${ex.gps.alt !== undefined ? ` · ${ex.gps.alt} m` : ""}` : undefined],
                    ]}
                  />
                </Panel>
                {Object.keys(r.xmp || {}).length > 0 && (
                  <Panel title="XMP">
                    <Facts rows={Object.entries(r.xmp).map(([k, v]) => [k, Array.isArray(v) ? v.join(", ") : String(v)] as [string, string])} />
                  </Panel>
                )}
                {Object.keys(r.png_text || {}).length > 0 && (
                  <Panel title={L("Embedded text (PNG)", "Gömülü metin (PNG)")}>
                    {Object.entries(r.png_text).map(([k, v]) => (
                      <details key={k} className="pre">
                        <summary className="mono">{k}</summary>
                        <pre>{String(v)}</pre>
                      </details>
                    ))}
                  </Panel>
                )}
                <Panel title={L("All tags", "Tüm etiketler")} meta={Object.keys(ex.tags || {}).length} className="panel--wide">
                  <details className="pre">
                    <summary className="mono">EXIF</summary>
                    <dl className="facts facts--dense">
                      {Object.entries(ex.tags || {}).map(([k, v]) => (
                        <TagRow key={k} k={k} v={String(v)} />
                      ))}
                    </dl>
                  </details>
                </Panel>
              </div>
            </>
          )}
        </div>
      </div>
    </Page>
  );
}

function TagRow({ k, v }: { k: string; v: string }) {
  return (
    <>
      <dt>{k}</dt>
      <dd className="mono small">{v}</dd>
    </>
  );
}
