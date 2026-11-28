import { useEffect, useRef, useState, type ReactNode } from "react";
import { ArrowUpRight, Copy, ImagePlus, Loader2 } from "lucide-react";
import { openExternal } from "../lib/open";
import { useL } from "../lib/l";

export function Page({ children, className = "" }: { children: ReactNode; className?: string }) {
  return <div className={`page ${className}`}>{children}</div>;
}

export function PageHead({ label, title, sub, children }: { label: string; title: ReactNode; sub?: ReactNode; children?: ReactNode }) {
  return (
    <header className="phead">
      <div className="phead__title">
        <span className="label">{label}</span>
        <h1 className="display phead__h1">{title}</h1>
        {sub && <p className="phead__sub">{sub}</p>}
      </div>
      {children && <div className="phead__tools">{children}</div>}
    </header>
  );
}

export function Panel({
  title,
  meta,
  children,
  className = "",
  actions,
}: {
  title?: ReactNode;
  meta?: ReactNode;
  children: ReactNode;
  className?: string;
  actions?: ReactNode;
}) {
  return (
    <section className={`panel ${className}`}>
      {(title || meta || actions) && (
        <div className="panel__head">
          {title && <span className="label panel__title">{title}</span>}
          {meta && <span className="panel__meta mono">{meta}</span>}
          {actions && <span className="panel__actions">{actions}</span>}
        </div>
      )}
      {children}
    </section>
  );
}

export function Facts({ rows }: { rows: [string, ReactNode][] }) {
  const shown = rows.filter(([, v]) => v !== undefined && v !== null && v !== "" && !(Array.isArray(v) && !v.length));
  if (!shown.length) return null;
  return (
    <dl className="facts">
      {shown.map(([k, v]) => (
        <FactRow key={k} k={k} v={v} />
      ))}
    </dl>
  );
}

function FactRow({ k, v }: { k: string; v: ReactNode }) {
  return (
    <>
      <dt>{k}</dt>
      <dd>{Array.isArray(v) ? v.join(", ") : v}</dd>
    </>
  );
}

export function Chip({ children, tone = "", title }: { children: ReactNode; tone?: string; title?: string }) {
  return (
    <span className={`chip ${tone ? `chip--${tone}` : ""}`} title={title}>
      {children}
    </span>
  );
}

export function Ext({ href, children, className = "" }: { href: string; children?: ReactNode; className?: string }) {
  return (
    <button type="button" className={`linklike ext ${className}`} onClick={() => openExternal(href)} title={href}>
      {children ?? href.replace(/^https?:\/\//, "")}
      <ArrowUpRight size={12} aria-hidden="true" />
    </button>
  );
}

export function CopyBtn({ text }: { text: string }) {
  const [ok, setOk] = useState(false);
  return (
    <button
      type="button"
      className="iconbtn"
      aria-label="copy"
      onClick={() => {
        navigator.clipboard?.writeText(text).then(() => {
          setOk(true);
          setTimeout(() => setOk(false), 1200);
        });
      }}
    >
      {ok ? <span className="mono" style={{ fontSize: 10 }}>✓</span> : <Copy size={13} />}
    </button>
  );
}

export function Spinner({ label }: { label?: string }) {
  return (
    <span className="spin mono">
      <Loader2 size={14} className="spin__icon" aria-hidden="true" /> {label}
    </span>
  );
}

export function Empty({ title, body, children }: { title: string; body?: ReactNode; children?: ReactNode }) {
  return (
    <section className="empty">
      <h2 className="display empty__title">{title}</h2>
      {body && <p className="empty__body">{body}</p>}
      {children}
    </section>
  );
}

export function Meter({ value, max = 100, tone, label }: { value: number; max?: number; tone?: string; label?: string }) {
  const pct = Math.max(0, Math.min(100, (value / max) * 100));
  return (
    <div className={`meter ${tone ? `meter--${tone}` : ""}`} role="meter" aria-valuenow={value} aria-valuemax={max} aria-label={label}>
      <div className="meter__fill" style={{ transform: `scaleX(${pct / 100})` }} />
      {[25, 50, 75].map((t) => (
        <span key={t} className="meter__tick" style={{ left: `${t}%` }} />
      ))}
    </div>
  );
}

export function Seg<T extends string>({
  value,
  options,
  onChange,
  size = "",
}: {
  value: T;
  options: { id: T; label: ReactNode }[];
  onChange: (v: T) => void;
  size?: string;
}) {
  return (
    <div className={`seg ${size}`} role="group">
      {options.map((o) => (
        <button type="button" key={o.id} className={`seg__btn ${value === o.id ? "is-on" : ""}`} onClick={() => onChange(o.id)}>
          {o.label}
        </button>
      ))}
    </div>
  );
}

/** Drop an image, paste one (Ctrl+V), pick a file or give a URL. */
export function Dropzone({
  onFile,
  onUrl,
  preview,
  compact,
  accept = "image/*",
}: {
  onFile: (f: File) => void;
  onUrl?: (u: string) => void;
  preview?: string | null;
  compact?: boolean;
  accept?: string;
}) {
  const L = useL();
  const [over, setOver] = useState(false);
  const [url, setUrl] = useState("");
  const input = useRef<HTMLInputElement>(null);
  useEffect(() => {
    const onPaste = (e: ClipboardEvent) => {
      const f = Array.from(e.clipboardData?.files ?? [])[0];
      if (f && f.type.startsWith("image/")) {
        onFile(f);
        return;
      }
      const t = e.clipboardData?.getData("text") ?? "";
      if (onUrl && /^https?:\/\/\S+$/i.test(t.trim()) && !(e.target as HTMLElement)?.closest("input,textarea")) onUrl(t.trim());
    };
    window.addEventListener("paste", onPaste);
    return () => window.removeEventListener("paste", onPaste);
  }, [onFile, onUrl]);
  return (
    <div className={`drop ${over ? "is-over" : ""} ${compact ? "drop--compact" : ""}`}>
      <div
        className="drop__area"
        role="button"
        tabIndex={0}
        onClick={() => input.current?.click()}
        onKeyDown={(e) => (e.key === "Enter" || e.key === " ") && input.current?.click()}
        onDragOver={(e) => {
          e.preventDefault();
          setOver(true);
        }}
        onDragLeave={() => setOver(false)}
        onDrop={(e) => {
          e.preventDefault();
          setOver(false);
          const f = e.dataTransfer.files?.[0];
          if (f) onFile(f);
          else {
            const u = e.dataTransfer.getData("text/uri-list") || e.dataTransfer.getData("text");
            if (u && onUrl) onUrl(u.trim());
          }
        }}
      >
        {preview ? (
          <img src={preview} alt="" className="drop__preview" />
        ) : (
          <>
            <ImagePlus size={compact ? 20 : 28} strokeWidth={1.3} aria-hidden="true" />
            <span className="drop__t">{L("Drop an image, paste it, or click to choose", "Görseli bırak, yapıştır ya da seçmek için tıkla")}</span>
            <span className="label">JPG · PNG · WEBP · HEIC → {L("max 60 MB", "en fazla 60 MB")}</span>
          </>
        )}
        <input ref={input} type="file" accept={accept} hidden onChange={(e) => e.target.files?.[0] && onFile(e.target.files[0])} />
      </div>
      {onUrl && (
        <form
          className="drop__url"
          onSubmit={(e) => {
            e.preventDefault();
            if (/^https?:\/\//i.test(url.trim())) onUrl(url.trim());
          }}
        >
          <input className="input mono" placeholder={L("…or an image URL", "…ya da görsel bağlantısı")} value={url} onChange={(e) => setUrl(e.target.value)} />
          <button className="btn btn--ghost btn--sm" disabled={!/^https?:\/\//i.test(url.trim())}>
            {L("Use", "Kullan")}
          </button>
        </form>
      )}
    </div>
  );
}

export function Field({
  value,
  onChange,
  onSubmit,
  placeholder,
  busy,
  onStop,
  cta,
  children,
  autoFocus,
}: {
  value: string;
  onChange: (v: string) => void;
  onSubmit: () => void;
  placeholder: string;
  busy?: boolean;
  onStop?: () => void;
  cta: string;
  children?: ReactNode;
  autoFocus?: boolean;
}) {
  const L = useL();
  return (
    <form
      className="field"
      onSubmit={(e) => {
        e.preventDefault();
        if (!busy) onSubmit();
      }}
    >
      <input className="input input--lg mono" value={value} onChange={(e) => onChange(e.target.value)} placeholder={placeholder} spellCheck={false} autoComplete="off" autoFocus={autoFocus} />
      {children}
      {busy && onStop ? (
        <button type="button" className="btn btn--ghost" onClick={onStop}>
          {L("Stop", "Durdur")}
        </button>
      ) : (
        <button className="btn btn--accent" disabled={!value.trim() || busy}>
          {cta}
        </button>
      )}
    </form>
  );
}

export function Toggle({ on, onChange, label, hint }: { on: boolean; onChange: (v: boolean) => void; label: ReactNode; hint?: ReactNode }) {
  return (
    <label className="toggle">
      <input type="checkbox" checked={on} onChange={(e) => onChange(e.target.checked)} />
      <span className="toggle__track" aria-hidden="true" />
      <span className="toggle__text">
        {label}
        {hint && <span className="toggle__hint">{hint}</span>}
      </span>
    </label>
  );
}

export function Thumb({ src, alt = "", className = "" }: { src?: string | null; alt?: string; className?: string }) {
  const [bad, setBad] = useState(false);
  if (!src || bad) return <span className={`thumb thumb--empty ${className}`} aria-hidden="true" />;
  return <img className={`thumb ${className}`} src={src} alt={alt} loading="lazy" referrerPolicy="no-referrer" onError={() => setBad(true)} />;
}

export const levelTone = (l?: string) =>
  l === "critical" || l === "high" || l === "danger" ? "danger" : l === "medium" || l === "warn" ? "warn" : l === "ok" || l === "low" ? "ok" : "";
