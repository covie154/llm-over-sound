---
phase: quick-260709-tsm
plan: 01
subsystem: docs
status: complete
tags: [documentation, transport, minimodem, fsk, protocol]
requires: []
provides:
  - protocol.md (repo root) — authoritative minimodem FSK transport documentation + critical review
affects:
  - protocol.md
tech-stack:
  added: []
  patterns:
    - "Code-authoritative documentation: where spec/CLAUDE.md and code disagree, code wins"
key-files:
  created:
    - protocol.md
  modified: []
decisions:
  - "Documented CURRENT minimodem FSK transport from code (not stale ggwave CLAUDE.md)"
  - "Flagged the 512-byte receive ceiling vs uncompressed un-chunked sends as the single most serious design flaw (livelock risk)"
  - "Recorded spec-vs-implementation and AHK-vs-Python discrepancies in a table"
metrics:
  duration: ~4min
  completed: 2026-07-09
  tasks: 2
  files: 1
---

# Quick Task 260709-tsm: Document the data-over-minimodem protocol — Summary

Created `protocol.md` at the repository root documenting the CURRENT minimodem FSK
transport as actually implemented on both the AHK frontend and the Python backend, plus a
critical review and a spec/implementation discrepancy table. Documentation-only task; no
source code modified.

## What was done

**Task 1 — Protocol documentation (layers + wire format)** — commit `d402083`
- Documented the transport bottom-up as five layers, each grounded in a specific
  file + function/constant:
  1. Physical/FSK layer (`mm_core.c` `mm_build_config`): 48 kHz mono, 8-N-1, LSB-first,
     non-inverted; Bell 202 tone plan at 1200 baud (mark 1200 Hz / space 2200 Hz /
     bw 200 Hz), plus Bell 103 / RTTY branches; 2-bit leader/trailer; fixed-tone (no
     autodetect); `fsk_plan_new` failure surfaced as init error.
  2. Wrapper transport + threading (`minimodem_simple.c`): the 12-function C API,
     background RX thread + newline line-splitting, half-duplex TX-discard, Security V5
     caps (64 lines / 8192 line-len / 256 step / bounds-checked receive), Windows WinMM
     drain vs Linux blocking write, Linux enumeration returning 0/"default".
  3. Language bindings: Python ctypes (explicit restype/argtypes, 512-byte receive) and
     AHK DllCall (`Buffer(512)`, `BAUD_RATE` 1200, 10 ms ProcessAudio timer).
  4. Message/framing v1 ACTIVE path: single newline-framed JSON frame (ci=0, cc=1) +
     `crc`; schema table; CRC32 over UTF-8 of `ct` (RtlComputeCrc32 / zlib.crc32,
     vector 0xCBF43926); garbage-tolerant JSON extraction; full-message retransmit on CRC
     mismatch; `st`-presence echo suppression; a worked example frame.
  5. Timing (AHK 10 ms, Python POLL_SLEEP 0.01, 50 ms TX spins).
  - Documented the dormant/retained-for-v2 paths (LZNT1 + Base64, multi-chunk
    split/reassemble, and the constants that only serve them) and made clear the v1 path
    sends plaintext JSON.

**Task 2 — Critical Review + Discrepancies** — commit `acafef9`
- `## Critical Review` answering: does it work (yes, happy path validated 2026-06-25;
  follow-ups outstanding), why it works (fixed tones, 8-N-1, RX thread bridge, newline
  framing, TX-discard, garbage-tolerant extraction, single CRC32 gate, latency-first),
  and what is not good (the 512-byte receive ceiling vs. uncompressed un-chunked sends →
  truncation → livelock as the top flaw; dead compression; no retransmit cap; heuristic
  echo suppression; no FEC; CRC32 detection-only; Linux `plughw:-1,0` device bug; GPLv3;
  `-p`→`--baud` breaking change; un-negotiated baud).
- `## Discrepancies` table listing ggwave-vs-minimodem, spec compression/size-cap
  divergences, the ~140-byte myth, log file names, INTER_CHUNK_DELAY unit mismatch,
  4-vs-5-stage pipeline, and the CLI flag change.

## Deviations from Plan

None — plan executed exactly as written.

## Verification

- Task 1 automated check passed: `protocol.md` exists and contains `8-N-1`, `ci=0`,
  `1200`, `RtlComputeCrc32`, `retx`.
- Task 2 automated check passed: contains `## Critical Review`, `## Discrepancies`, `512`,
  `does it work` (case-insensitive), `2026-06-25`.
- Key-link pattern `ci.*0.*cc.*1` present.
- `git diff d3e71302..HEAD --name-only` shows **only `protocol.md`**; no source files and
  nothing under `python-backend/llm-reporting-pipeline` (submodule pointer untouched).
- Submodule commit guard ran clean before both commits.

## Commits

- `d402083` docs(quick-260709-tsm): document minimodem FSK protocol layers + v1 wire format
- `acafef9` docs(quick-260709-tsm): add Critical Review + Discrepancies to protocol.md

## Self-Check: PASSED

- `protocol.md` — FOUND (tracked in git)
- Commit `d402083` — FOUND
- Commit `acafef9` — FOUND
