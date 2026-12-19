"""Press items get the configured resource template with a full-item PUT, and keep a hand-picked one."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from omeka_catalog_common import apply_item_resource_template, load_register_dip_omeka_api  # noqa: E402
from omeka_staff_metadata import require_omeka_api_config  # noqa: E402


class _Resp:
    def __init__(self, body=None):
        self.ok, self.status_code, self._body, self.text = True, 200, body, ""

    def json(self):
        return self._body


class _Session:
    def __init__(self, item, templates=None):
        self.item, self.templates, self.puts, self.patches = item, templates or [], [], []

    def get(self, url, params=None, **kw):
        if url.split("?")[0].endswith("/resource_templates"):
            return _Resp([t for t in self.templates if t["o:label"] == (params or {}).get("label")])
        return _Resp(self.item)

    def put(self, url, json=None, **kw):
        self.puts.append(json)
        return _Resp(json)

    def patch(self, url, json=None, **kw):
        self.patches.append(json)
        return _Resp(json)


class _Api:
    @staticmethod
    def api_url(base, path, creds):
        return f"{base}/api/{path}"


ITEM = {
    "@id": "x", "o:id": 48586, "o:title": "Chime Flat", "o:resource_template": None,
    "o:resource_class": None, "o:item_set": [{"o:id": 1459}],
    "dcterms:title": [{"@value": "Chime Flat"}],
    "dcterms:identifier": [{"@value": "ark:/78322/48586"}],
}
CREDS = {"key_identity": "id", "key_credential": "secret"}
PRESS = {"o:id": 8, "o:label": "Press and Marketing Material", "o:resource_class": {"o:id": 23}}


def test_sets_template_and_class_with_whole_item() -> None:
    s = _Session(dict(ITEM))
    assert apply_item_resource_template(s, "https://o", {}, 48586, 8, resource_class_id=23, api=_Api)
    body = s.puts[0]
    assert body["o:resource_template"] == {"o:id": 8}
    assert body["o:resource_class"] == {"o:id": 23}
    for key in ("dcterms:title", "dcterms:identifier", "o:item_set"):
        assert body[key] == ITEM[key]
    assert "@id" not in body and not s.patches


def test_only_if_unset_keeps_a_hand_picked_template() -> None:
    s = _Session({**ITEM, "o:resource_template": {"o:id": 7}})
    assert not apply_item_resource_template(
        s, "https://o", {}, 48586, 8, resource_class_id=23, only_if_unset=True, api=_Api
    )
    assert not s.puts


def test_no_write_when_already_set() -> None:
    s = _Session({**ITEM, "o:resource_template": {"o:id": 8}, "o:resource_class": {"o:id": 23}})
    assert not apply_item_resource_template(s, "https://o", {}, 48586, 8, resource_class_id=23, api=_Api)
    assert not s.puts


def _api_cfg(**extra):
    return {"api": {"base_url": "https://o/api", "credentials_file": "c.yaml", "site_slug": "s",
                    "default_is_public": False, "item_set_title": "Press", **extra}}


def test_api_config_template_label_is_optional() -> None:
    assert require_omeka_api_config(_api_cfg())["resource_template_label"] is None
    cfg = require_omeka_api_config(_api_cfg(resource_template_label=" Press and Marketing Material "))
    assert cfg["resource_template_label"] == "Press and Marketing Material"
    with pytest.raises(ValueError):
        require_omeka_api_config(_api_cfg(resource_template_label=8))


def test_register_applies_configured_template() -> None:
    reg = load_register_dip_omeka_api()
    s = _Session(dict(ITEM), templates=[PRESS])
    cfg = {"resource_template_label": "Press and Marketing Material"}
    assert reg.apply_press_resource_template(s, "https://o/api", CREDS, 48586, cfg) == PRESS["o:label"]
    assert s.puts[0]["o:resource_template"] == {"o:id": 8}
    assert s.puts[0]["o:resource_class"] == {"o:id": 23}


def test_register_without_label_changes_nothing() -> None:
    reg = load_register_dip_omeka_api()
    s = _Session(dict(ITEM), templates=[PRESS])
    assert reg.apply_press_resource_template(s, "https://o/api", CREDS, 48586, {}) is None
    assert not s.puts


def test_register_unknown_template_fails_loudly() -> None:
    reg = load_register_dip_omeka_api()
    s = _Session(dict(ITEM), templates=[])
    with pytest.raises(RuntimeError, match="Resource template not found"):
        reg.apply_press_resource_template(s, "https://o/api", CREDS, 48586, {"resource_template_label": "Nope"})
