---
phase: quick-260709-ua2
plan: 01
subsystem: transport-protocol
status: complete
tags: [protocol, spec, minimodem, fsk, fdd, arq, chunking, docs]
requires:
  - protocol.md v1 minimodem FSK transport documentation (Layers 1-5, Critical Review, Discrepancies)
provides:
  - "## v1.1 Protocol Revision (Proposed) — an implementable spec for both ends"
affects:
  - protocol.md
tech-stack:
  added: []
  patterns:
    - stop-and-wait ARQ (one message in flight per direction)
    - frequency-division duplex (FDD) for physical echo immunity
    - compress-then-chunk with per-chunk CRC32 and selective retransmit
    - transport-level ACK with retry cap and LRU dedupe
key-files:
  created: []
  modified:
    - protocol.md
decisions:
  - "D1: revive multi-chunk + per-chunk CRC + send-side MAX_FRAME_BYTES=511 assertion (kills the v1 512-byte livelock)"
  - "D2: compress-then-chunk (LZNT1 whole-message -> Base64 -> split), re-activate z flag"
  - "D3: FDD tone bands A 1200/2200 (fe), B 4800/5800 (be); carrier>=baud forces going up not down"
  - "D4: explicit src field ('fe'/'be') on every frame — echo drop + v1.1 version marker"
  - "D5: transport ACK so total message loss is detected, not just CRC failure"
  - "D6: ACK timer + MAX_SEND_ATTEMPTS=5 + RECENT_IDS_LRU_SIZE=32 dedupe + user-facing error surfacing"
  - "FEC / CRC-detection-only explicitly accepted as out of scope for v1.1"
metrics:
  duration: ~14m
  completed: 2026-07-09
  tasks: 3
  files: 1
---

# Phase quick-260709-ua2 Plan 01: v1.1 Protocol Revision (Proposed) Summary

Appended a complete, implementable `## v1.1 Protocol Revision (Proposed)` section to
`protocol.md` — a backward-incompatible framing-layer revision that fixes the v1 livelock,
dead compression, uncapped retransmit, and heuristic echo-suppression flaws via six locked
decisions (D1-D6), with dual-end state machines, worked wire examples, an FDD channel plan,
required C-wrapper API changes, and a staged migration order. Spec-only: no source code touched.

## What Was Built

Three atomic edits to `protocol.md` (the only file changed):

1. **Task 1 (476903d)** — Section skeleton + top-of-file status pointer; motivation
   flaw-to-fix table (each Critical-Review flaw in section (c) mapped to D1-D6, FEC
   explicitly accepted out of scope); v1.1 frame schema table (`src`, re-activated `z`,
   per-chunk `crc`, genuine `ci`/`cc`, plus `ack`/`retx` frame shapes); constants table
   (`MAX_FRAME_BYTES=511`, `CHUNK_INPUT_TARGET=200`, `COMPRESSION_THRESHOLD=100`,
   `ACK_TIMEOUT_MS=3000`, `PER_CHUNK_AIRTIME_MS=4300`, effective multi-chunk ACK-timeout
   formula, `MAX_SEND_ATTEMPTS=5`, `RECENT_IDS_LRU_SIZE=32`, `RECEIVE_BUFFER_SIZE` raise to
   `MM_LINE_MAX_LEN=8192`), with the 120 bytes/sec airtime grounding.

2. **Task 2 (7945bff)** — FDD channel plan table (Direction A 1200/2200 Hz fe, Direction B
   4800/5800 Hz be, ≥2 kHz guard band, carrier>=baud "why up not down" justification,
   physical echo immunity replacing the `st` heuristic); required C-wrapper API additions
   (`minimodem_simple_set_tones` export with negative-on-out-of-band convention, removal of
   the `rx_thread_main` TX-discard gate under FDD with the both-ends precondition, ctypes /
   DllCall binding-signature updates); per-end SEND/RECEIVE state machines (BUILD ->
   SENDING -> AWAIT_ACK -> DONE/FAILED with retry cap and error surfacing; DRAIN -> echo
   guard -> per-chunk CRC/NACK -> buffer -> reassemble -> LRU dedupe re-ACK -> deliver).

3. **Task 3 (20670e3)** — Worked wire examples (single-chunk v1.1 request with `src`,
   transport ACK with airtime note, three-frame `z`-compressed multi-chunk response,
   selective-retransmit NACK `"ci":[1]`, duplicate lost-ACK re-ACK-without-reprocess);
   backward-compatibility/migration notes (`src` as version discriminator, reject
   sans-`src` frames, both-ends-upgrade rule for FDD, dormant-code revival mapping);
   recommended six-step implementation order (livelock fix first, atomic FDD cutover last).

## Verification

All three per-task automated `grep` checks returned PASS. Final self-check:
- Commits 476903d, 7945bff, 20670e3 all present in git log.
- `protocol.md` exists and contains `## v1.1 Protocol Revision (Proposed)`.
- All six locked-decision anchors present (chunking, compress-then-chunk, Full-Duplex,
  src, transport ACK, MAX_SEND_ATTEMPTS).
- `key_links` requirement satisfied: the motivation table cites specific Critical-Review
  flaws (512-byte livelock, compression, retransmit, half-duplex heuristic) per row.
- No verification artifacts (e.g. "Self-Check") leaked into `protocol.md` (grep count 0).
- `git diff --name-only` for staged content showed ONLY `protocol.md` on every commit;
  submodule guard (`python-backend/llm-reporting-pipeline`) ran clean before each commit.

## Deviations from Plan

None — plan executed exactly as written. All three tasks committed atomically, staging only
`protocol.md`. Pre-existing unrelated working-tree changes (`.claude/worktrees/minimodem-migration`,
`quiet`) were left untouched per constraints.

## Known Stubs

None. This is a spec document; no code stubs introduced.

## Notes

- Ran directly on the main repo tree (worktree isolation broken this session, sequential
  fallback sanctioned). Repo was on `main`; not a worktree, so worktree HEAD assertions
  did not apply.
- Git emitted the usual "LF will be replaced by CRLF" advisory on Windows; harmless.
- IDE spell-check flagged domain terms (`LZNT`, `livelock`, `retx`, `resends`) as unknown
  words — all legitimate technical vocabulary, no action needed.
- Docs artifacts (SUMMARY.md, STATE.md) intentionally NOT committed here — the orchestrator
  handles the docs commit.

## Self-Check: PASSED
- protocol.md: FOUND
- Commit 476903d: FOUND
- Commit 7945bff: FOUND
- Commit 20670e3: FOUND
