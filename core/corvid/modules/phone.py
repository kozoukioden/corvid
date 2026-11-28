"""Phone number intelligence (offline parsing + web footprint dorks)."""

from __future__ import annotations

import phonenumbers
from phonenumbers import carrier, geocoder, timezone
from phonenumbers.phonenumberutil import NumberParseException

from ..tasks import Ctx, task

TYPES = {
    0: "fixed_line", 1: "mobile", 2: "fixed_line_or_mobile", 3: "toll_free", 4: "premium_rate",
    5: "shared_cost", 6: "voip", 7: "personal_number", 8: "pager", 9: "uan", 10: "voicemail", 27: "unknown",
}


def parse(raw: str, region: str | None = None) -> dict:
    try:
        n = phonenumbers.parse(raw, region or ("TR" if not raw.strip().startswith("+") else None))
    except NumberParseException as e:
        return {"valid": False, "error": str(e)}
    e164 = phonenumbers.format_number(n, phonenumbers.PhoneNumberFormat.E164)
    intl = phonenumbers.format_number(n, phonenumbers.PhoneNumberFormat.INTERNATIONAL)
    natl = phonenumbers.format_number(n, phonenumbers.PhoneNumberFormat.NATIONAL)
    digits = e164.lstrip("+")
    cc = str(n.country_code)
    nat_digits = str(n.national_number)
    return {
        "valid": phonenumbers.is_valid_number(n),
        "possible": phonenumbers.is_possible_number(n),
        "e164": e164,
        "international": intl,
        "national": natl,
        "country_code": n.country_code,
        "region": phonenumbers.region_code_for_number(n),
        "location": geocoder.description_for_number(n, "en") or None,
        "carrier": carrier.name_for_number(n, "en") or None,
        "line_type": TYPES.get(phonenumbers.number_type(n), "unknown"),
        "timezones": list(timezone.time_zones_for_number(n)),
        "formats": sorted({e164, intl, natl, digits, "0" + nat_digits, nat_digits, f"+{cc} {nat_digits}",
                           intl.replace(" ", "-"), natl.replace(" ", "")}),
        "links": {
            "whatsapp": f"https://wa.me/{digits}",
            "telegram": f"https://t.me/+{digits}",
            "viber": f"viber://chat?number=%2B{digits}",
        },
    }


@task("phone.lookup")
async def phone_lookup(params: dict, ctx: Ctx):
    info = parse(params["phone"], params.get("region"))
    yield {"type": "phone.meta", **info}
    if info.get("valid") and params.get("web", True):
        from .search import metasearch
        quoted = " OR ".join(f'"{f}"' for f in info["formats"][:5])
        async for ev in metasearch(quoted, ctx, limit=30, tag="phone"):
            yield ev
    yield {"type": "done"}
