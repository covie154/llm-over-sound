---
phase: quick-260709-tsm
plan: 01
type: execute
wave: 1
depends_on: []
files_modified:
  - protocol.md
autonomous: true
requirements:
  - DOC-PROTOCOL-MINIMODEM
must_haves:
  truths:
    - "protocol.md exists at the repo root and documents the CURRENT minimodem FSK transport as implemented in code (not the stale ggwave description in CLAUDE.md)"
    - "The doc describes the full wire protocol: FSK layer, newline framing, JSON message schema, the v1 single-frame+CRC path, and the dormant compression/chunking paths"
    - "The doc has a critical review section answering: does it work, why does it work, and what is not good (weaknesses, risks, design flaws)"
    - "Discrepancies between the AHK and Python sides, and between the design spec and the implementation, are explicitly called out"
    - "No source code is modified; protocol.md is the only file created"
  artifacts:
    - path: "protocol.md"
      provides: "Full protocol documentation + critical review of the data-over-minimodem transport"
      contains: "## Critical Review"
  key_links:
    - from: "protocol.md"
      to: "python-backend/lib/chunking.py + AHK/include/chunking.ahk"
      via: "documents the v1 single-frame (ci=0, cc=1) CRC32 wire format from both implementations"
      pattern: "ci.*0.*cc.*1"
---

<objective>
Create `protocol.md` at the repository root that fully documents the CURRENT
data-over-sound protocol (minimodem FSK) as actually implemented in the codebase
on BOTH the AutoHotkey frontend and the Python backend, and includes a critical
review of the protocol.

Purpose: The project migrated its transport from ggwave to minimodem (Phase 7),
but the top-level CLAUDE.md, AHK/CLAUDE.md, and python-backend/CLAUDE.md still
describe the retired ggwave stack, and even the design spec
(`docs/superpowers/specs/2026-06-17-minimodem-transport-design.md`) diverges from
what the code actually does. A single authoritative `protocol.md` is needed that
reflects the real wire behavior and honestly reviews its strengths and flaws.

Output: `protocol.md` (repo root) — documentation only. No source code changes.
</objective>

<execution_context>
@C:/Users/covie/.claude/gsd-core/workflows/execute-plan.md
@C:/Users/covie/.claude/gsd-core/templates/summary.md
</execution_context>

<context>
@.planning/STATE.md
@CLAUDE.md

# Source of truth — the CURRENT protocol lives in code, not in CLAUDE.md.
# Read these to document actual behavior. Do NOT modify any of them.

# Python backend transport + framing + integrity
@python-backend/lib/minimodem.py
@python-backend/lib/chunking.py
@python-backend/lib/compression.py
@python-backend/lib/config.py
@python-backend/backend.py

# AHK frontend transport + framing + integrity
@AHK/include/chunking.ahk
@AHK/include/compression.ahk
@AHK/include/config.ahk
@AHK/main_dll.ahk

# C wrapper (FSK engine + background RX thread + newline line queue)
@minimodem-wrapper/mm_core.c
@minimodem-wrapper/minimodem_simple.c
@minimodem-wrapper/minimodem_simple.h

# Design spec — compare against implementation and call out where they differ.
@docs/superpowers/specs/2026-06-17-minimodem-transport-design.md
</context>

<tasks>

<task type="auto">
  <name>Task 1: Write the protocol documentation (layers + wire format) into protocol.md</name>
  <files>protocol.md</files>
  <action>
Create `protocol.md` at the repository root. Open with a short header noting this
documents the CURRENT minimodem FSK transport (Phase 7 cutover, round-trip
validated 2026-06-25 per STATE.md), and that it SUPERSEDES the ggwave descriptions
still present in the CLAUDE.md files. State that documentation is derived from the
code, and where code and the design spec disagree, the CODE is authoritative.

Document the protocol as a stack of layers, bottom-up, matching the source. For
every claim, ground it in the actual code (cite file + the relevant function or
constant). Cover at minimum:

1. Physical / FSK layer (from `minimodem-wrapper/mm_core.c` `mm_build_config`):
   - 48000 Hz sample rate, mono, 8-N-1 framing (8 data bits, 1 start, 1 stop),
     LSB-first (MM_MSB_FIRST=0), non-inverted (MM_INVERT_START_STOP=0).
   - Baud-derived tone plan: at the default 1200 baud this is the Bell 202 branch
     (baud >= 400): mark = baud/2 + 600 = 1200 Hz, space = mark + baud*5/6 = 2200 Hz,
     band_width = 200 Hz. Note the lower-baud Bell-103 / RTTY branches too.
   - TX leader/trailer = 2 mark bits each (`mm_tx_bytes`); confidence threshold 1.5,
     search limit 2.3; carrier autodetect intentionally skipped (fixed tones).
   - `fsk_plan_new` can fail if a tone falls out of band at high baud — surfaced as
     an init error, not a crash.

2. Wrapper transport + threading (`minimodem-wrapper/minimodem_simple.c`):
   - The 12-function C API (mirrors the old ggwave_simple API; `protocolId` became
     `baud`, `set_protocol` became `set_baud`). List the exports.
   - Background RX thread runs `mm_rx_step` (blocking read) and pushes decoded
     bytes into a mutex-guarded ring, splitting on `\n` into complete lines.
     `receive()` drains ONE line at a time; `process()` is a near no-op.
   - Half-duplex handling: while `is_transmitting` is set the RX thread keeps
     draining the device but DISCARDS bytes (Pitfall 3).
   - Security caps: MM_QUEUE_MAX_LINES=64, MM_LINE_MAX_LEN=8192 (line reset on
     overflow), MM_RX_STEP_BYTES=256, and the bounds-checked copy in
     `minimodem_simple_receive` (len capped to bufferSize-1).
   - Windows uses WinMM + an explicit `mm_winmm_drain` after TX; Linux ALSA/Pulse
     write() blocks to completion. Device enumeration only works on Windows; the
     Linux side returns count 0 / name "default".

3. Language bindings:
   - Python: `lib/minimodem.py` ctypes binding, explicit restype/argtypes on all 12
     functions, RECEIVE_BUFFER_SIZE = 512, `receive()` decodes only the returned
     length.
   - AHK: `DllCall` into `minimodem_simple\...`, `Buffer(512)` receive drain in
     `ProcessAudio` (AHK/include/chunking.ahk), BAUD_RATE global default 1200.

4. Message / framing layer — the v1 ACTIVE path (the real one):
   - Every message is ONE newline-terminated JSON frame with ci=0, cc=1 and a
     `crc` field. Document `build_single_frame` (chunking.py) and `ChunkMessage`
     (chunking.ahk) as the byte-for-byte-matched producers.
   - JSON schema: id (7-char Base62), fn, ct, st, ci, cc, crc. Serialized with
     compact separators on the Python side; newline-delimited framing on both.
   - Integrity: `crc` = CRC32 of the UTF-8 bytes of `ct`. AHK computes it via
     `ntdll!RtlComputeCrc32(0, ...)` (Crc32Str in compression.ahk), Python via
     `zlib.crc32` (crc32_str in compression.py); canonical vector
     crc32("123456789") == 0xCBF43926. Compared numerically on receive.
   - Receive path: FSK carrier-acquisition garbage can wrap the JSON line, so both
     sides recover the object rather than doing a naive json.loads — Python
     `extract_json_frame` scans each `{` with raw_decode; AHK scans brace pairs.
     CRC is the real integrity gate; a wrongly-extracted or corrupt frame fails CRC.
   - CRC mismatch handling (medico-legal rule): discard, request a FULL-message
     retransmit ({id, fn:"retx", ci:[0]}), NEVER surface a partial/corrupt report.
     Document `_request_full_retransmit`/`handle_retransmission_request` (Python) and
     `SendRetransmissionRequest`/`HandleRetransmissionRequest` (AHK), plus
     `last_sent_chunks`/`lastSentChunks` resend buffers.
   - Echo/self-loop suppression: both ends drop frames lacking `st` (requests carry
     `fn` and no `st`; responses always carry `st`) to avoid reprocessing their own
     traffic across the cross-coupled interfaces.

5. Timing: AHK 10 ms ProcessAudio cadence; Python POLL_SLEEP = 0.01 between empty
   receive polls; both spin on `is_transmitting` with 50 ms sleeps after send.

6. Dormant / retained-for-v2 paths — document that they exist but are NOT on the
   active path: LZNT1 compression + Base64/Base62 encoding (compression.py /
   compression.ahk), multi-chunk split/reassemble (`chunk_message` dead code,
   `ChunkMessageSplit`, `ReassembleChunks`), and the constants that only serve them
   (MODEM_PAYLOAD_LIMIT=140, CHUNK_DATA_SIZE=70, INTER_CHUNK_DELAY,
   CHUNK_REASSEMBLY_TIMEOUT, MAX_ACCEPT_CT_LEN=65536). Make clear the active v1 path
   sends plaintext (uncompressed) JSON.

Write in clear Markdown with section headers, and include at least one worked
example of an actual v1 frame's JSON shape. Prose only — do not paste large code
blocks; cite file + function/constant names instead. Do NOT edit any source file.
  </action>
  <verify>
    <automated>test -f protocol.md && grep -q "8-N-1" protocol.md && grep -q "ci=0" protocol.md && grep -q "1200" protocol.md && grep -q "RtlComputeCrc32" protocol.md && grep -q "retx" protocol.md</automated>
  </verify>
  <done>
protocol.md exists at repo root and documents the FSK layer, wrapper/threading,
both language bindings, the v1 single-frame+CRC wire format, timing, and the
dormant compression/chunking paths — each grounded in the actual code. No source
files modified.
  </done>
</task>

<task type="auto">
  <name>Task 2: Append the Critical Review and discrepancy callouts to protocol.md</name>
  <files>protocol.md</files>
  <action>
Append a `## Critical Review` section to `protocol.md` that answers the three
required questions plainly and honestly.

(a) DOES IT WORK? — Yes, for its current scope: STATE.md records a validated
round trip (wired UCA202, 1200 baud, RECV_OK both ends, 2026-06-25). Note the
Phase-7 follow-ups still outstanding (induced-corruption/baud-sweep tests not yet
run; ggwave DLLs not yet retired; compression not yet re-enabled).

(b) WHY DOES IT WORK? — Explain the design choices that make it reliable at small
scale: fixed known FSK tones (no autodetect ambiguity), 8-N-1 self-synchronizing
byte framing, a background RX thread bridging minimodem's blocking read to the
frontend's non-blocking poll, newline line-framing, half-duplex TX-discard to stop
self-reception, garbage-tolerant JSON extraction, and a message-level CRC32 that is
the single integrity gate with full-message retransmit on mismatch — latency-first
(one transmission, no per-chunk preamble).

(c) WHAT IS NOT GOOD? — List weaknesses, risks, and design flaws. Ground each in
code. Include at least:
   - The 512-byte receive ceiling vs. no send-side size limit. Both `receive`
     drains are 512 bytes (C `bufferSize-1` truncation, Python RECEIVE_BUFFER_SIZE,
     AHK Buffer(512)), but the v1 path never chunks and never compresses, so any
     payload whose framed JSON exceeds ~511 bytes is silently truncated on receive
     → CRC fails → full retransmit → the SAME oversized frame is resent → livelock.
     Formatted radiology reports will routinely exceed this. This is the single most
     serious flaw. (The design spec claims "no size cap"; the code has a hard 512 cap.)
   - Compression is dead on the active path: v1 sends plaintext JSON `ct`, so the
     effective usable payload is even smaller than the raw report length, worsening
     the ceiling above. The design spec's data-flow step 2 ("LZNT1 compress → Base62
     → single frame") does NOT match the code (crc is over the raw `ct`).
   - Retransmit has no attempt cap / backoff: a persistently corrupt or oversized
     frame retransmits indefinitely; no dead-letter or user-facing failure.
   - Half-duplex + cross-talk: correctness relies on the `st`-presence heuristic to
     suppress echoes; any future response-shaped request would defeat it.
   - No FEC (Reed-Solomon/fountain) — a single bit error forces a whole-message
     round trip; on the acoustic rig this can dominate latency.
   - CRC32 is an error-detection code, not error-correction and not
     authentication; fine for a private cable, but it is the ONLY integrity
     mechanism.
   - Linux device selection: enumeration returns 0/"default"; open_stream formats
     the deviceId as "%d" so a -1 "default" sentinel becomes the literal device
     name "-1" (the plughw:-1,0 bug noted in STATE.md) — the Pi must pass explicit
     -i/-o indices.
   - GPLv3: the wrapper is GPLv3 (ggwave was MIT); relevant before any distribution.
   - Breaking CLI change: `-p/--protocol` was removed for `--baud`; any Pi service
     unit still invoking -p fails to start (cannot be verified from the repo).
   - Baud is a manual link parameter with no negotiation — a mismatch produces
     silent garbage, not a clear error.

Then add a `## Discrepancies` section (a table is fine) that explicitly lists where
documentation/spec and implementation diverge, so a reader is not misled:
   - CLAUDE.md / AHK/CLAUDE.md / python-backend/CLAUDE.md still describe ggwave +
     PyAudio + active LZNT1 chunking; the code uses minimodem FSK, single-frame,
     uncompressed.
   - Design spec says active compression + no size cap; code sends uncompressed and
     caps receive at 512 bytes.
   - Log file names: Python `backend_log.txt`; AHK `minimodem_log.txt` (config.ahk);
     CLAUDE.md still says `ggwave_log.txt`.
   - `INTER_CHUNK_DELAY` units differ across sides (Python 0.5 s vs AHK 200 ms) —
     harmless only because the path is dormant.
   - "~140 byte per transmission limit" from CLAUDE.md/spec is not the real limit
     on the v1 path (no send cap; 512-byte receive cap instead).

Keep it prose + tables, grounded in specific files/functions. Do NOT edit any
source file, and do NOT touch python-backend/llm-reporting-pipeline.
  </action>
  <verify>
    <automated>grep -q "## Critical Review" protocol.md && grep -q "## Discrepancies" protocol.md && grep -q "512" protocol.md && grep -qi "does it work" protocol.md && grep -q "2026-06-25" protocol.md</automated>
  </verify>
  <done>
protocol.md contains a Critical Review answering does-it-work / why / what-is-not-good
(with the 512-byte ceiling, dead compression, and no-FEC flaws grounded in code) and
a Discrepancies section listing spec/CLAUDE.md-vs-implementation divergences. No
source files modified.
  </done>
</task>

</tasks>

<verification>
- `protocol.md` exists at the repo root.
- It documents FSK params, wrapper threading, both bindings, the v1 single-frame+CRC
  wire format, timing, and dormant compression/chunking — all grounded in code.
- It contains a Critical Review (does it work / why / what is not good) and a
  Discrepancies section.
- `git status` shows only `protocol.md` added; no source files (and nothing under
  `python-backend/llm-reporting-pipeline`) modified.
</verification>

<success_criteria>
A reader unfamiliar with the codebase can, from protocol.md alone, understand how a
message actually travels AHK <-> Pi today (FSK tones, 8-N-1, newline JSON frames,
ci=0/cc=1, CRC32 gate, full-message retransmit), knows which advertised features
(compression, chunking, 140-byte limit) are actually dormant, and has an honest
account of the protocol's strengths and its real flaws — chiefly the 512-byte
receive ceiling against uncompressed un-chunked sends.
</success_criteria>

<output>
Create `.planning/quick/260709-tsm-document-the-data-over-minimodem-protoco/260709-tsm-SUMMARY.md` when done.
</output>
