import { useState } from "react";
import { motion } from "motion/react";
import { ArrowUpRight } from "lucide-react";
import type { EngineEvent } from "../../lib/backend";
import { useL } from "../../lib/l";
import { useTask } from "../../lib/task";
import { openExternal } from "../../lib/open";
import { Chip, Empty, Meter, Page, PageHead, Panel, Spinner, levelTone } from "../../components/ui";

const split = (s: string) => s.split(/[\s,;]+/).map((x) => x.trim()).filter(Boolean);

export function Footprint({ onActivity }: { onActivity: (b: boolean) => void }) {
  const L = useL();
  const { run, busy, cancel, error } = useTask();
  const [users, setUsers] = useState("");
  const [emails, setEmails] = useState("");
  const [phones, setPhones] = useState("");
  const [events, setEvents] = useState<EngineEvent[]>([]);

  const go = async () => {
    setEvents([]);
    onActivity(true);
    await run("footprint.scan", { usernames: split(users), emails: split(emails), phones: split(phones) }, (e) => setEvents((x) => (e.type === "footprint.progress" ? [...x.filter((y) => y.type !== "footprint.progress"), e] : [...x, e])));
    onActivity(false);
  };

  const step = [...events].reverse().find((e) => e.type === "footprint.step");
  const prog = events.find((e) => e.type === "footprint.progress");
  const accounts = events.filter((e) => e.type === "footprint.account");
  const res = events.find((e) => e.type === "footprint.result");
  const ready = split(users).length + split(emails).length + split(phones).length > 0;

  return (
    <Page>
      <PageHead
        label={L("My Footprint", "Dijital Ayak İzim")}
        title={L("See yourself the way an investigator would.", "Kendini bir araştırmacının gözünden gör.")}
        sub={L(
          "Your handles, e-mails and phone numbers go through the same engines — then you get an exposure score, the accounts you forgot, what leaked, and a step-by-step clean-up plan with deletion links.",
          "Kullanıcı adların, e-postaların ve telefonların aynı motorlardan geçer; ardından maruziyet skorunu, unuttuğun hesapları, nelerin sızdığını ve silme bağlantılarıyla adım adım temizlik planını görürsün.",
        )}
      />
      <div className="fp">
        <section className="fp__form">
          <label className="fp__f">
            <span className="label">{L("Usernames", "Kullanıcı adları")}</span>
            <input className="input mono" value={users} onChange={(e) => setUsers(e.target.value)} placeholder="myhandle, old_nick" />
          </label>
          <label className="fp__f">
            <span className="label">{L("E-mails", "E-postalar")}</span>
            <input className="input mono" value={emails} onChange={(e) => setEmails(e.target.value)} placeholder="me@mail.com" />
          </label>
          <label className="fp__f">
            <span className="label">{L("Phones", "Telefonlar")}</span>
            <input className="input mono" value={phones} onChange={(e) => setPhones(e.target.value)} placeholder="+90 5xx xxx xx xx" />
          </label>
          {busy ? (
            <button className="btn btn--ghost" onClick={cancel}>
              {L("Stop", "Durdur")}
            </button>
          ) : (
            <button className="btn btn--accent" disabled={!ready} onClick={go}>
              {L("Audit me", "Beni denetle")}
            </button>
          )}
          <p className="muted small">{L("Everything runs locally; results are not stored unless you save them.", "Her şey yerelde çalışır; kaydetmezsen sonuçlar saklanmaz.")}</p>
        </section>
        {error && <div className="alert mono">{error}</div>}
        {!events.length && !busy ? (
          <Empty title={L("Privacy starts with an inventory.", "Gizlilik bir envanterle başlar.")} />
        ) : (
          <div className="fp__res">
            {busy && (
              <Panel title={L("Working", "Çalışıyor")}>
                <Spinner label={step?.label} />
                {prog && (
                  <p className="mono small muted">
                    {prog.done}/{prog.total}
                  </p>
                )}
              </Panel>
            )}
            {res && (
              <motion.section className="fp__score" initial={{ opacity: 0, scale: 0.98 }} animate={{ opacity: 1, scale: 1 }}>
                <span className="label">{L("Exposure", "Maruziyet")}</span>
                <span className={`display fp__n tone-${levelTone(res.level)}`}>{res.score}</span>
                <Meter value={res.score} tone={levelTone(res.level)} />
                <div className="kpis">
                  <div className="kpi">
                    <span className="display kpi__n">{res.accounts}</span>
                    <span className="label">{L("accounts", "hesap")}</span>
                  </div>
                  <div className="kpi">
                    <span className="display kpi__n">{res.breaches.length}</span>
                    <span className="label">{L("breaches", "sızıntı")}</span>
                  </div>
                  <div className="kpi">
                    <span className="display kpi__n">{res.stealers.length}</span>
                    <span className="label">{L("infections", "enfeksiyon")}</span>
                  </div>
                  <div className="kpi">
                    <span className="display kpi__n">{res.registered.length}</span>
                    <span className="label">{L("sign-ups found", "kayıt bulundu")}</span>
                  </div>
                </div>
              </motion.section>
            )}
            {res && (
              <Panel title={L("Clean-up plan", "Temizlik planı")}>
                <ol className="plan">
                  {res.actions.map((a: any, i: number) => (
                    <li key={i}>
                      <Chip tone={levelTone(a.priority)}>{a.priority}</Chip> {a.text}
                    </li>
                  ))}
                </ol>
                {res.exposed_data.length > 0 && (
                  <div className="chips">
                    {res.exposed_data.map((d: string) => (
                      <Chip key={d}>{d}</Chip>
                    ))}
                  </div>
                )}
              </Panel>
            )}
            {accounts.length > 0 && (
              <Panel title={L("Accounts in your name", "Adına açık hesaplar")} meta={accounts.length}>
                <ul className="fp__acc">
                  {accounts.map((a) => (
                    <li key={a.url}>
                      <button className="linklike" onClick={() => openExternal(a.url)}>
                        {a.name}
                      </button>
                      {a.delete ? (
                        <button className="chip chip--btn chip--danger" onClick={() => openExternal(a.delete)}>
                          {L("delete", "sil")} <ArrowUpRight size={11} />
                        </button>
                      ) : (
                        <span className="muted small">{L("delete from account settings", "hesap ayarlarından sil")}</span>
                      )}
                    </li>
                  ))}
                </ul>
              </Panel>
            )}
            {res && res.registered.length > 0 && (
              <Panel title={L("Services your e-mail is registered on", "E-postanın kayıtlı olduğu servisler")}>
                <ul className="fp__acc">
                  {res.registered.map((r: any) => (
                    <li key={r.service + r.email}>
                      <span>{r.service}</span>
                      <span className="mono small muted">{r.email}</span>
                      {r.delete && (
                        <button className="chip chip--btn chip--danger" onClick={() => openExternal(r.delete)}>
                          {L("delete", "sil")}
                        </button>
                      )}
                    </li>
                  ))}
                </ul>
              </Panel>
            )}
            {res && res.public_data.length > 0 && (
              <Panel title={L("Public personal data", "Herkese açık kişisel veriler")}>
                <ul className="fp__acc">
                  {res.public_data.map((p: any, i: number) => (
                    <li key={i}>
                      <span>{p.site}</span>
                      <span className="mono small">{p.field}</span>
                      <span className="muted small">{p.value}</span>
                    </li>
                  ))}
                </ul>
              </Panel>
            )}
            {res && (
              <Panel title={L("Opt-out & removal", "Kaldırma talepleri")}>
                <div className="chips">
                  {res.brokers.map((b: any) => (
                    <button key={b.url} className="chip chip--btn" onClick={() => openExternal(b.url)}>
                      {b.name} <ArrowUpRight size={11} />
                    </button>
                  ))}
                </div>
              </Panel>
            )}
          </div>
        )}
      </div>
    </Page>
  );
}
