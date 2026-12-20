#!/usr/bin/env python3
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from moby_omeka_fields import moby_bibo_uri_rows  # noqa: E402


def _uri_row(pid: int, url: str) -> dict:
    return {"property_id": pid, "type": "uri", "@id": url}


def test_moby_bibo_uri_rows_drops_s3_and_adds_moby() -> None:
    item = {
        "bibo:uri": [
            {"@id": "s3://hitsave-incoming/press-material/x/x/"},
            {"@id": "https://www.mobygames.com/game/99/"},
        ]
    }
    rows = moby_bibo_uri_rows(item, "https://www.mobygames.com/game/99/", 1, _uri_row)
    assert len(rows) == 1
    assert rows[0]["@id"].startswith("https://www.mobygames.com/")


def test_moby_bibo_uri_rows_adds_from_game_id_style_url() -> None:
    rows = moby_bibo_uri_rows(None, "https://www.mobygames.com/game/89713", 1, _uri_row)
    assert len(rows) == 1
    assert rows[0].get("is_public") is True


def test_moby_bibo_uri_rows_replaces_an_older_moby_url() -> None:
    item = {
        "bibo:uri": [
            {"@id": "https://www.mobygames.com/game/23340"},
            {"@id": "https://example.org/press-kit"},
        ]
    }
    rows = moby_bibo_uri_rows(item, "https://www.mobygames.com/game/5190/batman-vengeance/", 1, _uri_row)
    assert [r["@id"] for r in rows] == [
        "https://example.org/press-kit",
        "https://www.mobygames.com/game/5190/batman-vengeance/",
    ]


def test_parse_moby_links_labels_order_and_repeats() -> None:
    from moby_omeka_fields import parse_moby_links

    a, b = "https://www.mobygames.com/game/1/a/", "https://www.mobygames.com/game/2/b/"
    assert parse_moby_links(a) == [("", a)]
    assert parse_moby_links(f"Wii: {a}\n  PSP | {b}\nWii again: {a}") == [("Wii", a), ("PSP", b)]


def test_labelled_links_become_uri_labels() -> None:
    a = "https://www.mobygames.com/game/1/a/"
    rows = moby_bibo_uri_rows(None, f"Nintendo DS: {a}", 1, _uri_row)
    assert rows[-1]["@id"] == a and rows[-1]["o:label"] == "Nintendo DS"


def test_ingest_keeps_staff_links_that_include_the_ledger_game() -> None:
    from moby_omeka_fields import has_moby_link

    item = {"bibo:uri": [{"@id": "https://www.mobygames.com/game/1/a/", "o:label": "Wii"},
                         {"@id": "https://www.mobygames.com/game/2/b/", "o:label": "PSP"}]}
    assert has_moby_link(item, "https://mobygames.com/game/2/b")
    assert not has_moby_link(item, "https://www.mobygames.com/game/3/c/")
    assert not has_moby_link(None, "https://www.mobygames.com/game/1/a/")
