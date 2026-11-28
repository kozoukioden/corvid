"""Username variant generation (handles Turkish characters)."""

from __future__ import annotations

import re
import unicodedata

TR = str.maketrans({"ı": "i", "İ": "i", "ş": "s", "Ş": "s", "ğ": "g", "Ğ": "g", "ü": "u", "Ü": "u",
                    "ö": "o", "Ö": "o", "ç": "c", "Ç": "c", "â": "a", "î": "i", "û": "u"})


def ascii_fold(s: str) -> str:
    s = s.translate(TR)
    s = unicodedata.normalize("NFKD", s)
    return "".join(c for c in s if not unicodedata.combining(c)).lower()


def from_name(full_name: str, extras: list[str] | None = None, limit: int = 40) -> list[str]:
    parts = [p for p in re.split(r"[\s\-_.]+", ascii_fold(full_name)) if p.isalnum()]
    if not parts:
        return []
    first, last = parts[0], parts[-1]
    mids = parts[1:-1]
    f = first[0]
    base = [
        first + last, f"{first}.{last}", f"{first}_{last}", f"{first}-{last}", last + first,
        f"{last}.{first}", f"{last}_{first}", f + last, f"{f}.{last}", f"{f}_{last}", first + last[0],
        f"{first}.{last[0]}", first, last if len(last) > 3 else first + last, f"the{first}{last}",
        f"{first}{last}official", f"real{first}{last}",
    ]
    if mids:
        m = "".join(mids)
        base += [first + m + last, f"{first}.{m}.{last}", first + m[0] + last]
    for x in extras or []:
        x = ascii_fold(str(x)).strip()
        if x:
            base += [first + last + x, f"{first}.{last}{x}", f"{first}_{last}{x}", f + last + x]
    return _dedupe(base, limit)


def from_username(u: str, limit: int = 20) -> list[str]:
    u = u.strip().lstrip("@")
    core = re.sub(r"\d+$", "", u)
    out = [u, ascii_fold(u)]
    for sep in (".", "_", "-", ""):
        out.append(re.sub(r"[._\-]", sep, u))
    if core != u:
        out.append(core)
    else:
        out += [u + "1", u + "_", "_" + u, u + "official", "real" + u, "the" + u]
    return _dedupe(out, limit)


def _dedupe(items, limit):
    seen, out = set(), []
    for i in items:
        i = i.strip("._-")
        if len(i) >= 3 and i not in seen:
            seen.add(i)
            out.append(i)
    return out[:limit]
