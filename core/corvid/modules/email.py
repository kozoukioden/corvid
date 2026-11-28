"""E-mail intelligence.

* syntax, MX / disposable / provider classification
* Gravatar profile (name, avatar, linked accounts)
* registration checks on services that answer "is this e-mail registered?"
  (public sign-up / login endpoints — the Holehe approach)
* PGP keyservers
* username pivots derived from the local part
"""

from __future__ import annotations

import asyncio
import re

import dns.asyncresolver

from ..tasks import Ctx, task
from ..util import get_json, md5, post_json, sha256

EMAIL_RX = re.compile(r"^[^\s@]{1,64}@([^\s@]+\.[a-z]{2,24})$", re.I)
FREE = {"gmail.com", "googlemail.com", "outlook.com", "hotmail.com", "live.com", "msn.com", "yahoo.com",
        "icloud.com", "me.com", "proton.me", "protonmail.com", "yandex.com", "yandex.ru", "mail.ru",
        "gmx.com", "gmx.de", "aol.com", "zoho.com", "hotmail.com.tr", "windowslive.com", "tutanota.com"}
DISPOSABLE = {"mailinator.com", "10minutemail.com", "guerrillamail.com", "tempmail.com", "temp-mail.org",
              "yopmail.com", "trashmail.com", "sharklasers.com", "getnada.com", "dispostable.com", "maildrop.cc"}


async def mx_records(domain: str) -> list[str]:
    res = dns.asyncresolver.Resolver(configure=False)
    res.nameservers = ["1.1.1.1", "8.8.8.8"]
    res.lifetime = 4
    try:
        ans = await res.resolve(domain, "MX")
        return sorted(str(r.exchange).rstrip(".") for r in ans)
    except Exception:
        return []


def provider_of(mx: list[str]) -> str | None:
    joined = " ".join(mx).lower()
    for key, name in (("google", "Google Workspace / Gmail"), ("outlook", "Microsoft 365"),
                      ("protection.outlook", "Microsoft 365"), ("yandex", "Yandex"), ("zoho", "Zoho"),
                      ("protonmail", "Proton"), ("icloud", "iCloud"), ("mail.ru", "Mail.ru"),
                      ("yahoodns", "Yahoo"), ("mimecast", "Mimecast"), ("pphosted", "Proofpoint")):
        if key in joined:
            return name
    return None


# ------------------------------------------------------------ registration checks
# Each returns True (registered), False (not registered) or None (unknown).

async def chk_microsoft(net, email):
    data, _ = await post_json(net, "https://login.microsoftonline.com/common/GetCredentialType",
                              {"Username": email, "isOtherIdpSupported": True})
    if not isinstance(data, dict) or "IfExistsResult" not in data:
        return None
    return data["IfExistsResult"] in (0, 5, 6)


async def chk_spotify(net, email):
    data, _ = await get_json(net, f"https://spclient.wg.spotify.com/signup/public/v1/account?validate=1&email={email}")
    if not isinstance(data, dict) or "status" not in data:
        return None
    return data["status"] == 20


async def chk_duolingo(net, email):
    data, _ = await get_json(net, f"https://www.duolingo.com/2017-06-30/users?email={email}&fields=users%7Busername,name,picture%7D")
    if not isinstance(data, dict) or "users" not in data:
        return None
    users = data["users"]
    return {"username": users[0].get("username"), "name": users[0].get("name")} if users else False


async def chk_firefox(net, email):
    data, _ = await post_json(net, "https://api.accounts.firefox.com/v1/account/status", {"email": email})
    if not isinstance(data, dict) or "exists" not in data:
        return None
    return bool(data["exists"])


async def chk_wordpress(net, email):
    data, r = await get_json(net, f"https://public-api.wordpress.com/rest/v1.1/users/{email}/auth-options")
    if isinstance(data, dict):
        if data.get("error") == "unknown_user":
            return False
        if "passwordless" in data or "email_verified" in data:
            return True
    return None


async def chk_chess(net, email):
    data, _ = await get_json(net, f"https://www.chess.com/callback/email/available?email={email}")
    if not isinstance(data, dict) or "isEmailAvailable" not in data:
        return None
    return not data["isEmailAvailable"]


async def chk_pinterest(net, email):
    import json as _j
    from urllib.parse import quote
    payload = quote(_j.dumps({"options": {"email": email}, "context": {}}))
    data, _ = await get_json(net, f"https://www.pinterest.com/_ngjs/resource/EmailExistsResource/get/?source_url=/&data={payload}")
    try:
        return bool(data["resource_response"]["data"])
    except (TypeError, KeyError):
        return None


async def chk_imgur(net, email):
    data, _ = await post_json(net, "https://imgur.com/signin/ajax_email_available", {"email": email}, form=True,
                              headers={"x-requested-with": "XMLHttpRequest", "referer": "https://imgur.com/register"})
    try:
        return not data["data"]["available"]
    except (TypeError, KeyError):
        return None


async def chk_adobe(net, email):
    data, _ = await post_json(net, "https://auth.services.adobe.com/signin/v2/users/accounts",
                              {"username": email, "usernameType": "EMAIL"},
                              headers={"x-ims-clientid": "adobedotcom2"})
    if isinstance(data, list):
        return len(data) > 0
    return None


CHECKS = {
    "Microsoft": ("microsoft.com", chk_microsoft),
    "Spotify": ("spotify.com", chk_spotify),
    "Duolingo": ("duolingo.com", chk_duolingo),
    "Firefox / Mozilla": ("mozilla.org", chk_firefox),
    "WordPress.com": ("wordpress.com", chk_wordpress),
    "Chess.com": ("chess.com", chk_chess),
    "Pinterest": ("pinterest.com", chk_pinterest),
    "Imgur": ("imgur.com", chk_imgur),
    "Adobe": ("adobe.com", chk_adobe),
}


async def gravatar(net, email):
    h = sha256(email.strip().lower())
    data, r = await get_json(net, f"https://en.gravatar.com/{h}.json")
    if not isinstance(data, dict) or "entry" not in data:
        h5 = md5(email.strip().lower())
        data, r = await get_json(net, f"https://en.gravatar.com/{h5}.json")
        if not isinstance(data, dict) or "entry" not in data:
            return False if r.status == 404 else None
    e = data["entry"][0]
    out = {
        "username": e.get("preferredUsername"),
        "name": (e.get("name") or {}).get("formatted") or e.get("displayName"),
        "avatar": e.get("thumbnailUrl", "").split("?")[0] + "?s=400" if e.get("thumbnailUrl") else None,
        "location": e.get("currentLocation"),
        "bio": e.get("aboutMe"),
        "profile": e.get("profileUrl"),
        "accounts": [{"name": a.get("shortname") or a.get("domain"), "url": a.get("url")} for a in e.get("accounts", [])],
        "links": [u.get("value") for u in e.get("urls", []) if u.get("value")],
    }
    return {k: v for k, v in out.items() if v}


async def pgp(net, email):
    r = await net.fetch("GET", f"https://keys.openpgp.org/vks/v1/by-email/{email}", retries=0)
    if r.status == 200 and "BEGIN PGP PUBLIC KEY" in r.text:
        return {"server": "keys.openpgp.org", "url": f"https://keys.openpgp.org/search?q={email}"}
    return None


@task("email.lookup")
async def email_lookup(params: dict, ctx: Ctx):
    email = params["email"].strip().lower()
    m = EMAIL_RX.match(email)
    if not m:
        yield {"type": "error", "message": "invalid e-mail address"}
        return
    domain = m.group(1)
    local = email.split("@")[0]
    mx = await mx_records(domain)
    yield {"type": "email.meta", "email": email, "domain": domain, "mx": mx, "provider": provider_of(mx),
           "free": domain in FREE, "disposable": domain in DISPOSABLE, "deliverable": bool(mx),
           "pivots": {"usernames": sorted({local, re.sub(r"[._-]", "", local)}),
                      "domain": None if domain in FREE else domain}}

    async def run_check(name, site, fn):
        try:
            res = await asyncio.wait_for(fn(ctx.net, email), 20)
        except Exception:
            res = None
        return name, site, res

    jobs = [run_check(n, s, f) for n, (s, f) in CHECKS.items()]
    jobs.append(run_check("Gravatar", "gravatar.com", gravatar))
    jobs.append(run_check("PGP keyserver", "keys.openpgp.org", pgp))
    for fut in asyncio.as_completed(jobs):
        name, site, res = await fut
        if ctx.cancelled:
            return
        status = "unknown" if res is None else ("registered" if res else "not_registered")
        ev = {"type": "email.account", "service": name, "site": site, "status": status}
        if isinstance(res, dict):
            ev["details"] = res
        yield ev
    yield {"type": "done"}
