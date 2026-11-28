import { useEffect, useState } from "react";
import { ArrowUpRight, FolderOpen, MapPin, ScanSearch, Sparkles } from "lucide-react";
import type { EngineEvent } from "../../lib/backend";
import { useApp } from "../../lib/store";
import { useL } from "../../lib/l";
import { openPath, useTask } from "../../lib/task";
import { openExternal } from "../../lib/open";
import { useImageSource } from "../../lib/image";
import { Chip, Dropzone, Empty, Ext, Page, PageHead, Panel, Spinner, Thumb, Toggle } from "../../components/ui";

export function ReverseImage() {
  const L = useL();
  const takeIntent = useApp((s) => s.takeIntent);
  const intent = useApp((s) => s.intent);
  const goWith = useApp((s) => s.goWith);
  const settingsUpload = useApp((s) => s.settings?.temp_upload);
  const img = useImageSource();
  const { run, busy, error } = useTask();
  const [events, setEvents] = useState<EngineEvent[]>([]);
  const [publish, setPublish] = useState<boolean>(!!settingsUpload);
  const [useAi, setUseAi] = useState(true);
  const [tab, setTab] = useState<"search" | "compare">("search");

  const search = async (src = img.src) => {
    if (!src) return;
    setEvents([]);
    await run("image.search", { ...src, publish, use_ai: useAi }, (e) => setEvents((x) => [...x, e]));
  };

  useEffect(() => {
    const p = takeIntent("image");
    if (p?.url) {
      const s = img.setUrl(p.url);
      search(s);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [intent]);

  const info = events.find((e) => e.type === "image.info");
  const local = events.find((e) => e.type === "image.local");
  const engines = events.find((e) => e.type === "image.engines");
  const sauce = events.find((e) => e.type === "image.saucenao");
  const ai = events.find((e) => e.type === "image.ai");
  const web = events.filter((e) => e.type === "search.results");

  return (
    <Page>
      <PageHead
        label={L("Reverse Image", "Tersine Görsel")}
        title={L("Where else does this picture live?", "Bu görsel başka nerede var?")}
        sub={L(
          "Instant offline match against every profile photo CORVID has seen (same face, same picture), then Google Lens, Yandex, Bing, TinEye, SauceNAO and an AI read of the image.",
          "Önce CORVID'in gördüğü tüm profil fotoğraflarında anında çevrimdışı eşleşme (aynı yüz, aynı fotoğraf), ardından Google Lens, Yandex, Bing, TinEye, SauceNAO ve görselin AI ile okunması.",
        )}
      >
        <div className="seg">
          <button className={`seg__btn ${tab === "search" ? "is-on" : ""}`} onClick={() => setTab("search")}>
            {L("search", "ara")}
          </button>
          <button className={`seg__btn ${tab === "compare" ? "is-on" : ""}`} onClick={() => setTab("compare")}>
            {L("compare two", "iki görseli karşılaştır")}
          </button>
        </div>
      </PageHead>
      {tab === "compare" ? (
        <Compare />
      ) : (
        <div className="imgs">
          <aside className="imgs__side">
            <Dropzone
              preview={img.preview}
              onFile={async (f) => {
                const s = await img.setFile(f);
                if (s) search(s);
              }}
              onUrl={(u) => search(img.setUrl(u))}
            />
            {img.uploading && <Spinner label={L("uploading to local store", "yerel depoya alınıyor")} />}
            {(img.err || error) && <div className="alert mono">{img.err || error}</div>}
            <Toggle
              on={publish}
              onChange={setPublish}
              label={L("Temporary public link for web engines", "Web motorları için geçici bağlantı")}
              hint={L("Local files are sent to litterbox.catbox.moe and deleted after 1 hour, so engines can fetch them. Off = nothing leaves your PC except via the buttons you click.", "Yerel dosya litterbox.catbox.moe'ya gönderilir ve 1 saat sonra silinir; motorlar görseli böyle çekebilir. Kapalıyken, tıkladığın düğmeler dışında hiçbir şey bilgisayarından çıkmaz.")}
            />
            <Toggle on={useAi} onChange={setUseAi} label={L("AI description & search queries", "AI açıklaması ve arama sorguları")} />
            <div className="row">
              <button className="btn btn--accent" disabled={!img.src || busy} onClick={() => search()}>
                <ScanSearch size={14} aria-hidden="true" /> {busy ? L("Searching…", "Aranıyor…") : L("Search", "Ara")}
              </button>
              {img.src && (
                <button className="btn btn--ghost btn--sm" onClick={() => goWith("geo", img.src)}>
                  <MapPin size={14} aria-hidden="true" /> {L("Geolocate", "Konumunu bul")}
                </button>
              )}
              {img.src && (
                <button className="btn btn--ghost btn--sm" onClick={() => goWith("forensics", img.src)}>
                  {L("Forensics", "Adli analiz")}
                </button>
              )}
            </div>
            {info && (
              <dl className="facts small">
                <dt>size</dt>
                <dd className="mono">
                  {info.w}×{info.h} · {(info.size / 1024).toFixed(0)} KB
                </dd>
                <dt>phash</dt>
                <dd className="mono">{info.phash}</dd>
              </dl>
            )}
          </aside>
          <div className="imgs__main">
            {!events.length && !busy ? (
              <Empty title={L("Drop a face, a screenshot, a product, a place.", "Bir yüz, ekran görüntüsü, ürün ya da yer bırak.")} />
            ) : (
              <>
                <Panel title={L("Instant match — CORVID's photo index", "Anında eşleşme — CORVID fotoğraf dizini")} meta={local ? `${local.indexed} ${L("indexed", "dizinde")} · ${local.faces} ${L("faces in query", "yüz")}` : undefined}>
                  {!local ? (
                    <Spinner />
                  ) : local.matches.length === 0 ? (
                    <p className="muted">
                      {L(
                        "No match yet. Every username scan adds the profile photos it finds to this index, so it grows with each investigation.",
                        "Henüz eşleşme yok. Her kullanıcı adı taraması bulduğu profil fotoğraflarını bu dizine ekler; dizin her soruşturmayla büyür.",
                      )}
                    </p>
                  ) : (
                    <div className="matches">
                      {local.matches.map((m: any) => (
                        <button key={m.url} className="match" onClick={() => m.account_url && openExternal(m.account_url)}>
                          <Thumb src={m.url} className="match__img" />
                          <span className="match__t">{m.site}</span>
                          <span className="mono small">{m.label}</span>
                          <Chip tone={m.kind === "same face" || m.kind === "same image" ? "accent" : ""}>
                            {m.kind} · {m.score.toFixed(2)}
                          </Chip>
                        </button>
                      ))}
                    </div>
                  )}
                </Panel>
                <Panel title={L("Web engines", "Web motorları")} meta={engines?.url ? L("public link ready", "genel bağlantı hazır") : L("upload mode", "yükleme modu")}>
                  {!engines ? (
                    <Spinner />
                  ) : (
                    <>
                      {!engines.url && (
                        <p className="muted small">
                          {L("Local file: each engine opens its upload page — drag the file in. ", "Yerel dosya: her motor yükleme sayfasını açar — dosyayı sürükle. ")}
                          {info?.path && (
                            <button className="linklike" onClick={() => openPath(info.path, true)}>
                              <FolderOpen size={12} /> {L("show file", "dosyayı göster")}
                            </button>
                          )}
                        </p>
                      )}
                      <div className="engines">
                        {engines.engines.map((e: any) => (
                          <button key={e.id} className="engine" onClick={() => openExternal(e.url)}>
                            <span>{e.name}</span>
                            <ArrowUpRight size={13} aria-hidden="true" />
                          </button>
                        ))}
                      </div>
                    </>
                  )}
                </Panel>
                {sauce && (
                  <Panel title="SauceNAO" meta={sauce.results.length}>
                    <div className="matches">
                      {sauce.results.map((r: any, i: number) => (
                        <button key={i} className="match" onClick={() => r.urls[0] && openExternal(r.urls[0])}>
                          <Thumb src={r.thumb} className="match__img" />
                          <span className="match__t">{r.title || r.index}</span>
                          <Chip tone="accent">{r.similarity}%</Chip>
                        </button>
                      ))}
                    </div>
                  </Panel>
                )}
                {ai && (
                  <Panel title={<><Sparkles size={12} /> {L("AI read", "AI okuması")}</>} meta={ai.provider}>
                    {ai.error ? (
                      <p className="muted small">{ai.error}</p>
                    ) : (
                      <>
                        <p>{ai.description}</p>
                        {ai.visible_text?.length > 0 && (
                          <p className="mono small">
                            “{ai.visible_text.join("” · “")}”
                          </p>
                        )}
                        <div className="chips">
                          {(ai.entities || []).map((x: string) => (
                            <Chip key={x}>{x}</Chip>
                          ))}
                        </div>
                      </>
                    )}
                  </Panel>
                )}
                {web.map((w) => (
                  <Panel key={w.query} title={`${L("Web", "Web")}: ${w.query}`}>
                    <ol className="serp">
                      {w.results.slice(0, 8).map((r: any) => (
                        <li key={r.url}>
                          <button className="linklike serp__t" onClick={() => openExternal(r.url)}>
                            {r.title || r.url}
                          </button>
                          <span className="mono muted small serp__u">{r.url}</span>
                        </li>
                      ))}
                    </ol>
                    <div className="chips">
                      {Object.entries(w.links || {}).map(([k, v]) => (
                        <Ext key={k} href={v as string}>
                          {k}
                        </Ext>
                      ))}
                    </div>
                  </Panel>
                ))}
              </>
            )}
          </div>
        </div>
      )}
    </Page>
  );
}

function Compare() {
  const L = useL();
  const a = useImageSource();
  const b = useImageSource();
  const { run, busy } = useTask();
  const [res, setRes] = useState<any>(null);
  return (
    <div className="compare">
      <Dropzone preview={a.preview} onFile={(f) => a.setFile(f)} onUrl={(u) => a.setUrl(u)} compact />
      <Dropzone preview={b.preview} onFile={(f) => b.setFile(f)} onUrl={(u) => b.setUrl(u)} compact />
      <div className="compare__res">
        <button className="btn btn--accent" disabled={!a.src || !b.src || busy} onClick={() => run("image.compare", { a: a.src, b: b.src }, (e) => e.type === "image.compare" && setRes(e))}>
          {busy ? L("Comparing…", "Karşılaştırılıyor…") : L("Compare", "Karşılaştır")}
        </button>
        {res && (
          <>
            <p className="display compare__verdict">{verdict(res.verdict, L)}</p>
            <dl className="facts">
              <dt>{L("face", "yüz")}</dt>
              <dd className="mono">{res.face_similarity ?? "—"} (≥ 0.363 = {L("same", "aynı")})</dd>
              <dt>{L("faces", "yüzler")}</dt>
              <dd className="mono">
                {res.faces_a} / {res.faces_b}
              </dd>
              <dt>{L("picture", "görsel")}</dt>
              <dd className="mono">
                pHash Δ {res.hash_distance} {res.hash_distance <= 8 ? L("(same picture)", "(aynı görsel)") : ""}
              </dd>
              <dt>{L("scene", "sahne")}</dt>
              <dd className="mono">ORB {res.scene_match}</dd>
            </dl>
          </>
        )}
      </div>
    </div>
  );
}

function verdict(v: string, L: (a: string, b: string) => string) {
  return ({
    "same person": L("Same person", "Aynı kişi"),
    "possibly same person": L("Possibly the same person", "Muhtemelen aynı kişi"),
    "different people": L("Different people", "Farklı kişiler"),
    "no faces to compare": L("No faces to compare", "Karşılaştırılacak yüz yok"),
  } as any)[v] || v;
}
