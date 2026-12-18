"""reclassify_dump_as_press_material.py: target layout, bag rewrite and verification."""
from __future__ import annotations

import hashlib
import importlib.util
import io
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("reclassify", ROOT / "scripts" / "reclassify_dump_as_press_material.py")
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)

PKG = "devils-on-the-moon-pinball-01a28ad9-a420-74ff-aa2b-a721507a0db4"
OLD = f"dumps/Others/D/{PKG}"
NEW = f"press-material/D/{PKG}"


class TwoBucketS3:
    """Enough of boto3's S3 client for these scripts, with several buckets."""

    def __init__(self):
        self.store: dict[tuple[str, str], bytes] = {}

    def put_object(self, Bucket, Key, Body, **_):
        self.store[(Bucket, Key)] = Body if isinstance(Body, bytes) else Body.read()

    def upload_file(self, Filename, Bucket, Key, **_):
        self.store[(Bucket, Key)] = Path(Filename).read_bytes()

    def get_object(self, Bucket, Key, **_):
        return {"Body": io.BytesIO(self.store[(Bucket, Key)])}

    def delete_object(self, Bucket, Key, **_):
        self.store.pop((Bucket, Key), None)

    def copy(self, source, bucket, key, **_):
        self.store[(bucket, key)] = self.store[(source["Bucket"], source["Key"])]

    def get_paginator(self, _name):
        s3 = self

        class P:
            def paginate(self, Bucket, Prefix=""):
                yield {"Contents": [{"Key": k, "Size": len(v)} for (b, k), v in sorted(s3.store.items())
                                    if b == Bucket and k.startswith(Prefix)]}
        return P()


def sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def make_bag(s3: TwoBucketS3, bucket: str = "dumps", prefix: str = OLD) -> None:
    payload = {"data/Devils On The Moon Pinball/Key Art.png": b"png" * 100}
    submission = {"package_id": PKG, "package_uuid": "01a28ad9-a420-74ff-aa2b-a721507a0db4",
                  "omeka_item_title": "Devils On The Moon Pinball", "submission_date": "2026-01-01",
                  "wasabi_key": OLD, "package_storage_prefix": OLD, "repository_code": "hitsave",
                  "dump_class": "other", "dump_system": None, "dump_category": None}
    tags = {
        "bag-info.txt": (f"External-Description: Devils On The Moon Pinball; package_id={PKG}; "
                         f"wasabi=s3://dumps/{OLD}/; submission_date=2026-01-01\n").encode(),
        "metadata/submission.json": json.dumps(submission, indent=2).encode() + b"\n",
        "manifest-sha256.txt": "".join(f"{sha(v)}  {k}\n" for k, v in payload.items()).encode(),
    }
    for rel, body in {**payload, **tags}.items():
        s3.put_object(Bucket=bucket, Key=f"{prefix}/{rel}", Body=body)
    s3.put_object(Bucket=bucket, Key=f"{prefix}/tagmanifest-sha256.txt",
                  Body="".join(f"{sha(v)}  {k}\n" for k, v in tags.items()).encode())


def test_press_prefix_follows_the_press_layout():
    assert mod.press_prefix(PKG, "D") == NEW


def test_press_submission_drops_dump_fields_and_points_at_new_location():
    out = mod.press_submission({"package_id": PKG, "dump_class": "other", "dump_system": None,
                                "dump_category": None, "wasabi_key": OLD, "package_storage_prefix": OLD},
                               new_prefix=NEW, new_uri=f"s3://press/{NEW}/")
    assert not {"dump_class", "dump_system", "dump_category"} & out.keys()
    assert out["wasabi_key"] == out["package_storage_prefix"] == NEW
    assert out["aip_wasabi_prefix"] == f"s3://press/{NEW}/"
    assert out["package_id"] == PKG


def test_without_storage_url_removes_only_the_old_location():
    rows = [{"@id": f"https://s3.us-east-2.wasabisys.com/hitsave-dumps/{OLD}/"},
            {"@id": "https://www.mobygames.com/game/1"}]
    assert mod.without_storage_url(rows, "hitsave-dumps", OLD) == [{"@id": "https://www.mobygames.com/game/1"}]


def test_copy_then_rewrite_keeps_a_valid_bag_and_the_payload():
    s3 = TwoBucketS3()
    make_bag(s3)
    assert mod.copy_package(s3, "dumps", OLD, "press", NEW) == 5
    assert mod.verify_bag(s3, "press", NEW) == []
    assert mod.copy_package(s3, "dumps", OLD, "press", NEW) == 0  # re-run copies nothing

    written = mod.rewrite_tag_files(s3, "press", NEW, game_key=PKG, old_uri=f"s3://dumps/{OLD}/",
                                    new_uri=f"s3://press/{NEW}/")
    assert "metadata/submission.json" in written and written[-1] == "tagmanifest-sha256.txt"
    assert mod.verify_bag(s3, "press", NEW) == []
    sub = json.loads(s3.store[("press", f"{NEW}/metadata/submission.json")])
    assert sub["package_storage_prefix"] == NEW and "dump_class" not in sub
    assert f"wasabi=s3://press/{NEW}/" in s3.store[("press", f"{NEW}/bag-info.txt")].decode()
    events = [k for (b, k) in s3.store if b == "press" and "/metadata/premis/" in k]
    assert len(events) == 1 and b"Reclassified from dump" in s3.store[("press", events[0])]
    assert s3.store[("press", f"{NEW}/manifest-sha256.txt")] == s3.store[("dumps", f"{OLD}/manifest-sha256.txt")]
    # Second run: nothing left to rewrite, no second event.
    assert mod.rewrite_tag_files(s3, "press", NEW, game_key=PKG, old_uri="x", new_uri=f"s3://press/{NEW}/") == []


def test_verify_bag_reports_a_damaged_payload_file():
    s3 = TwoBucketS3()
    make_bag(s3)
    mod.copy_package(s3, "dumps", OLD, "press", NEW)
    s3.store[("press", f"{NEW}/data/Devils On The Moon Pinball/Key Art.png")] = b"broken"
    problems = mod.verify_bag(s3, "press", NEW)
    assert len(problems) == 1 and "Key Art.png" in problems[0]


def test_copy_package_fails_when_an_object_is_missing_after_copy():
    s3 = TwoBucketS3()
    make_bag(s3)
    s3.copy = lambda *a, **k: None  # copies silently fail
    with pytest.raises(RuntimeError, match="missing or wrong size"):
        mod.copy_package(s3, "dumps", OLD, "press", NEW)
