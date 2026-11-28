import io
from datetime import datetime, timezone

import numpy as np
from PIL import Image

from corvid import sites, vision
from corvid.ai import parse_json
from corvid.modules.autopilot import heuristic_parse
from corvid.modules.geo import map_links, sun_position
from corvid.modules.identity import clean_name, own_emails, parse_date, person_like
from corvid.net import domain_key


def test_site_database_is_valid():
    db = sites.load_db()
    assert sites.valid_db(db)
    assert db["count"] == len(db["sites"])
    ids = [s["id"] for s in db["sites"]]
    assert len(ids) == len(set(ids))


def test_random_username_is_unlikely_to_exist():
    a, b = sites.random_username(), sites.random_username()
    assert a != b and a.startswith("zq") and len(a) == 14


def test_domain_key():
    assert domain_key("https://www.bbc.co.uk/news") == "bbc.co.uk"
    assert domain_key("https://gist.github.com/torvalds") == "github.com"


def test_clean_name():
    assert clean_name("Linus Torvalds (@torvalds) / X", "torvalds") == "Linus Torvalds"
    assert clean_name("torvalds", "torvalds") == ""
    assert clean_name(None) == ""


def test_person_like():
    assert person_like("Linus Torvalds")
    assert not person_like("Contact Support")
    assert not person_like("")


def test_own_emails_drop_site_addresses():
    acc = {"url": "https://example.com/u/jane",
           "profile": {"emails": ["support@example.com", "jane@example.com", "jane.doe@gmail.com"]}}
    assert own_emails(acc) == {"jane.doe@gmail.com"}


def test_parse_date():
    assert parse_date("2011-09-03T15:26:22Z") == "2011-09-03"
    assert parse_date(None) is None


def test_parse_json_from_fenced_reply():
    assert parse_json('Sure:\n```json\n{"a": 1}\n```') == {"a": 1}
    assert parse_json("") is None


def test_heuristic_query_parse():
    out = heuristic_parse("find jane doe from izmir, her mail is jane@example.com")
    seeds = {(s["kind"], s["value"]) for s in out["seeds"]}
    assert ("email", "jane@example.com") in seeds
    assert ("name", "Jane Doe") in seeds


def test_sun_position_noon_is_high():
    sp = sun_position(41.0, 29.0, datetime(2024, 6, 21, 10, 0, tzinfo=timezone.utc))
    assert sp["elevation"] > 60
    assert 150 < sp["azimuth"] < 210


def test_map_links():
    links = map_links(41.0, 29.0)
    assert "41.0,29.0" in links["google"]


def _jpeg(img: Image.Image) -> bytes:
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=90)
    return buf.getvalue()


def test_perceptual_hash_survives_resize():
    rng = np.random.default_rng(1)
    base = Image.fromarray(rng.integers(0, 255, (64, 64, 3), dtype=np.uint8)).resize((256, 256))
    a = vision.hashes(_jpeg(base))
    b = vision.hashes(_jpeg(base.resize((128, 128))))
    other = vision.hashes(_jpeg(Image.fromarray(rng.integers(0, 255, (64, 64, 3), dtype=np.uint8)).resize((256, 256))))
    assert vision.hamming(a["phash"], b["phash"]) <= 6
    assert vision.hamming(a["phash"], other["phash"]) > 16


def test_migrate_legacy(tmp_path):
    from corvid.config import migrate_legacy
    old, new = tmp_path / "corvid", tmp_path / "new"
    (old / "reports").mkdir(parents=True)
    (old / "corvid.db").write_bytes(b"db")
    (old / "corvid.exe").write_bytes(b"exe")
    assert sorted(migrate_legacy(old, new)) == ["corvid.db", "reports"]
    assert (new / "corvid.db").read_bytes() == b"db"
    assert (old / "corvid.exe").exists() and not (new / "corvid.exe").exists()
    assert migrate_legacy(old, new) == []
