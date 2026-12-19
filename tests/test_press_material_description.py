from press_material_description import press_material_description


def test_scrubs_inventory_images_only() -> None:
    inventory = {
        "files": [
            {"path": "data/1024x500.png", "mime": "image/png"},
            {"path": "data/2_mat.jpg", "mime": "image/jpeg"},
        ]
    }
    text = press_material_description("Scrubs", inventory)
    assert text == "Marketing material for Scrubs."


def test_mixed_inventory() -> None:
    inventory = {
        "files": [
            {"path": "data/a.png", "mime": "image/png"},
            {"path": "data/b.pdf", "mime": "application/pdf"},
            {"path": "data/c.mp4", "mime": "video/mp4"},
        ]
    }
    text = press_material_description("Example Game", inventory)
    assert text == "Marketing material for Example Game, including documents and videos."


def test_empty_inventory_fallback() -> None:
    text = press_material_description("Foo", None)
    assert text == "Marketing material for Foo, including digital files from the press kit."
