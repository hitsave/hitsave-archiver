"""Bag-only registration onto an existing Omeka item (attach_to_omeka_item)."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import omeka_attach_existing as m  # noqa: E402

DIP = "omeka_dip_package"


def _flat(mid: int, public: bool = True) -> dict:
    return {"o:id": mid, "o:ingester": "upload", "o:renderer": "file", "o:is_public": public, "data": []}


def _pkg(mid: int, prefix: str = "press-material/B/bmx-xxx-01a") -> dict:
    return {
        "o:id": mid,
        "o:ingester": DIP,
        "o:renderer": DIP,
        "o:is_public": True,
        "data": {"dip_storage": "wasabi-s3", "package_storage_prefix": prefix},
    }


class _Resp:
    def __init__(self, body, ok=True):
        self._body, self.ok = body, ok
        self.status_code, self.text = (200 if ok else 404), ""

    def json(self):
        return self._body


class _Session:
    def __init__(self, bodies):
        self.bodies, self.patches = bodies, []

    def get(self, url, **_):
        return _Resp(self.bodies[url]) if url in self.bodies else _Resp({}, ok=False)

    def patch(self, url, json, **_):
        self.patches.append((url, json))
        return _Resp({})


def _url(base, path, creds):
    return f"{base}/{path}"


@pytest.mark.parametrize("raw,want", [(None, None), ("", None), (17734, 17734), ("16481", 16481)])
def test_attach_item_id(raw, want) -> None:
    assert m.attach_item_id({"attach_to_omeka_item": raw}) == want
    assert m.attach_item_id({}) is None


@pytest.mark.parametrize("raw", [True, "abc", 0, -3])
def test_attach_item_id_rejects_bad_values(raw) -> None:
    with pytest.raises(SystemExit):
        m.attach_item_id({"attach_to_omeka_item": raw})


def test_missing_item_stops() -> None:
    with pytest.raises(SystemExit):
        m.get_item(_Session({}), "b", {}, 5, api_url=_url)


def test_item_media_in_item_order() -> None:
    s = _Session({"b/media/2": _flat(2), "b/media/1": _flat(1)})
    got = m.item_media(s, "b", {}, {"o:media": [{"o:id": 2}, {"o:id": 1}]}, api_url=_url)
    assert [b["o:id"] for b in got] == [2, 1]


OURS = "press-material/C/current-folder-01b"
NOBODY = (set(), set())


def _ours(media, ledger_media=None, others=NOBODY):
    return m.our_package_id(
        media, dip_ingester=DIP, ledger_media_id=ledger_media, package_storage_prefix=OURS,
        others=others, item_id=5,
    )


def test_item_without_a_bag_gets_one() -> None:
    assert _ours([_flat(1)]) is None
    assert _ours([_flat(1), _pkg(9, prefix="disc-contents/x")]) is None


def test_rerun_finds_our_package_by_media_id_or_prefix() -> None:
    assert _ours([_pkg(7)], ledger_media=7) == 7
    # The ledger update failed after the media was added: the prefix still identifies it.
    assert _ours([_pkg(7), _pkg(8, prefix=OURS)]) == 8


def test_second_bag_next_to_another_ledger_rows_bag() -> None:
    by_media = ({7}, set())
    by_prefix = (set(), {"press-material/B/bmx-xxx-01a"})
    assert _ours([_flat(1), _pkg(7)], others=by_media) is None
    assert _ours([_flat(1), _pkg(7)], others=by_prefix) is None


@pytest.mark.parametrize("ledger_media", [None, 8])
def test_package_no_ledger_row_owns_stops(ledger_media) -> None:
    with pytest.raises(SystemExit):
        _ours([_pkg(7)], ledger_media=ledger_media)


def test_only_public_flat_media_are_hidden() -> None:
    media = [_flat(1), _flat(2, public=False), _pkg(7), _pkg(9, prefix="disc-contents/x"), _flat(3)]
    hide = m.flat_media_to_hide(media, keep_media_id=7, dip_ingester=DIP)
    assert [b["o:id"] for b in hide] == [1, 3]


def test_hide_sends_only_visibility() -> None:
    s = _Session({})
    m.hide_media(s, "b", {}, 4, api_url=_url)
    assert s.patches == [("b/media/4", {"o:is_public": False})]
