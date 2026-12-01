# hitsave-dump-sidecars

This package parses the sidecar files that come with disc and cartridge dumps. It is the single copy of the parser that both hitsave-archiver and hitsave-intake use.

- `hitsave_dump_sidecars.redump`: Redump `submissionInfo.txt` (checksums, titles, disc image suffixes)
- `hitsave_dump_sidecars.nointro`: No-Intro / dumping.guide sidecars
- `hitsave_dump_sidecars.switch`: Nintendo Switch cart dumps (No-Intro `Submission.xml`)

It uses only the standard library and has no dependencies.

- hitsave-archiver installs it from this folder (`ingest-worker/Dockerfile`) to classify dumps and build catalog metadata.
- hitsave-intake installs it from GitHub, pinned to a commit in its `requirements.txt`. Intake uses the parser to verify checksums before it promotes a package to `ready/`.

## Change the parser

1. Edit it here and merge to `main` (tests: `tests/test_dump_redump_titles.py`,
   `tests/test_dump_nointro.py`).
2. In hitsave-intake, bump the commit in `requirements.txt` to the merge commit, then rebuild
   the intake image. Until the pin moves, intake keeps the previous version, so a parser change
   never reaches intake by accident.
