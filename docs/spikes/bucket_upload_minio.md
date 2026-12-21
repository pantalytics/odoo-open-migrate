# Spike: a backup over 100 MB through the bucket, in a real browser

Question: with `OOM_UPLOAD_S3_*` set, does a backup over 100 MB dropped on the
real upload screen in a real browser go multipart into a real S3 server, land
in the job folder byte for byte, and leave nothing behind in the bucket?

**Answer, measured 2026-12-21: yes.** A 125,835,077-byte backup went up in 16
parts straight from Chromium to MinIO, the job came out `uploaded`, its
`backup.zip` has the same SHA-256 as the file the browser was given, and the
bucket held no object and no unfinished multipart upload afterwards. The same
run with a 1.15 GB backup (138 parts) passed too. Two things MinIO does not do
that Hetzner does (see "Findings"): bucket CORS through the S3 API, and the
abort-incomplete-uploads lifecycle rule.

## What ran

`docs/spikes/bucket_upload_minio.py --minio <binary>`, on one machine, all on
127.0.0.1, made-up credentials, a temp folder removed at the end.

| Piece | Version |
|---|---|
| S3 server | MinIO `RELEASE.2025-04-22T22-12-26Z` (module `v0.0.0-20250422221226-0d7408fc9969`), built with `go install github.com/minio/minio@RELEASE.2025-04-22T22-12-26Z` on Go 1.24.7 (no MinIO image or binary could be pulled here) |
| Python | 3.13.18, the repository's venv (`pip install -e ".[dev]"`) plus `playwright==1.63.0` |
| Browser | Chromium 158.0.8127.88 (Playwright's headless build), `chromium.launch()` with no options |
| odoo-open-file-upload | 0.1.1 (Uppy 6.0.9 as vendored there) |
| odoo-open-migrate | branch `claude/migrate-shared-upload`, commit `4d3b68c` |

Steps, as the script does them:

1. MinIO on a free port with `MINIO_API_CORS_ALLOW_ORIGIN` set to the screen's
   origin. The bucket made with a signed `PUT`, then
   `Bucket.ensure_rules([origin], expire_days=2, abort_days=2)`; it was refused
   (below), so the same lifecycle rule was put on its own and read back.
2. `python -m odoo_open_migrate serve --fake --no-ai --jobs <tmp> --port <free>`
   with `OOM_UPLOAD_S3_ENDPOINT`, `_REGION`, `_BUCKET`, `_ACCESS_KEY`,
   `_SECRET_KEY` and `_PATH_STYLE=true`. The screen is on a different port than
   MinIO, so every request to the bucket is cross-origin and preflighted.
3. A backup zip: `manifest.json` (Community 16.0, demo database), `dump.sql`,
   and a filestore of 4 MiB files of random bytes, stored (no compression).
4. Chromium opens `/`, the file is set on the drop zone's file input
   (`.zone-s3 input[type=file]`), and `/api/jobs` is read every half second
   until the job leaves `uploading`.
5. The checks below, then both servers stopped.

## What came out

| Claim | 120 MiB run | 1100 MiB run |
|---|---|---|
| start-up line says `uploads go through the bucket spike-uploads` | PASS | PASS |
| `/api/health` says `"bucket": true` | PASS | PASS |
| backup size | 125,835,077 bytes | 1,153,484,147 bytes |
| job state after the upload | `uploaded` | `uploaded` |
| SHA-256 given to the browser | `36da94fb19ebd3a0a0c22d755a35b873dc562070907bcbed14e7e42268f1373c` | `3332b2bd11f129e1821d1d27f5e2962c5818f3f235faaee3bacc4d920a563d60` |
| SHA-256 of the job's `backup.zip` | `36da94fb19ebd3a0a0c22d755a35b873dc562070907bcbed14e7e42268f1373c` | `3332b2bd11f129e1821d1d27f5e2962c5818f3f235faaee3bacc4d920a563d60` |
| requests from the browser to MinIO | 16 part PUTs, 2 POSTs (create, complete), no single PUT | 138 part PUTs, 2 POSTs, no single PUT |
| file set to job `uploaded` (upload, copy, read) | 1.0 s | 6.7 s |
| objects in the bucket afterwards | 0 | 0 |
| unfinished multipart uploads afterwards | 0 | 0 |
| browser console errors | none | none |
| whole script | 5.1 s | 16.8 s |

The 120 MiB size was run three times (each with a new random file and its own
SHA-256, all equal on both sides); the table shows the last.

Run again on 2026-12-21 on branch `claude/migrate-shared-upload--fix`, after the
screen started asking `POST /api/uploads/check` before each upload (Uppy's
`autoProceed` off, the upload started once the server says yes): the script
needed no change, 120 MiB, every claim PASS, 3.9 s. The upload only starts
after the check answers, so a passing run is also a check that it was asked.

## Findings

- **MinIO does not implement `PutBucketCors`**: `ensure_rules` stops at its
  first call with `bad_response 501 NotImplemented`. MinIO's CORS is a server
  setting (`MINIO_API_CORS_ALLOW_ORIGIN`), which the script sets to the
  screen's origin. With it, Uppy got the `ETag` of every part and `complete`
  went through. On Hetzner the library's own spike measured `ensure_rules`
  storing the CORS rule; nothing here changes that.
- **MinIO keeps only the expiration half of the lifecycle rule.** It accepts
  `AbortIncompleteMultipartUpload` and leaves it out of what `GET ?lifecycle`
  returns (stored: `<Expiration><Days>2</Days></Expiration>`). So "objects
  expire after 2 days" is measured here and "unfinished uploads are aborted
  after 2 days" is not; the latter rests on the library's Hetzner spike.
- No bug found in the backend or the screen.

## Run it again

```bash
python3 -m venv .venv && .venv/bin/pip install -e ".[dev]" playwright==1.63.0
GOBIN=$PWD/.bin go install github.com/minio/minio@RELEASE.2025-04-22T22-12-26Z
.venv/bin/python docs/spikes/bucket_upload_minio.py --minio .bin/minio [--size-mib 1100]
```

Playwright's Python package must match the Chromium build installed
(`PLAYWRIGHT_BROWSERS_PATH`); here that was 1.63.0. The script exits non-zero
when any claim fails and prints a PASS/FAIL table at the end.
