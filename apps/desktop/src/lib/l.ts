// Inline bilingual strings for screens: L("Search", "Ara"). Keeps copy next to the UI it belongs to.
import { useApp } from "./store";

export function useL() {
  const lang = useApp((s) => s.lang);
  return (en: string, tr: string) => (lang === "tr" ? tr : en);
}

export function fmtDate(v?: string | number | null, lang: "en" | "tr" = "en") {
  if (v === undefined || v === null || v === "") return "—";
  const d = typeof v === "number" ? new Date(v * 1000) : new Date(v);
  if (isNaN(d.getTime())) return String(v);
  return d.toLocaleString(lang === "tr" ? "tr-TR" : "en-GB", { day: "2-digit", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit" });
}

export function fmtNum(n?: number | null, lang: "en" | "tr" = "en") {
  if (n === undefined || n === null) return "—";
  return n.toLocaleString(lang === "tr" ? "tr-TR" : "en-US");
}

export function host(u: string) {
  try {
    const x = new URL(u);
    return x.hostname.replace(/^www\./, "") + (x.pathname.length > 1 ? x.pathname : "");
  } catch {
    return u;
  }
}
