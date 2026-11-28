// Minimal i18n: English (default for GitHub audience) + Turkish.
import { useApp } from "./store";

const en = {
  "mod.person": "Person Intel",
  "mod.leaks": "Leak Center",
  "mod.image": "Reverse Image",
  "mod.geo": "Geolocate",
  "mod.board": "Case Board",
  "mod.autopilot": "Autopilot",
  "mod.infra": "Infrastructure",
  "mod.footprint": "My Footprint",
  "mod.monitor": "Monitoring",
  "mod.forensics": "Media Forensics",
  "mod.archive": "Archive",
  "mod.settings": "Settings",
  "mod.opsec": "OPSEC",
  "search.placeholder": "Username, email, phone, full name, domain or IP…",
  "search.run": "Investigate",
  "search.stop": "Stop",
  "search.detected": "Detected",
  "profile.quick": "Quick",
  "profile.standard": "Standard",
  "profile.deep": "Deep",
  "sites": "sites",
  "checked": "checked",
  "hits": "hits",
  "retry": "retry queue",
  "unresolved": "unresolved",
  "engine.starting": "Starting engine…",
  "engine.ready": "Engine ready",
  "engine.down": "Engine offline",
  "empty.title": "Every account leaves a trace.",
  "empty.body":
    "Start with anything you know — a handle, an e-mail, a phone number or a full name. CORVID checks 11,000+ sites, verifies every hit against a decoy name and follows the links it finds.",
  "found.strong": "Strong",
  "found.likely": "Likely",
  "found.weak": "Weak",
  "verified": "verified",
  "case": "Case file",
};

type Key = keyof typeof en;

const tr: Partial<Record<Key, string>> = {
  "mod.person": "Kişi İstihbaratı",
  "mod.leaks": "Sızıntı Merkezi",
  "mod.image": "Tersine Görsel",
  "mod.geo": "Konum Bul",
  "mod.board": "Soruşturma Panosu",
  "mod.autopilot": "Otopilot",
  "mod.infra": "Altyapı",
  "mod.footprint": "Dijital Ayak İzim",
  "mod.monitor": "Takip",
  "mod.forensics": "Medya Adli Analiz",
  "mod.archive": "Arşiv",
  "mod.settings": "Ayarlar",
  "mod.opsec": "OPSEC",
  "search.placeholder": "Kullanıcı adı, e-posta, telefon, ad soyad, alan adı veya IP…",
  "search.run": "Araştır",
  "search.stop": "Durdur",
  "search.detected": "Algılanan",
  "profile.quick": "Hızlı",
  "profile.standard": "Standart",
  "profile.deep": "Derin",
  sites: "site",
  checked: "tarandı",
  hits: "isabet",
  retry: "tekrar kuyruğu",
  unresolved: "belirsiz",
  "engine.starting": "Motor başlatılıyor…",
  "engine.ready": "Motor hazır",
  "engine.down": "Motor çevrimdışı",
  "empty.title": "Her hesap bir iz bırakır.",
  "empty.body":
    "Bildiğin herhangi bir şeyle başla: kullanıcı adı, e-posta, telefon ya da ad soyad. CORVID 11.000+ sitede arar, her isabeti sahte bir isimle doğrular ve bulduğu bağlantıları takip eder.",
  "found.strong": "Güçlü",
  "found.likely": "Muhtemel",
  "found.weak": "Zayıf",
  verified: "doğrulandı",
  case: "Dava dosyası",
};

export function useT() {
  const lang = useApp((s) => s.lang);
  return (k: Key) => (lang === "tr" ? tr[k] ?? en[k] : en[k]);
}
