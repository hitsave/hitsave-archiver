"""Press-material content policy checks (booru-style dumps, etc.)."""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path


class ContentPolicyError(RuntimeError):
    """Source folder violates content policy (quarantine when enforce is on)."""

    def __init__(self, code: str, message: str, *, matches: list[str]) -> None:
        super().__init__(message)
        self.code = code
        self.matches = matches


@dataclass(frozen=True)
class BooruFilenameRules:
    enabled: bool = True
    min_double_underscore_segments: int = 3


@dataclass(frozen=True)
class HashNamedImageRules:
    """Opaque md5-style image names (scraped wallpapers), not press-kit filenames."""

    enabled: bool = True


@dataclass(frozen=True)
class ContentPolicyConfig:
    enforce: bool = True
    booru: BooruFilenameRules = BooruFilenameRules()
    hash_named_images: HashNamedImageRules = HashNamedImageRules()


# Danbooru/safebooru wallpaper exports: {post_id}__tag__tag__...__wallpaper.jpg
_BOORU_WALLPAPER = re.compile(
    r"^\d+__(?:.+__)+wallpaper\.(?:jpe?g|png|webp|gif)$",
    re.IGNORECASE,
)


_HASH_NAMED_IMAGE = re.compile(
    r"^[a-f0-9]{32}\.(?:jpe?g|png|webp|gif|bmp|tiff?)$",
    re.IGNORECASE,
)
_IMAGE_EXT = frozenset({".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp", ".tif", ".tiff"})


def load_content_policy(ingest_cfg: dict) -> ContentPolicyConfig:
    block = (ingest_cfg.get("content_policy") or {}).get("blockers") or {}
    booru = block.get("booru_tagged_filenames") or {}
    hash_named = block.get("hash_named_images") or {}
    return ContentPolicyConfig(
        enforce=bool((ingest_cfg.get("content_policy") or {}).get("enforce", True)),
        booru=BooruFilenameRules(
            enabled=bool(booru.get("enabled", True)),
            min_double_underscore_segments=int(booru.get("min_double_underscore_segments", 3)),
        ),
        hash_named_images=HashNamedImageRules(
            enabled=bool(hash_named.get("enabled", True)),
        ),
    )


def _word_tag_count(lower: str) -> int:
    """Tag segments after the post id that contain a real word (3+ letters in a row).

    Booru exports are {post_id}__tag__tag__...; a Japanese file name whose characters were
    replaced with underscores ("001___-___R__s.jpg") has the shape but no words.
    """
    stem = lower.rsplit(".", 1)[0]
    return sum(1 for seg in re.split(r"__+", stem)[1:] if re.search(r"[a-z]{3}", seg))


def is_booru_tagged_filename(name: str, *, rules: BooruFilenameRules) -> bool:
    if not rules.enabled:
        return False
    base = Path(name).name
    if not base or base.startswith("."):
        return False
    lower = base.lower()
    if _word_tag_count(lower) < 2:
        return False
    if _BOORU_WALLPAPER.match(lower):
        return True
    if lower.count("__") < rules.min_double_underscore_segments:
        return False
    # Post id + tag segments separated by double underscores (not single underscores).
    return bool(re.match(r"^\d+__(?:[^/\\]+__){2,}[^/\\]+\.[a-z0-9]{2,5}$", lower))


def is_hash_named_image_filename(name: str) -> bool:
    base = Path(name).name
    if not base or base.startswith("."):
        return False
    return bool(_HASH_NAMED_IMAGE.match(base.lower()))


def _is_image_file(path: Path) -> bool:
    return path.suffix.lower() in _IMAGE_EXT


# Folders of thumbnails that a press kit keeps next to its full-size images. Their files are often
# hash-named, so they don't count (owner rule, 2026-12-06).
THUMBNAIL_FOLDERS = frozenset({"small"})


def _in_thumbnail_folder(rel: Path) -> bool:
    return any(part.lower() in THUMBNAIL_FOLDERS for part in rel.parts[:-1])


def scan_folder_for_hash_named_images(root: Path, rules: HashNamedImageRules) -> list[str]:
    """Hash-named images in the SIP; one is enough to block it.

    No press kit names a file with an MD5 hash: such names come from image-site scrapes, which
    often mix in a few files with other names (bare numbers, for example). Images inside a
    thumbnail folder (``Small/``) are the exception: they are small copies of the kit's images."""
    if not rules.enabled:
        return []
    hash_hits: list[str] = []
    for path in sorted(root.rglob("*")):
        if not path.is_file() or path.name.startswith("."):
            continue
        if _in_thumbnail_folder(path.relative_to(root)):
            continue
        if _is_image_file(path) and is_hash_named_image_filename(path.name):
            hash_hits.append(path.relative_to(root).as_posix())
    return hash_hits


def scan_folder_for_booru(root: Path, rules: BooruFilenameRules) -> list[str]:
    hits: list[str] = []
    for path in sorted(root.rglob("*")):
        if not path.is_file() or path.name.startswith("."):
            continue
        rel = path.relative_to(root).as_posix()
        if is_booru_tagged_filename(path.name, rules=rules):
            hits.append(rel)
    return hits


def _raise_or_warn(policy: ContentPolicyConfig, code: str, message: str, matches: list[str]) -> None:
    if not policy.enforce:
        print(f"content_policy (warn only): {message}", flush=True)
        return
    raise ContentPolicyError(code, message, matches=matches)


def check_source_content_policy(source: Path, ingest_cfg: dict) -> None:
    """Raise ContentPolicyError when enforce is on and blockers match."""
    policy = load_content_policy(ingest_cfg)

    if policy.booru.enabled:
        matches = scan_folder_for_booru(source, policy.booru)
        if matches:
            sample = ", ".join(matches[:5])
            extra = f" (+{len(matches) - 5} more)" if len(matches) > 5 else ""
            message = (
                f"Content policy blocked booru-style filenames ({len(matches)} file(s)): "
                f"{sample}{extra}"
            )
            _raise_or_warn(policy, "booru_tagged_filenames", message, matches)

    if policy.hash_named_images.enabled:
        matches = scan_folder_for_hash_named_images(source, policy.hash_named_images)
        if matches:
            sample = ", ".join(matches[:5])
            extra = f" (+{len(matches) - 5} more)" if len(matches) > 5 else ""
            message = (
                f"Content policy blocked opaque hash-named image(s) ({len(matches)} file(s)): "
                f"{sample}{extra}. Expected press-kit filenames, not md5-style wallpaper dumps."
            )
            _raise_or_warn(policy, "hash_named_images", message, matches)


def write_quarantine_details(quarantine_dir: Path, *, exc: BaseException, matches: list[str] | None = None) -> None:
    quarantine_dir.mkdir(parents=True, exist_ok=True)
    from datetime import datetime, timezone

    lines = [datetime.now(timezone.utc).isoformat(), str(exc), ""]
    if matches:
        lines.append("matched_files:")
        lines.extend(matches)
        lines.append("")
    (quarantine_dir / "error.txt").write_text("\n".join(lines), encoding="utf-8")
