"""Copying Omeka originals and assets to Glacier (scripts/glacier-copy-omeka.py)."""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))

from glacier_fakes import FakeS3, client_error, sha256_of  # noqa: E402

_spec = importlib.util.spec_from_file_location("glacier_copy_omeka", ROOT / "scripts" / "glacier-copy-omeka.py")
job = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(job)

PHOTO = b"jpeg bytes of a magazine scan"
LOGO = b"png bytes of the site logo"


def media(path: str, data: bytes, label: str = "media 1") -> "job.Entry":
    return job.Entry(path, len(data), sha256_of(data), label)


@pytest.fixture
def env():
    src, dst = FakeS3(), FakeS3()
    src.put("original/NP-001/IMG_1.jpg", PHOTO)
    src.put("asset/logo.png", LOGO)
    entries = [media("original/NP-001/IMG_1.jpg", PHOTO), job.Entry("asset/logo.png", None, None, "asset 1")]

    def run(argv, entries=entries):
        return job.run(argv, entries=entries, src_s3=src, dst_s3=dst, dst_bucket="copy")

    return src, dst, run


def test_report_only_by_default_uploads_nothing(env):
    src, dst, run = env
    s = run([])
    assert s["files_due"] == 2 and s["files_copied"] == 0 and not s["executed"]
    assert dst.puts == []


def test_copies_originals_and_assets_under_omeka_prefix_with_their_sha256(env):
    src, dst, run = env
    s = run(["--execute"])
    assert s["files_copied"] == 2 and s["damaged"] == s["missing"] == s["failed"] == 0
    photo = dst.objects["omeka/original/NP-001/IMG_1.jpg"]
    assert photo.data == PHOTO and photo.storage_class == "DEEP_ARCHIVE"
    assert photo.metadata["sha256"] == sha256_of(PHOTO)
    assert dst.objects["omeka/asset/logo.png"].metadata["sha256"] == sha256_of(LOGO)


def test_second_run_copies_nothing(env):
    src, dst, run = env
    run(["--execute"])
    puts = list(dst.puts)
    s = run(["--execute"])
    assert s["files_due"] == 0 and dst.puts == puts


def test_damaged_original_is_not_uploaded(env):
    src, dst, run = env
    src.put("original/NP-001/IMG_1.jpg", b"jpeg bytes of a magazine scaX")  # same size, other bytes
    s = run(["--execute"])
    assert s["damaged"] == 1
    assert "omeka/original/NP-001/IMG_1.jpg" not in dst.objects


def test_size_differing_from_omeka_is_damage(env):
    src, dst, run = env
    src.put("original/NP-001/IMG_1.jpg", PHOTO + b"extra")
    s = run(["--execute"])
    assert s["damaged"] == 1 and "omeka/original/NP-001/IMG_1.jpg" not in dst.objects


def test_missing_source_file_is_reported_and_the_run_goes_on(env):
    src, dst, run = env
    entries = [media("original/gone.jpg", PHOTO, "media 9"), media("original/NP-001/IMG_1.jpg", PHOTO)]
    s = run(["--execute"], entries=entries)
    assert s["missing"] == 1 and s["files_copied"] == 1


def test_access_denied_on_one_source_file_is_reported_not_fatal(env):
    src, dst, run = env
    real_head = src.head_object

    def head(Bucket, Key, **kw):
        if Key == "original/denied.jpg":
            raise client_error("AccessDenied", "HeadObject", 403)
        return real_head(Bucket=Bucket, Key=Key, **kw)

    src.head_object = head
    entries = [media("original/denied.jpg", PHOTO, "media 9"), media("original/NP-001/IMG_1.jpg", PHOTO)]
    s = run(["--execute"], entries=entries)
    assert s["missing"] == 1 and s["files_copied"] == 1


def test_many_unreadable_source_files_in_a_row_stop_the_run(env):
    src, dst, run = env
    src.deny_all()
    entries = [media(f"original/{i}.jpg", PHOTO, f"media {i}") for i in range(job.MAX_SOURCE_ERRORS_IN_A_ROW + 5)]
    with pytest.raises(job.FatalError):
        run(["--execute"], entries=entries)
    assert dst.puts == []


def test_access_denied_on_the_copy_bucket_is_fatal(env):
    src, dst, run = env
    dst.deny_all()
    with pytest.raises(job.FatalError):
        run([])


def test_size_change_makes_a_file_due_again(env):
    src, dst, run = env
    run(["--execute"])
    bigger = PHOTO + b" rescanned"
    src.put("original/NP-001/IMG_1.jpg", bigger)
    s = run(["--execute"], entries=[media("original/NP-001/IMG_1.jpg", bigger)])
    assert s["files_copied"] == 1
    assert dst.objects["omeka/original/NP-001/IMG_1.jpg"].data == bigger


def test_verify_target_recopies_a_file_whose_digest_is_wrong(env):
    src, dst, run = env
    dst.put("omeka/original/NP-001/IMG_1.jpg", PHOTO, metadata={"sha256": "0" * 64})
    assert run(["--execute"])["files_due"] == 1  # the asset only: sizes match
    s = run(["--execute", "--verify-target"])
    assert s["files_copied"] == 1
    assert dst.objects["omeka/original/NP-001/IMG_1.jpg"].metadata["sha256"] == sha256_of(PHOTO)


def test_files_in_the_copy_but_not_in_omeka_are_counted_never_deleted(env):
    src, dst, run = env
    dst.put("omeka/original/removed.jpg", PHOTO)
    s = run(["--execute"])
    assert s["in_copy_not_in_omeka"] == 1
    assert "omeka/original/removed.jpg" in dst.objects


def test_max_gb_skips_files_that_do_not_fit(env):
    src, dst, run = env
    big = b"x" * 2000
    src.put("original/big.jpg", big)
    entries = [media("original/NP-001/IMG_1.jpg", PHOTO), media("original/big.jpg", big, "media 2")]
    s = run(["--execute", "--max-gb", "0.000001"], entries=entries)  # 1,000 bytes
    assert s["files_copied"] == 1 and "omeka/original/big.jpg" not in dst.objects


class FakeResponse:
    def __init__(self, rows):
        self.rows = rows

    def raise_for_status(self):
        pass

    def json(self):
        return self.rows


class FakeSession:
    def __init__(self, pages: dict[str, list[list[dict]]]):
        self.pages = pages
        self.calls: list[tuple[str, dict]] = []

    def get(self, url, params, timeout):
        self.calls.append((url, params))
        resource = url.rsplit("/", 1)[1]
        pages = self.pages[resource]
        n = params["page"]
        return FakeResponse(pages[n - 1] if n <= len(pages) else [])


def test_omeka_entries_pages_through_media_and_assets():
    session = FakeSession({
        "media": [[{"o:id": 1, "o:filename": "a/1.jpg", "o:size": 10, "o:sha256": "ab"},
                   {"o:id": 2, "o:filename": None}],
                  [{"o:id": 3, "o:filename": "3.tif", "o:size": 20, "o:sha256": "cd"}]],
        "assets": [[{"o:id": 7, "o:filename": "logo.png"}]],
    })
    out = job.omeka_entries(session, "https://omeka.test/api", {"key_identity": "i", "key_credential": "c"})
    assert out == [
        job.Entry("original/a/1.jpg", 10, "ab", "media 1"),
        job.Entry("original/3.tif", 20, "cd", "media 3"),
        job.Entry("asset/logo.png", None, None, "asset 7"),
    ]
    media_calls = [p for u, p in session.calls if u.endswith("/media")]
    assert all(p["has_original"] == 1 for p in media_calls)
