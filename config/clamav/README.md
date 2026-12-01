# ClamAV for preservation ingest

Compose bind-mounts `clamd.conf` into the `clamav` service. The image ships a full template, so this file holds only the directives we override. Each one is explained below.

| Setting | Why |
|---------|-----|
| `TCPSocket 3310` | `ingest-worker` talks to clamd with `pyclamd` over the Compose network (`clamav:3310`). |
| `MaxFiles` / `MaxRecursion` | Align with `config/preservation/submissions.yaml` → `limits.max_archive_members` (50000) and archive depth. |
| `MaxFileSize`, `MaxScanSize`, `StreamMaxLength`, `PCREMaxFileSize` = `0` | No limit below libclamav's own ~2 GiB per-object cap. [`scripts/clamav_full_scan.py`](../../scripts/clamav_full_scan.py) scans larger files: disc images file by file (plus the bytes between files), anything else in overlapping raw chunks. Every byte is scanned. |
| `AlertExceedsMax yes` | clamd reports a hit limit as `Heuristics.Limits.Exceeded.*` instead of passing the file silently. Ingest records that file as not fully scanned (PREMIS `partial`). |
| `AlertEncryptedArchive yes` | clamd reports a password-protected archive it cannot open (`Heuristics.Encrypted.*`), and ingest records it as not fully scanned instead of clean. Encrypted documents aren't flagged, because owner-password PDFs are still fully readable. |
| `MaxScanTime 0` | No scan time limit. The 2-minute default also passed unfinished scans as clean. |
| `MaxFiles 0`, `MaxRecursion 100`, byte limits `0` | No caps on archive contents. 100 is clamd's hard maximum nesting depth. |
| `MaxPartitions`, `MaxIconsPE`, `MaxRecHWP3`, `PCRE*MatchLimit` set very high | For these, `0` means literally zero (tested: `PCREMatchLimit 0` disables regex signatures), so they are raised instead. |

[docs/config-contract.md](../../docs/config-contract.md) says which file owns the ingest limits and which owns the daemon caps. Portable submission security is in [docs/portable-submissions.md](../../docs/portable-submissions.md).

After you edit `clamd.conf`, recreate the container:

```bash
docker compose up -d --force-recreate clamav
```

Wait until the container reports healthy before you run ingest:

```bash
docker compose ps clamav
```
