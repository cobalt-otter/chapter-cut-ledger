# Changelog

## 0.2.0 (2026-12-28)

- Fixed: `comparisons` now reports `start_delta_ms` and `end_delta_ms` for every position present in both lists, including when `title` also differs. Deltas remain `null` only for `missing` and `extra`.
- Added `--json`: writes a fresh `--out` directory as before and then prints only the ledger report JSON to stdout (identical when parsed to `ledger.json`). `--json` may be specified once; write failures still exit 2 with empty stdout.
- Hardened input loading: single `O_NONBLOCK` open, regular-file `fstat` check (rejects directories, FIFOs and devices while allowing symlinks to regular files), and bounded reads (16 MiB per CSV, 32 MiB for probe JSON). CSV data rows are capped at 100,000 per file.
