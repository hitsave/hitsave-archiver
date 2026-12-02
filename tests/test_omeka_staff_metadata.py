#!/usr/bin/env python3
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from omeka_staff_metadata import (  # noqa: E402
    aip_s3_uri,
    filter_bibo_uri_public,
    merge_staff_preservation_uri,
    uri_value_row,
)


def test_aip_s3_uri() -> None:
    assert (
        aip_s3_uri(bucket="hitsave-incoming", storage_prefix="press-material/game-a/")
        == "s3://hitsave-incoming/press-material/game-a/"
    )


def test_filter_bibo_uri_public_removes_s3() -> None:
    item = {
        "bibo:uri": [
            {"@id": "https://www.mobygames.com/game/1"},
            {"@id": "s3://hitsave-incoming/press-material/x/x/"},
        ]
    }
    out = filter_bibo_uri_public(item)
    assert out is not None
    assert len(out["bibo:uri"]) == 1
    assert out["bibo:uri"][0]["@id"].startswith("https://")


def test_merge_staff_preservation_uri_replaces_s3() -> None:
    term = "dcterms:relation"
    item = {
        term: [
            {"@id": "https://example.org/link"},
            {"@id": "s3://hitsave-incoming/press-material/a/a/"},
            {"@id": "s3://hitsave-incoming/press-material/b/b/"},
        ]
    }
    row = uri_value_row(1, "s3://hitsave-incoming/press-material/c/c/", is_public=False)
    out = merge_staff_preservation_uri(item, term, row)
    ids = [r["@id"] for r in out[term]]
    assert ids == ["https://example.org/link", "s3://hitsave-incoming/press-material/c/c/"]
    assert out[term][-1]["is_public"] is False




def test_merge_staff_preservation_uri_keeps_one_row_per_bag() -> None:
    term = "dcterms:relation"
    a = "s3://hitsave-press/press-material/A/first/"
    b = "s3://hitsave-press/press-material/C/second/"
    stale = "s3://hitsave-incoming/press-material/old/"
    item = {term: [{"@id": "https://example.org/link"}, {"@id": a}, {"@id": stale}]}
    out = merge_staff_preservation_uri(
        item, term, uri_value_row(1, b, is_public=False), [uri_value_row(1, a, is_public=False)]
    )
    assert [r["@id"] for r in out[term]] == ["https://example.org/link", a, b]


def test_merge_staff_preservation_uri_no_duplicate_when_other_equals_new() -> None:
    term = "dcterms:relation"
    a = "s3://hitsave-press/press-material/A/first/"
    out = merge_staff_preservation_uri({}, term, uri_value_row(1, a, is_public=False),
                                       [uri_value_row(1, a, is_public=False)])
    assert [r["@id"] for r in out[term]] == [a]
