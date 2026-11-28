import { useEffect, useState } from "react";
import type { EngineEvent } from "../../lib/backend";
import { useApp } from "../../lib/store";
import { useL } from "../../lib/l";
import { useTask } from "../../lib/task";
import { Empty, Field, Page, PageHead } from "../../components/ui";
import { DomainView, IpView } from "../person/Lookup";

const IP = /^(\d{1,3}\.){3}\d{1,3}$|^[0-9a-f:]{3,39}$/i;

export function Infrastructure() {
  const L = useL();
  const takeIntent = useApp((s) => s.takeIntent);
  const intent = useApp((s) => s.intent);
  const { run, busy, cancel, error } = useTask();
  const [q, setQ] = useState("");
  const [events, setEvents] = useState<EngineEvent[]>([]);
  const [mode, setMode] = useState<"domain" | "ip" | null>(null);

  const go = async (v = q) => {
    const s = v.trim().replace(/^https?:\/\//, "").split("/")[0];
    if (!s) return;
    setQ(s);
    setEvents([]);
    const isIp = IP.test(s) && s.includes(s.includes(":") ? ":" : ".");
    setMode(isIp ? "ip" : "domain");
    await run(isIp ? "ip.lookup" : "domain.lookup", isIp ? { ip: s } : { domain: s }, (e) => setEvents((x) => [...x, e]));
  };

  useEffect(() => {
    const p = takeIntent("infra");
    if (p?.query) {
      setQ(p.query);
      if (p.autostart) go(p.query);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [intent]);

  return (
    <Page>
      <PageHead
        label={L("Infrastructure", "Altyapı")}
        title={mode ? q : L("Domains & IPs, mapped.", "Alan adları ve IP'ler, haritada.")}
        sub={L(
          "DNS, RDAP registration, every subdomain ever issued a certificate (crt.sh), archive history, hosting location, open ports and known CVEs (Shodan InternetDB).",
          "DNS, RDAP kaydı, sertifika almış tüm alt alan adları (crt.sh), arşiv geçmişi, barındırma konumu, açık portlar ve bilinen CVE'ler (Shodan InternetDB).",
        )}
      >
        <Field value={q} onChange={setQ} onSubmit={() => go()} busy={busy} onStop={cancel} placeholder="example.com · 1.1.1.1" cta={L("Profile", "İncele")} autoFocus />
      </PageHead>
      {error && <div className="alert mono">{error}</div>}
      {!mode ? (
        <Empty title={L("Who runs it, where it lives, what it exposes.", "Kim işletiyor, nerede duruyor, neyi açığa çıkarıyor.")} />
      ) : (
        <div className="lookup">
          <div className="lookup__grid">{mode === "domain" ? <DomainView events={events} /> : <IpView events={events} />}</div>
        </div>
      )}
    </Page>
  );
}
