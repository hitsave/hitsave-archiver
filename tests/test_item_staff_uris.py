"""A record's staff s3:// list follows its complete packages after a quarantine or a release."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import item_staff_uris  # noqa: E402
import omeka_staff_metadata  # noqa: E402


class _Cursor:
    def __init__(self, keys):
        self.keys, self.queries = keys, []

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def execute(self, sql, args):
        self.queries.append((sql, args))

    def fetchall(self):
        return [(k,) for k in self.keys]


class _Conn:
    def __init__(self, keys):
        self.cur = _Cursor(keys)

    def cursor(self):
        return self.cur


def _refresh(monkeypatch, keys):
    calls = []
    monkeypatch.setattr(omeka_staff_metadata, "apply_item_aip_uri",
                        lambda session, base, creds, key, item, **kw: calls.append((key, item)) or "s3://x/")
    conn = _Conn(keys)
    result = item_staff_uris.refresh_item_staff_uris(
        object(), "https://omeka", {}, 31140, conn=conn, ingest_cfg={}, config_root=ROOT, api=object())
    return result, calls, conn.cur.queries


def test_rebuilds_from_the_oldest_complete_package(monkeypatch) -> None:
    result, calls, queries = _refresh(monkeypatch, ["eternal-blade-new", "eternal-blade-newer"])
    assert result == "eternal-blade-new"
    assert calls == [("eternal-blade-new", 31140)]
    sql, args = queries[0]
    assert "status = 'complete'" in sql and "ORDER BY id" in sql and args == (31140,)


def test_record_without_a_complete_package_is_left_alone(monkeypatch) -> None:
    result, calls, _ = _refresh(monkeypatch, [])
    assert result is None and calls == []
