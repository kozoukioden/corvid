import { useEffect, useState } from "react";
import { RefreshCw } from "lucide-react";
import { useApp } from "../../lib/store";
import { useL } from "../../lib/l";
import { useTask } from "../../lib/task";
import { Chip, Facts, Meter, Page, PageHead, Panel, Spinner, levelTone } from "../../components/ui";

export function Opsec() {
  const L = useL();
  const go = useApp((s) => s.go);
  const { run, busy } = useTask();
  const [st, setSt] = useState<any>(null);
  const load = () => run("opsec.status", {}, (e) => e.type === "opsec.status" && setSt(e));
  useEffect(() => {
    load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  const tone = st ? (st.score >= 85 ? "ok" : st.score >= 60 ? "warn" : "danger") : "";
  return (
    <Page>
      <PageHead
        label="OPSEC"
        title={L("What do the sites you check see about you?", "Kontrol ettiğin siteler senin hakkında ne görüyor?")}
        sub={L(
          "CORVID only sends passive requests, but every request still comes from somewhere. Check your exit IP, DNS, proxy and which data leaves the PC.",
          "CORVID yalnızca pasif istekler gönderir, ama her istek bir yerden çıkar. Çıkış IP'ni, DNS'i, proxy'yi ve bilgisayardan hangi verinin çıktığını kontrol et.",
        )}
      >
        <button className="btn btn--ghost" onClick={load} disabled={busy}>
          <RefreshCw size={14} aria-hidden="true" /> {L("Re-check", "Yeniden kontrol")}
        </button>
      </PageHead>
      {!st ? (
        <div className="lookup">
          <Spinner label={L("checking exit IP", "çıkış IP'si kontrol ediliyor")} />
        </div>
      ) : (
        <div className="lookup">
          <div className="lookup__grid">
            <Panel title={L("Score", "Skor")}>
              <span className={`display fp__n tone-${tone}`}>{st.score}</span>
              <Meter value={st.score} tone={tone} />
            </Panel>
            <Panel title={L("Targets see you as", "Hedefler seni şöyle görüyor")}>
              <Facts
                rows={[
                  ["IP", <span className="mono">{st.seen_as.ip || st.seen_as.error}</span>],
                  [L("place", "yer"), [st.seen_as.city, st.seen_as.country].filter(Boolean).join(", ")],
                  ["ISP", st.seen_as.isp],
                  ["ASN", st.seen_as.asn ? `AS${st.seen_as.asn} ${st.seen_as.org || ""}` : undefined],
                  ["Tor", st.tor ? L("yes", "evet") : L("no", "hayır")],
                  ["proxy", st.proxy || L("none", "yok")],
                  ["DNS", st.doh ? "DoH · " + new URL(st.doh).hostname : L("system resolver", "sistem çözümleyici")],
                ]}
              />
              {st.direct && (
                <p className="small muted">
                  {L("Real IP (without proxy)", "Gerçek IP (proxy olmadan)")}: <span className="mono">{st.direct.ip}</span>
                </p>
              )}
            </Panel>
            <Panel title={L("Checks", "Kontroller")} className="panel--wide">
              <ul className="findings">
                {st.checks.map((c: any) => (
                  <li key={c.id} className={`finding tone-${levelTone(c.level)}`}>
                    <Chip tone={levelTone(c.level)}>{c.level}</Chip> {c.text}
                  </li>
                ))}
              </ul>
              <button className="btn btn--ghost btn--sm" onClick={() => go("settings")}>
                {L("Proxy / Tor / DNS settings", "Proxy / Tor / DNS ayarları")}
              </button>
            </Panel>
            <Panel title={L("Good practice", "İyi uygulamalar")} className="panel--wide">
              <ol className="plan">
                <li>{L("Investigate from a VPN or Tor exit (Settings → proxy socks5h://127.0.0.1:9050).", "VPN ya da Tor çıkışından araştır (Ayarlar → proxy socks5h://127.0.0.1:9050).")}</li>
                <li>{L("Open profiles in a separate browser profile that is not logged into your own accounts.", "Profilleri kendi hesaplarına giriş yapılmamış ayrı bir tarayıcı profilinde aç.")}</li>
                <li>{L("LinkedIn, VK and some forums show the target who viewed them when you are logged in.", "LinkedIn, VK ve bazı forumlar, giriş yapmışken profili kimin görüntülediğini hedefe gösterir.")}</li>
                <li>{L("Never interact (follow, like, message) from an account tied to you.", "Sana bağlı bir hesaptan asla etkileşime girme (takip, beğeni, mesaj).")}</li>
                <li>{L("Use local Ollama for AI if case material must not leave the machine.", "Dava materyali bilgisayardan çıkmamalıysa AI için yerel Ollama kullan.")}</li>
              </ol>
            </Panel>
          </div>
        </div>
      )}
    </Page>
  );
}
