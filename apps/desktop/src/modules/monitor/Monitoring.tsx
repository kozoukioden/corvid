import { useCallback, useEffect, useState } from "react";
import { Pause, Play, RefreshCw, Trash2 } from "lucide-react";
import { backend } from "../../lib/backend";
import { useApp } from "../../lib/store";
import { fmtDate, useL } from "../../lib/l";
import { useTask } from "../../lib/task";
import { Empty, Page, PageHead, Panel, Seg, Spinner } from "../../components/ui";

type Kind = "username" | "email" | "domain" | "url";

export function Monitoring() {
  const L = useL();
  const lang = useApp((s) => s.lang);
  const setUnseen = useApp((s) => s.setMonitorUnseen);
  const [data, setData] = useState<any>(null);
  const [kind, setKind] = useState<Kind>("username");
  const [target, setTarget] = useState("");
  const [interval, setIntervalH] = useState("24");
  const adder = useTask();
  const runner = useTask();

  const load = useCallback(async () => {
    const ev = await backend.call("monitor.list");
    const d = ev.find((e) => e.type === "monitor.list");
    setData(d);
    if (d?.unseen) {
      await backend.call("monitor.seen");
      setUnseen(0);
    }
  }, [setUnseen]);
  useEffect(() => {
    load();
    const t = setInterval(load, 60_000);
    return () => clearInterval(t);
  }, [load]);

  const add = async () => {
    if (!target.trim()) return;
    await adder.run("monitor.add", { kind, target: target.trim(), interval_h: Number(interval), baseline: true }, () => {});
    setTarget("");
    load();
  };

  return (
    <Page>
      <PageHead
        label={L("Monitoring", "Takip")}
        title={L("Know the moment something changes.", "Bir şey değiştiği anda haberin olsun.")}
        sub={L(
          "New accounts under a handle, new breaches for an e-mail, new subdomains or DNS changes, page edits. Checks run in the background while CORVID is open.",
          "Bir kullanıcı adında yeni hesaplar, bir e-postada yeni sızıntılar, yeni alt alan adları veya DNS değişiklikleri, sayfa düzenlemeleri. Kontroller CORVID açıkken arka planda çalışır.",
        )}
      />
      <div className="mon">
        <Panel title={L("Add a watch", "Takip ekle")} className="mon__add">
          <Seg
            value={kind}
            onChange={setKind}
            options={[
              { id: "username", label: L("username", "kullanıcı adı") },
              { id: "email", label: L("e-mail", "e-posta") },
              { id: "domain", label: L("domain", "alan adı") },
              { id: "url", label: "URL" },
            ]}
          />
          <form
            className="field"
            onSubmit={(e) => {
              e.preventDefault();
              add();
            }}
          >
            <input className="input mono" value={target} onChange={(e) => setTarget(e.target.value)} placeholder={kind === "url" ? "https://…" : kind === "email" ? "name@mail.com" : kind === "domain" ? "example.com" : "handle"} />
            <select className="input input--sel" value={interval} onChange={(e) => setIntervalH(e.target.value)} aria-label="interval">
              <option value="6">6 h</option>
              <option value="12">12 h</option>
              <option value="24">24 h</option>
              <option value="72">3 d</option>
              <option value="168">7 d</option>
            </select>
            <button className="btn btn--accent" disabled={!target.trim() || adder.busy}>
              {adder.busy ? L("Taking baseline…", "Başlangıç durumu alınıyor…") : L("Watch", "Takip et")}
            </button>
          </form>
        </Panel>
        {!data ? (
          <Spinner />
        ) : !data.monitors.length ? (
          <Empty title={L("Nothing watched yet.", "Henüz takip edilen bir şey yok.")} />
        ) : (
          <div className="mon__grid">
            <Panel title={L("Watches", "Takipler")} meta={data.monitors.length}>
              <ul className="watches">
                {data.monitors.map((m: any) => (
                  <li key={m.id} className={`watch ${m.enabled ? "" : "is-off"}`}>
                    <span className="mono watch__k">{m.kind}</span>
                    <span className="watch__t">{m.target}</span>
                    <span className="mono small muted">
                      {L("every", "her")} {m.interval_h}h · {L("last", "son")} {m.last_run ? fmtDate(m.last_run, lang) : "—"}
                    </span>
                    <span className="watch__btns">
                      <button className="iconbtn" aria-label="run now" disabled={runner.busy} onClick={() => runner.run("monitor.run", { id: m.id }, () => {}).then(load)}>
                        <RefreshCw size={13} />
                      </button>
                      <button className="iconbtn" aria-label="pause" onClick={() => backend.call("monitor.toggle", { id: m.id, enabled: !m.enabled }).then(load)}>
                        {m.enabled ? <Pause size={13} /> : <Play size={13} />}
                      </button>
                      <button className="iconbtn" aria-label="remove" onClick={() => backend.call("monitor.remove", { id: m.id }).then(load)}>
                        <Trash2 size={13} />
                      </button>
                    </span>
                  </li>
                ))}
              </ul>
              {runner.busy && <Spinner label={L("checking", "kontrol ediliyor")} />}
            </Panel>
            <Panel title={L("Changes", "Değişiklikler")} meta={data.events.length}>
              {!data.events.length ? (
                <p className="muted">{L("No changes since the baseline.", "Başlangıçtan beri değişiklik yok.")}</p>
              ) : (
                <ol className="changes">
                  {data.events.map((e: any) => (
                    <li key={e.id} className={e.seen ? "" : "is-new"}>
                      <span className="mono small muted">{fmtDate(e.ts, lang)}</span>
                      <span className="mono watch__k">{e.kind}</span> <b>{e.target}</b>
                      <ul>
                        {e.summary.map((s: string, i: number) => (
                          <li key={i}>{s}</li>
                        ))}
                      </ul>
                    </li>
                  ))}
                </ol>
              )}
            </Panel>
          </div>
        )}
      </div>
    </Page>
  );
}
