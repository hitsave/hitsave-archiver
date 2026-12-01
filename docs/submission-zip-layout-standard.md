# Submission zip layout standard (planned)

This is a design target for how archivists should lay out zip submissions, and how
`ingest-submission.py` should decide which files form the game package before BagIt ingest. It is
not fully implemented yet. Today the stack only unwraps a single top-level folder, and it ingests
loose files at the zip root as they are if they pass the extension allowlist.

The goal: make zip the standard archivist delivery format, and decide unambiguously what the game
package is before BagIt ingest.

## Archivist guidance (to publish with the standard)

1. Preferred: one zip per game, with one top-level folder named like the game: `GameName/...`.
2. Acceptable: a zip named `GameName.zip` with all files at the root, no folder.
3. Optional: include `hitsave-submission.yaml` for a stable `game_key` and Omeka title.
4. Don't send executables, installers or nested zips; press images and docs only (see the
   allowlist in `submissions.yaml`).

## Terms

| Term | Meaning |
|------|---------|
| Archive base name | Zip filename without `.zip` (e.g. `Pac-Man_CDX` from `Pac-Man_CDX.zip`) |
| Game folder | Directory whose contents become `source_game_folder` for BagIt ingest |
| Game name | Human title / slug source: manifest, folder name, or archive base name |
| Quarantine | Reject with an explicit reason; zip → `failed/` (or future `quarantine/`); no ingest |

## Resolution order (planned)

After a safe extract under `workspace/<archive>/extracted/`:

```
1. hitsave-submission.yaml (if present)
   → omeka_item_title override (already supported)
   → game_key (planned; the manifest's game_key is read today but not used)

2. Single top-level directory, no loose files at extract root
   → game folder = that directory
   → game name default = directory name (normalized for display / slug)

3. Else: loose files and/or multiple top-level directories
   → If EVERYTHING at extract root is allowlisted press material AND
     archive base name looks like a valid game slug
   → Re-stage into workspace/.../game/<archive_base_name>/
   → game folder = that new directory
   → game name default = archive base name (normalized)

4. Else: quarantine
   → Example: bob.zip containing only run.exe at root
   → Reason: layout_unrecognized or disallowed_content_at_root
```

Step 3 is new: `MyGame.zip` with `screenshot.jpg` + `readme.txt` at the root (no folder) still
ingests as game `MyGame`.

Step 4 is stricter than today: a lone `.exe` (or other disallowed type) at the root goes to
quarantine, instead of failing with a generic allowlist error buried in logs.

## Examples

| Zip | Contents | Outcome |
|-----|----------|---------|
| `Topatoi.zip` | `Topatoi/*.jpg` | OK: rule 2, folder name = game |
| `Pac-Man_CDX.zip` | `readme.txt`, `box.jpg` at root | OK: rule 3, restage under `Pac-Man_CDX/` |
| `Pac-Man_CDX.zip` | `Pac-Man_CDX/readme.txt` | OK: rule 2 |
| `bob.zip` | `setup.exe` only | Quarantine: rule 4 |
| `bob.zip` | `notes.txt` only | OK: rule 3 if `.txt` allowed and `bob` is valid slug |
| `materials.zip` | `game_a/`, `game_b/` | Quarantine: multiple roots (unless batch manifest defines splits; out of scope v1) |

## Valid game name from the filename (planned rules)

When restaging (rule 3), use the archive base name:

- Strip `.zip`; normalize the display title with the existing `normalize_display_title`.
- `game_key`: the manifest's `game_key` when set. Otherwise ingest makes the package id from the
  title, as for every package (`make_package_id()` in `package_identity.py`).
- Reject archive names that are too short, generic or placeholders, e.g. `materials`, `files`,
  `download`, `bob` (configurable blocklist in `submissions.yaml`).
- Optional future: fuzzy match the archive base name against Moby or the internal catalog before
  ingest.

## Quarantine vs failed

| Today | Planned |
|-------|---------|
| Any error → `failed/` + `error.txt` | Quarantine = layout/content policy (operator review, maybe return to archivist) |
| | Failed = virus, zip bomb, I/O, BagIt/Wasabi errors |

Config sketch (not wired yet):

```yaml
layout:
  mode: standard
  restage_loose_files: true
  generic_archive_names:
    - materials
    - files
    - download
    - archive
    - bob
  quarantine_subdir: quarantine   # optional separate dir under submissions root
```

## Implementation checklist

- [ ] `resolve_game_package(extract_root, archive_stem, config) -> GamePackage | QuarantineReason` in `submission_common.py`
- [ ] Restage step: copy/move loose allowlisted files into `.../game/<stem>/`
- [ ] Quarantine path + ledger status `quarantine` (schema migration) or structured `error_message` prefix
- [ ] Fixture zips: loose-jpg ok, loose-exe quarantine, multi-root quarantine
- [ ] Extend `test-submission-security-fixtures.sh` or add `test-submission-layout-fixtures.sh`

## Relation to current code

| Behavior | Today |
|----------|--------|
| Single top-level folder | `resolve_source_folder()` |
| game_key | The package id from the title (`make_package_id()`); a manifest `game_key` is read but not passed to ingest |
| Loose files at root | Used as `source_game_folder` if allowlist passes |
| `.exe` at root | Rejected (allowlist), zip → `failed/` |

See also: [portable-submissions.md](./portable-submissions.md).
