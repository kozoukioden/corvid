"""My Footprint: audit *your own* exposure and get a clean-up plan.

Runs the same engines an investigator would point at you (accounts, breaches,
infostealers, e-mail registrations, public profile data) and turns the result
into an exposure score with concrete actions and deletion links.
"""

from __future__ import annotations

from ..tasks import Ctx, collect, task
from ..util import mask_email

DELETE = {
    "github": "https://github.com/settings/admin", "twitter": "https://x.com/settings/deactivate",
    "x": "https://x.com/settings/deactivate", "instagram": "https://www.instagram.com/accounts/remove/request/permanent/",
    "facebook": "https://www.facebook.com/help/delete_account", "reddit": "https://www.reddit.com/settings/account",
    "tiktok": "https://www.tiktok.com/setting/account", "pinterest": "https://www.pinterest.com/settings/account-settings",
    "spotify": "https://support.spotify.com/article/close-account/", "linkedin": "https://www.linkedin.com/psettings/close-account",
    "tumblr": "https://www.tumblr.com/settings/account", "medium": "https://medium.com/me/settings/security",
    "twitch": "https://www.twitch.tv/user/delete-account", "steam": "https://help.steampowered.com/en/wizard/HelpDeleteAccount",
    "soundcloud": "https://soundcloud.com/settings/account", "vk": "https://vk.com/settings?act=deactivate",
    "quora": "https://www.quora.com/settings/privacy", "flickr": "https://www.flickr.com/account/delete",
    "duolingo": "https://drs.duolingo.com/", "wattpad": "https://www.wattpad.com/user_close",
    "imgur": "https://imgur.com/account/settings", "gravatar": "https://wordpress.com/me/account/close",
    "wordpress": "https://wordpress.com/me/account/close", "chess.com": "https://www.chess.com/settings/close",
    "patreon": "https://www.patreon.com/settings/account", "telegram": "https://my.telegram.org/delete",
    "snapchat": "https://accounts.snapchat.com/accounts/delete_account", "eksisozluk": "https://eksisozluk.com/ayarlar/hesap",
    "dribbble": "https://dribbble.com/account/delete", "behance": "https://www.behance.net/account/settings",
    "gitlab": "https://gitlab.com/-/profile/account", "trello": "https://trello.com/my/account",
    "kaggle": "https://www.kaggle.com/settings", "letterboxd": "https://letterboxd.com/settings/",
    "myspace": "https://myspace.com/settings/profile", "badoo": "https://badoo.com/settings/",
}
BROKERS = [
    {"name": "Google — Results about you", "url": "https://myactivity.google.com/results-about-you"},
    {"name": "Bing — content removal", "url": "https://www.bing.com/webmaster/tools/contentremoval"},
    {"name": "Have I Been Pwned — opt out", "url": "https://haveibeenpwned.com/OptOut"},
    {"name": "Gravatar — delete profile", "url": "https://gravatar.com/profile"},
    {"name": "PimEyes — opt out", "url": "https://pimeyes.com/en/opt-out-request-form"},
    {"name": "FaceCheck.ID — removal", "url": "https://facecheck.id/Face-Search/RemoveMyPhotos"},
    {"name": "Spokeo — opt out", "url": "https://www.spokeo.com/optout"},
    {"name": "Whitepages — suppression", "url": "https://www.whitepages.com/suppression-requests"},
    {"name": "KVKK başvurusu (TR)", "url": "https://www.kvkk.gov.tr/Icerik/2037/Basvuru-Formu"},
]


def delete_link(site_id: str, name: str) -> str | None:
    for key in (site_id.lower(), name.lower(), name.lower().replace(" ", "")):
        if key in DELETE:
            return DELETE[key]
    return None


@task("footprint.scan")
async def footprint_scan(params: dict, ctx: Ctx):
    usernames = [u.strip().lstrip("@") for u in params.get("usernames") or [] if u.strip()][:5]
    emails = [e.strip().lower() for e in params.get("emails") or [] if "@" in e][:5]
    phones = [p.strip() for p in params.get("phones") or [] if p.strip()][:3]
    accounts, breaches, stealers, registered, public_data = [], {}, [], [], []
    total = len(usernames) + 2 * len(emails) + len(phones)
    step = 0


    for u in usernames:
        step += 1
        yield {"type": "footprint.step", "label": f"accounts for @{u}", "step": step, "total": total}
        async for ev in _stream("username.scan", {"username": u, "profile": params.get("profile", "quick")}, ctx):
            if ev.get("type") == "progress":
                yield {"type": "footprint.progress", "done": ev.get("done"), "total": ev.get("total")}
            elif ev.get("type") == "result":
                accounts.append(ev)
                yield {"type": "footprint.account", "site": ev["site"], "name": ev["name"], "url": ev["url"],
                       "delete": delete_link(ev["site"], ev["name"]), "confidence": ev["confidence"]}
                p = ev.get("profile") or {}
                for k in ("emails", "location"):
                    if p.get(k):
                        public_data.append({"site": ev["name"], "field": k, "value": p[k] if isinstance(p[k], str) else ", ".join(p[k])})
    for e in emails:
        step += 1
        yield {"type": "footprint.step", "label": f"breaches for {mask_email(e)}", "step": step, "total": total}
        for ev in await collect("leaks.check", {"query": e, "kind": "email"}, ctx):
            if ev.get("type") == "leaks.breach":
                breaches[ev["name"]] = ev
            elif ev.get("type") == "leaks.stealer":
                stealers.append(ev)
        step += 1
        yield {"type": "footprint.step", "label": f"registrations for {mask_email(e)}", "step": step, "total": total}
        for ev in await collect("email.lookup", {"email": e}, ctx):
            if ev.get("type") == "email.account" and ev.get("status") == "registered":
                registered.append({"service": ev["service"], "site": ev["site"], "email": mask_email(e),
                                   "delete": delete_link(ev["service"], ev["service"])})
    for p in phones:
        step += 1
        for ev in await collect("phone.lookup", {"phone": p, "web": True}, ctx):
            if ev.get("type") == "search.results":
                for r in ev.get("results", [])[:10]:
                    public_data.append({"site": r.get("url"), "field": "phone", "value": r.get("title")})

    sensitive = {"passwords", "phone numbers", "physical addresses", "dates of birth", "government issued ids",
                 "credit cards", "security questions and answers", "bank account numbers"}
    exposed = sorted({d for b in breaches.values() for d in b.get("data", [])})
    score = min(100, len(accounts) * 1.5 + len(registered) * 2 + len(breaches) * 6 +
                sum(4 for d in exposed if d in sensitive) + len(stealers) * 30 + len(public_data) * 3)
    actions = []
    if stealers:
        actions.append({"priority": "critical", "text": "A device of yours was infected by an infostealer: scan/reinstall it, then change every saved password and revoke active sessions."})
    pw_breaches = [b["name"] for b in breaches.values() if "passwords" in b.get("data", [])]
    if pw_breaches:
        actions.append({"priority": "high", "text": "Change passwords reused on: " + ", ".join(pw_breaches[:10]) + ". Use a password manager and unique passwords."})
    if breaches:
        actions.append({"priority": "high", "text": "Enable two-factor authentication (app-based, not SMS) on e-mail, banking and social accounts."})
    if any(d in exposed for d in ("phone numbers", "physical addresses")):
        actions.append({"priority": "medium", "text": "Your phone/address leaked: expect smishing; hide your number in WhatsApp/Telegram privacy settings."})
    if public_data:
        actions.append({"priority": "medium", "text": f"{len(public_data)} public profile field(s) expose e-mail/location/phone — remove them."})
    stale = [a for a in accounts if delete_link(a["site"], a["name"])]
    if stale:
        actions.append({"priority": "low", "text": f"Close accounts you no longer use ({len(stale)} have direct deletion links below)."})
    actions.append({"priority": "low", "text": "Request removal from search engines and people-search/face-search sites (links below)."})
    yield {"type": "footprint.result", "score": round(score), "level": "low" if score < 25 else "medium" if score < 50 else "high" if score < 75 else "critical",
           "accounts": len(accounts), "breaches": list(breaches.values()), "stealers": stealers, "registered": registered,
           "exposed_data": exposed, "public_data": public_data[:50], "actions": actions, "brokers": BROKERS}
    yield {"type": "done"}


async def _stream(name, params, ctx):
    from ..tasks import TASKS, load_modules
    load_modules()
    async for ev in TASKS[name](params, ctx):
        yield ev
