"""Extract identity attributes from a profile page or API response.

Generic and fast (selectolax): Open Graph / Twitter cards, JSON-LD, common JSON
API keys, outbound links to other platforms, e-mail addresses. These attributes
feed the identity-resolution engine and recursive pivoting.
"""

from __future__ import annotations

import json
import re
from urllib.parse import urljoin, urlsplit

from selectolax.lexbor import LexborHTMLParser as HTMLParser

from .net import domain_key

EMAIL_RX = re.compile(r"(?<![\w.+-])[a-zA-Z0-9._%+-]{1,64}@[a-zA-Z0-9.-]{1,190}\.[a-zA-Z]{2,24}(?![\w-])")
BAD_EMAIL = ("example.", "sentry", "wixpress", "@2x", ".png", ".jpg", ".gif", ".webp", ".svg", "noreply", "no-reply", "domain.com", "email.com")

SOCIAL = {
    "instagram.com", "twitter.com", "x.com", "facebook.com", "tiktok.com", "youtube.com", "github.com",
    "gitlab.com", "linkedin.com", "reddit.com", "t.me", "telegram.me", "twitch.tv", "kick.com",
    "pinterest.com", "tumblr.com", "medium.com", "soundcloud.com", "spotify.com", "steamcommunity.com",
    "discord.gg", "discord.com", "linktr.ee", "bio.link", "beacons.ai", "carrd.co", "about.me",
    "patreon.com", "ko-fi.com", "buymeacoffee.com", "behance.net", "dribbble.com", "deviantart.com",
    "vk.com", "ok.ru", "threads.net", "bsky.app", "mastodon.social", "keybase.io", "stackoverflow.com",
    "kaggle.com", "huggingface.co", "flickr.com", "vimeo.com", "snapchat.com", "eksisozluk.com",
    "letterboxd.com", "goodreads.com", "last.fm", "chess.com", "lichess.org", "codepen.io", "dev.to",
}

JSON_KEYS = {
    "name": ("full_name", "fullName", "display_name", "displayName", "name", "nickname", "real_name", "realname", "title"),
    "bio": ("biography", "bio", "description", "about", "about_me", "aboutMe", "signature", "summary", "tagline"),
    "avatar": ("profile_pic_url_hd", "profile_pic_url", "avatar_url", "avatarUrl", "avatar", "profile_image_url",
               "profile_image_url_https", "icon_img", "avatarLarger", "picture", "photo", "image", "thumbnail"),
    "location": ("location", "city", "country", "region", "hometown"),
    "created": ("created_at", "createdAt", "created", "createTime", "registration", "joined", "join_date",
                "registered", "member_since", "created_utc"),
    "followers": ("followers_count", "follower_count", "followers", "followerCount", "subscriber_count"),
    "website": ("external_url", "website", "blog", "homepage", "url", "site"),
    "username": ("username", "login", "screen_name", "uniqueId", "handle", "user_name"),
}


def _clean(v, limit=400):
    if v is None:
        return None
    if isinstance(v, (int, float)):
        return v
    if isinstance(v, dict):
        for k in ("url", "uri", "href", "value", "text"):
            if isinstance(v.get(k), str):
                return _clean(v[k], limit)
        return None
    if isinstance(v, list):
        return _clean(v[0], limit) if v else None
    s = re.sub(r"\s+", " ", str(v)).strip()
    return s[:limit] or None


def _walk_json(obj, out: dict, depth=0):
    if depth > 5:
        return
    if isinstance(obj, dict):
        for field, keys in JSON_KEYS.items():
            if field in out:
                continue
            for k in keys:
                if k in obj and obj[k] not in (None, "", [], {}):
                    v = obj[k]
                    if field == "followers" and isinstance(v, dict):
                        v = v.get("count")
                    c = _clean(v)
                    if c is not None:
                        out[field] = c
                        break
        for v in obj.values():
            if isinstance(v, (dict, list)):
                _walk_json(v, out, depth + 1)
    elif isinstance(obj, list):
        for v in obj[:20]:
            _walk_json(v, out, depth + 1)


def _links_from_text(text: str) -> list[str]:
    return re.findall(r"https?://[^\s\"'<>\\)]{4,300}", text)


def _social(links, own: str) -> list[str]:
    seen, out = set(), []
    for href in links:
        try:
            p = urlsplit(href)
        except ValueError:
            continue
        host = (p.hostname or "").lower().removeprefix("www.").removeprefix("m.")
        if not host or domain_key(href) == own:
            continue
        if host in SOCIAL or any(host.endswith("." + d) for d in SOCIAL):
            path = p.path.rstrip("/")
            if not path or path in ("/share", "/sharer", "/intent", "/login", "/signup", "/home"):
                continue
            norm = f"https://{host}{path}"
            if norm not in seen:
                seen.add(norm)
                out.append(norm)
    return out[:25]


def _emails(text: str) -> list[str]:
    found = []
    for m in EMAIL_RX.findall(text[:400_000]):
        low = m.lower()
        if any(b in low for b in BAD_EMAIL) or low in found:
            continue
        found.append(low)
    return found[:10]


def extract(text: str, page_url: str) -> dict:
    out: dict = {}
    own = domain_key(page_url)
    stripped = text.lstrip()[:1]
    if stripped in ("{", "["):
        try:
            _walk_json(json.loads(text), out)
        except ValueError:
            pass
        links = _links_from_text(text)
    else:
        try:
            tree = HTMLParser(text)
        except Exception:
            return out
        meta = {}
        for node in tree.css("meta"):
            k = node.attributes.get("property") or node.attributes.get("name") or ""
            v = node.attributes.get("content")
            if k and v and k.lower() not in meta:
                meta[k.lower()] = v
        title = tree.css_first("title")
        name = meta.get("og:title") or meta.get("twitter:title") or (title.text(strip=True) if title else None)
        if name:
            out["name"] = _clean(name, 200)
        bio = meta.get("og:description") or meta.get("description") or meta.get("twitter:description")
        if bio:
            out["bio"] = _clean(bio)
        img = meta.get("og:image") or meta.get("twitter:image") or meta.get("twitter:image:src")
        if img:
            out["avatar"] = urljoin(page_url, img)
        for node in tree.css('script[type="application/ld+json"]')[:6]:
            try:
                _walk_json(json.loads(node.text()), out)
            except ValueError:
                continue
        links = [urljoin(page_url, a.attributes.get("href") or "") for a in tree.css("a[href]")[:800]]
        links += _links_from_text(text[:300_000])
    soc = _social(links, own)
    if soc:
        out["links"] = soc
    em = _emails(text)
    if em:
        out["emails"] = em
    if isinstance(out.get("avatar"), str) and out["avatar"].startswith("//"):
        out["avatar"] = "https:" + out["avatar"]
    return out
