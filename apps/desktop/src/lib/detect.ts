// Classify a free-text query so one search box serves every lookup type.
export type QueryKind = "email" | "phone" | "ip" | "domain" | "url" | "name" | "username";

const EMAIL = /^[^\s@]{1,64}@[^\s@]+\.[a-z]{2,24}$/i;
const IPV4 = /^(25[0-5]|2[0-4]\d|1?\d?\d)(\.(25[0-5]|2[0-4]\d|1?\d?\d)){3}$/;
const IPV6 = /^[0-9a-f:]{3,39}$/i;
const DOMAIN = /^(?!-)([a-z0-9-]{1,63}\.)+[a-z]{2,24}$/i;
const PHONE = /^\+?[\d\s().-]{7,20}$/;
const NAME = /^[\p{L}][\p{L}'’.-]+(\s+[\p{L}][\p{L}'’.-]+){1,3}$/u;

export function detect(q: string): QueryKind {
  const s = q.trim();
  if (!s) return "username";
  if (/^https?:\/\//i.test(s)) return "url";
  if (EMAIL.test(s)) return "email";
  if (IPV4.test(s) || (s.includes(":") && IPV6.test(s) && s.split(":").length > 2)) return "ip";
  if (PHONE.test(s) && s.replace(/\D/g, "").length >= 7) return "phone";
  if (NAME.test(s)) return "name";
  if (DOMAIN.test(s) && !s.startsWith("@")) return "domain";
  return "username";
}

export const KIND_LABEL: Record<QueryKind, { en: string; tr: string }> = {
  email: { en: "Email", tr: "E-posta" },
  phone: { en: "Phone", tr: "Telefon" },
  ip: { en: "IP address", tr: "IP adresi" },
  domain: { en: "Domain", tr: "Alan adı" },
  url: { en: "URL", tr: "URL" },
  name: { en: "Full name", tr: "Ad soyad" },
  username: { en: "Username", tr: "Kullanıcı adı" },
};
