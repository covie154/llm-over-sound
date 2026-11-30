# Data-over-Sound Protocol — minimodem FSK Transport

> **Active implementation:** [Minimodem v1.1](documentation/minimodem-v1.1-spec.md).
> The sections below record v1 and the original July proposal. The hardware
> result below applies to v1. The v1.1 hardware release gate is pending.
>
> **v1 status:** Phase 7 cutover. Round-trip validated 2026-06-25 on a wired
> UCA202 interface at 1200 baud, `RECV_OK` at both ends (see `.planning/STATE.md`).
>
> **This document SUPERSEDES the ggwave descriptions still present in the
> `CLAUDE.md` files** (top-level, `AHK/CLAUDE.md`, `python-backend/CLAUDE.md`). Those
> files describe the retired ggwave + PyAudio + active-LZNT1-chunking stack; the code
> no longer works that way.
>
> **Source of truth:** this documentation is derived from the code. Where the code and
> the design spec (`docs/superpowers/specs/2026-06-17-minimodem-transport-design.md`)
> disagree, **the code is authoritative** and the divergence is called out in the
> [Discrepancies](#discrepancies) section.
>
> **Proposed successor:** a backward-incompatible **v1.1** revision — fixing the livelock,
> compression, retransmit-cap, and echo-suppression flaws found in the Critical Review — is
> specified at the end of this document under
> [v1.1 Protocol Revision (Proposed)](#v11-protocol-revision-proposed). It is a design on
> paper only and is **not yet implemented**; the v1 path above remains the current code.

The transport moves JSON messages between the AutoHotkey (AHK) Windows frontend and the
Python backend (Raspberry Pi / Linux SBC) as **audio frequency-shift keying (FSK)** over
a direct USB-audio cable. The audio pipe is the sole IPC channel; there is no shared
filesystem or network link between the two machines. Both ends load the **same C wrapper
source** (`minimodem-wrapper/`) — as `minimodem_simple.dll` on Windows (WinMM backend)
and `libminimodem_simple.so` / `minimodem_simple.so` on Linux (ALSA/Pulse backend).

The protocol is described bottom-up as a stack of layers. Every claim is grounded in a
specific file + function or constant.

---

## Layer 1 — Physical / FSK layer

Implemented by the vendored minimodem DSP driven from `minimodem-wrapper/mm_core.c`
(`mm_build_config`, `mm_tx_bytes`, `mm_rx_step`).

**Stream format** (`mm_build_config`, `open_stream` in `minimodem_simple.c`):
- **48000 Hz** sample rate (default; `mm_build_config` forces 48000 when `sample_rate == 0`).
- **Mono** — minimodem requires a single channel (`open_stream` passes `1`).
- Float samples (`SA_SAMPLE_FORMAT_FLOAT`) — the FFT demod needs float; TX uses float too.

**Byte framing — 8-N-1** (`mm_build_config`):
- 8 data bits (`bfsk_n_data_bits = 8`), 1 start bit (`bfsk_nstartbits = 1`),
  1 stop bit (`bfsk_nstopbits = 1.0`).
- **LSB-first** — `MM_MSB_FIRST = 0`; `mm_fsk_transmit_frame` shifts `bits >> i`, and
  `mm_rx_step` does not bit-reverse.
- **Non-inverted** — `MM_INVERT_START_STOP = 0`: start bit = space tone, stop bit = mark
  tone. No sync bytes, no parity.
- Total frame = 10 bits/byte, so throughput ≈ baud ÷ 10 bytes/sec.

**Tone plan — baud-derived** (`mm_build_config`, minimodem.c:900-934 branch):
At the default **1200 baud** the code takes the `bfsk_data_rate >= 400` (Bell 202) branch:
- `mark = baud/2 + 600` = **1200 Hz**
- `space = mark + baud*5/6` = **2200 Hz** (`autodetect_shift = -(baud*5/6)`, `space = mark - shift`)
- `band_width = 200 Hz` (clamped to ≤ baud).

Other branches exist and are used at lower baud:
- `100 ≤ baud < 400` → **Bell 103**: mark 1270 Hz, space 1070 Hz, band_width 50 Hz.
- `baud < 100` → RTTY-ish: mark 1585 Hz, space 1415 Hz, band_width 10 Hz.

**TX leader/trailer** (`mm_tx_bytes`): 2 mark bits are emitted before the data bytes
(`tx_leader_bits_len = 2`) and 2 after (`tx_trailer_bits_len = 2`, replacing minimodem's
SIGALRM flush). `simpleaudio_tone_reset()` is called first for phase continuity.

**RX confidence** (`mm_build_config`): `fsk_confidence_threshold = 1.5`,
`fsk_confidence_search_limit = 2.3`. Carrier autodetect (minimodem.c:1179-1220) is
**intentionally skipped** — the tones are fixed and known from baud, so there is no
autodetect ambiguity. `mm_rx_step` drops a frame to zero confidence when its amplitude
falls below 25% of the tracked amplitude, and abandons the carrier after
`MM_FSK_MAX_NOCONFIDENCE_BITS = 20` low-confidence bits.

**Init failure, not crash** (`mm_build_config`): `fsk_plan_new` can fail if a tone falls
out of band at high baud; this is surfaced as a negative init return with a descriptive
`ctx->error` ("tone likely out of band; lower baud or override tones"), never a crash.
A per-frame bit budget > 64 bits is likewise a hard config error.

---

## Layer 2 — Wrapper transport + threading

Implemented by `minimodem-wrapper/minimodem_simple.c`. This wrapper mirrors the retired
`ggwave_simple` API exactly so the AHK `DllCall` model and the Python `ctypes` binding
stay symmetric; the only API change is `protocolId` → `baud` and `set_protocol` →
`set_baud`.

**The 12-function C API** (`minimodem_simple.h`):

| Function | Purpose |
|---|---|
| `minimodem_simple_init(playbackDeviceId, captureDeviceId, baud)` | Build FSK config from baud, open both streams, start RX thread. |
| `minimodem_simple_get_playback_device_count()` | Count playback devices (Windows only; 0 on Linux). |
| `minimodem_simple_get_capture_device_count()` | Count capture devices (Windows only; 0 on Linux). |
| `minimodem_simple_get_playback_device_name(deviceId)` | Device name (Windows) / `"default"` (Linux). |
| `minimodem_simple_get_capture_device_name(deviceId)` | Device name (Windows) / `"default"` (Linux). |
| `minimodem_simple_send(message, volume)` | FSK-modulate a NUL-terminated string to playback. |
| `minimodem_simple_is_transmitting()` | 1 while a TX is in flight, else 0. |
| `minimodem_simple_process()` | Near no-op (RX thread does the demod); kept for API compat. |
| `minimodem_simple_receive(buffer, bufferSize)` | Drain ONE complete line; returns length or 0. |
| `minimodem_simple_set_baud(baud)` | Rebuild the FSK plan for a new baud (replaces set_protocol). |
| `minimodem_simple_cleanup()` | Stop RX thread, close streams, free buffers. |
| `minimodem_simple_get_error()` | Last error string. |

**Background RX thread** (`rx_thread_main`): a dedicated pthread loops
`mm_rx_step` (which BLOCKS inside `simpleaudio_read` until samples arrive), pulling up to
`MM_RX_STEP_BYTES = 256` decoded bytes per pass. Decoded bytes are fed to
`feed_decoded_bytes_locked`, which accumulates them and **splits on `\n`** into complete
lines pushed onto a mutex-guarded ring. This bridges minimodem's blocking read to the
frontend's non-blocking 10 ms poll. `receive()` drains **exactly one line at a time**
(newline already stripped); `process()` is a near no-op kept only for API symmetry with
the old ggwave `_process` (which pumped SDL).

**Half-duplex handling** (`rx_thread_main`, Pitfall 3): while `g.is_transmitting` is set,
the RX thread keeps calling `mm_rx_step` to keep the device buffer drained but
**DISCARDS** the decoded bytes — so an end never receives its own transmission. On
Windows, `minimodem_simple_send` calls `mm_winmm_drain` after modulation and only then
clears `is_transmitting`, so the discard window covers the full playout. On Linux the
ALSA/Pulse `write()` blocks to completion, so no explicit drain is needed.

**Security caps** (Security V5): `MM_QUEUE_MAX_LINES = 64` (oldest line dropped on
overflow, in `queue_push_line_locked`), `MM_LINE_MAX_LEN = 8192` (the accumulator resets
if a line grows this long without a `\n`, in `feed_decoded_bytes_locked`),
`MM_RX_STEP_BYTES = 256`, and `mm_rx_step`'s decode is bounded by the caller's
`out_size`. `minimodem_simple_receive` performs a bounds-checked copy: `len` is capped to
`bufferSize - 1` and the buffer is always NUL-terminated. **One mutex guards ALL queue
access** on both producer (RX thread) and consumer (`receive`) sides (Pitfall 7).

**Platform differences:**
- **Windows:** WinMM backend + explicit `mm_winmm_drain` after TX. Device enumeration
  works (`mm_playback_device_count` / `mm_capture_device_count` / `..._name`).
- **Linux:** ALSA/Pulse `write()` blocks to completion. Device enumeration is NOT
  index-addressable the same way, so the count functions return **0** and the name
  functions return **`"default"`** — the Pi selects the default device (or explicit
  `-i`/`-o` indices).

`open_stream` formats the device id with `snprintf(devbuf, ..., "%d", deviceId)` and opens
via `SA_BACKEND_SYSDEFAULT`.

**set_baud** safely pauses the RX thread (`rx_run = 0` + `pthread_join`), stashes the open
streams, frees + rebuilds the FSK plan/sample buffer via `mm_build_config`, reattaches the
streams, clears the partial-line accumulator, and restarts the RX thread. Both ends must
use the same baud; this changes only the local end.

---

## Layer 3 — Language bindings

**Python** (`python-backend/lib/minimodem.py`): a `ctypes` binding that sets **explicit
`restype`/`argtypes` on all 12 exports** (`_bind_signatures`) — an implicit signature can
corrupt memory across the FFI boundary, so none is left to ctypes' int default. The
library is resolved by searching for both `libminimodem_simple.so` and
`minimodem_simple.so` (the wrapper's CMake `PREFIX ""` emits the latter), then falling
back to the dynamic loader. `receive()` passes a sized `create_string_buffer` of
`RECEIVE_BUFFER_SIZE = 512` bytes and decodes only the returned length (bounds respected),
returning the decoded JSON line or `None` when nothing is queued. `init` defaults are
`playback=-1, capture=-1, baud=1200`.

**AHK** (`AHK/main_dll.ahk`, `AHK/include/chunking.ahk`, `AHK/include/config.ahk`): calls
`DllCall("minimodem_simple\minimodem_simple_*")`. `main_dll.ahk` passes the `BAUD_RATE`
global (default **1200**, in `config.ahk`) to `minimodem_simple_init`. `ProcessAudio`
(chunking.ahk) drains received lines into a `Buffer(512, 0)` via
`minimodem_simple_receive` with a 512-byte size argument. `SetTimer(ProcessAudio, 10)`
runs the receive poll every 10 ms.

---

## Layer 4 — Message / framing layer (the v1 ACTIVE path)

This is the real, exercised path. Every message is **ONE newline-terminated JSON frame**
with `ci=0`, `cc=1`, and a `crc` field.

**Producers** (byte-for-byte matched):
- Python: `build_single_frame` in `chunking.py` (called by `chunk_message`, which returns
  a single-element list).
- AHK: `ChunkMessage` in `chunking.ahk`.

Both copy all caller-supplied fields, force `ci=0`/`cc=1`, drop the legacy `z` flag,
attach `crc = crc32_str(ct)` / `Crc32Str(ct)`, serialize to JSON, and append a `\n`. The
Python side serializes with compact separators `(",", ":")`. The trailing newline is the
frame delimiter the wrapper splits on.

**JSON schema:**

| Key | Type | Meaning |
|---|---|---|
| `id` | string (7-char Base62) | Unique message id; echoed in the response. |
| `fn` | string | Function/command name (e.g. `"retx"`); requests carry `fn`, no `st`. |
| `ct` | string | Content (the payload text — plaintext on the v1 path). |
| `st` | string | Status (`"S"` success, `"E"` error); responses always carry `st`. |
| `ci` | int | Chunk index — always `0` on v1. |
| `cc` | int | Chunk count — always `1` on v1. |
| `crc` | int (JSON number) | CRC32 of the UTF-8 bytes of `ct`. |

**Worked example of a v1 frame** (as serialized on the wire, one line + trailing `\n`):

```
{"id":"Ab3D9xQ","fn":"format","ct":"CT abdomen, appendicitis","st":"","ci":0,"cc":1,"crc":2620177396}
```

The response mirrors the `id` and carries `"st":"S"` with the formatted report in `ct`.

**Integrity — CRC32** (`compression.py` `crc32_str`, `compression.ahk` `Crc32Str`):
`crc` = standard reflected CRC-32 (polynomial `0xEDB88320`, init `0xFFFFFFFF`,
xorout `0xFFFFFFFF`) over the **UTF-8 bytes of `ct`**. AHK computes it via
`ntdll!RtlComputeCrc32(0, data, len)`; Python via `zlib.crc32`. Both are pinned against
the canonical vector `crc32("123456789") == 0xCBF43926`. The received `crc` travels as a
JSON number and is compared **numerically** (`(receivedCrc + 0) != expectedCrc` in AHK;
`int(received_crc) == expected_crc` in Python). CRC is the single real integrity gate.

**Receive path — garbage-tolerant JSON extraction:** FSK carrier acquisition can prepend
a few spurious bytes, and noise between frames can trigger a brief spurious carrier lock,
so the newline-delimited line can be wrapped in junk (observed: `\x..{+...&{"cc":1,...}`).
A naive `json.loads` — or a naive "first `{` to last `}`" slice — fails. Both sides
instead **scan every `{`** and parse one object from there:
- Python `extract_json_frame` (chunking.py) uses `JSONDecoder.raw_decode` at each `{`,
  returning the first that yields a dict (raw_decode also stops at the object's end, so
  trailing garbage is ignored).
- AHK `ProcessAudio` (chunking.ahk) scans each `{` up to the last `}` and takes the first
  substring that `Jxon_Load` parses.

A wrongly-extracted or genuinely corrupt frame then fails the CRC check and is rejected —
never silently accepted. Pure noise with no parseable object is skipped quietly (no parse
error logged).

**CRC-mismatch handling (medico-legal rule):** on mismatch, discard the content, request
a **FULL-message retransmit**, and NEVER surface a partial/corrupt report:
- Python: `handle_received_chunk` (cc==1 branch) calls `_request_full_retransmit`, which
  sends `{"id":..., "fn":"retx", "ci":[0]}\n`.
- AHK: the cc==1 branch calls `SendRetransmissionRequest(msgID, [0])`, emitting the same
  shape.

The peer honors it from its resend buffer: `handle_retransmission_request` /
`HandleRetransmissionRequest` resends the stored frame from `last_sent_chunks` /
`lastSentChunks` (keyed by message id; the v1 path stores exactly one frame per id, at
index 0, so `ci=[0]` resends the whole message).

**Echo / self-loop suppression:** the two audio interfaces are cross-coupled, so an end
can hear its own traffic. Both ends **drop frames lacking `st`**: requests carry `fn` and
no `st`, responses always carry `st`. The frontend only consumes responses; the backend
only processes requests. Without this guard the backend would reprocess its own output in
a runaway feedback loop (`backend.py`: `if "st" in chunk_dict: ... continue`; chunking.ahk:
`if (!chunkDict.Has("st")) { ... return }`). Retransmit (`fn == "retx"`) frames are
dispatched before the `st` check.

---

## Layer 5 — Timing

- **AHK:** `SetTimer(ProcessAudio, 10)` — the receive poll runs every 10 ms.
- **Python:** `POLL_SLEEP = 0.01` (backend.py) between empty `receive()` polls to avoid
  busy-spinning the Pi CPU — mirrors the AHK 10 ms cadence.
- Both ends spin on `is_transmitting()` with **50 ms** sleeps after a send before
  continuing (send_chunks / SendChunkedMessage / retx paths).

---

## Dormant / retained-for-v2 paths

These exist in the codebase but are **NOT on the active path**. The active v1 path sends
**plaintext (uncompressed) JSON**.

**Compression + encoding** (`compression.py`, `compression.ahk`): LZNT1 compression
(`lznt1_compress`/`lznt1_decompress`; AHK via `ntdll!RtlCompressBuffer` /
`RtlDecompressBuffer`, `COMPRESSION_ENGINE = 2`) plus Base64 encoding (AHK via
`Crypt32!CryptBinaryToStringW`). The v1 producers never call these; `crc` is computed over
the raw `ct`.

**Multi-chunk split/reassemble:** `chunk_message`'s post-`return` body (dead code in
chunking.py), `ChunkMessageSplit` and `ReassembleChunks` (chunking.ahk), the
`cc==0`/`cc>1` branches of `handle_received_chunk`/`ProcessAudio`, `chunk_receive_buffer`,
and `check_chunk_timeouts` / `CheckChunkTimeouts`.

**Constants that only serve the dormant paths:** `MODEM_PAYLOAD_LIMIT = 140`,
`CHUNK_DATA_SIZE = 70`, `INTER_CHUNK_DELAY` (Python 0.5 s / AHK 200 ms),
`CHUNK_REASSEMBLY_TIMEOUT` (Python 30 s / AHK 30000 ms), `COMPRESSION_THRESHOLD = 100`,
and `MAX_ACCEPT_CT_LEN = 65536` (the last is checked on the v1 receive path as an upper
bound before CRC).

---

## Critical Review

### (a) Does it work?

**Yes, for its current scope.** `.planning/STATE.md` records a validated end-to-end round
trip: wired UCA202 interface, 1200 baud, `RECV_OK` at both ends, 2026-06-25. A message
travels AHK → Pi and the formatted response returns intact. The DLL-loopback and
cross-machine paths exercise the full stack (FSK modulation, background RX thread,
newline framing, garbage-tolerant JSON extraction, CRC32 gate).

The caveat is that "works" here means the **happy path** works. Phase-7 follow-ups remain
outstanding (per STATE.md), and they matter for a real-world claim of robustness:
- The induced-corruption / CRC-retransmit test and the baud sweep (1200/4800/9600) have
  **not yet been run** — corruption handling and higher-baud viability are asserted from
  code, not measured.
- The retired ggwave DLLs (`AHK/ggwave_simple.dll`, `AHK/SDL2.dll`) have not yet been
  removed.
- Compression has not been re-enabled, so the effective payload budget is worse than the
  design intended (see below).

### (b) Why does it work?

The design is deliberately simple, and each choice removes a class of failure:

- **Fixed, known FSK tones** (`mm_build_config`, autodetect skipped): no tone-negotiation
  ambiguity — both ends compute the same mark/space from baud.
- **8-N-1 self-synchronizing byte framing** (`mm_core.c`): each byte re-synchronizes on
  its start bit, so a glitch corrupts at most a byte or two, not the whole stream.
- **Background RX thread bridging models** (`rx_thread_main`): minimodem's blocking read
  is decoupled from the frontend's non-blocking 10 ms poll, so neither side stalls.
- **Newline line-framing** (`feed_decoded_bytes_locked`): a trivial, unambiguous frame
  delimiter over a raw byte stream.
- **Half-duplex TX-discard** (`is_transmitting` gate): prevents an end from receiving its
  own transmission across the cross-coupled cable.
- **Garbage-tolerant JSON extraction** (`extract_json_frame` / the AHK brace scan):
  tolerates FSK carrier-ramp junk without a false parse error.
- **A single message-level CRC32 gate with full-message retransmit** (`crc32_str` /
  `Crc32Str`): one integrity check decides accept-or-resend. This is **latency-first** —
  one transmission with no per-chunk preamble — which suits seconds-scale transfers where
  round-trip latency dominates.

### (c) What is not good?

Weaknesses, risks, and design flaws, each grounded in code:

- **The 512-byte receive ceiling vs. no send-side size limit — the single most serious
  flaw.** Every receive drain is 512 bytes: the C copy truncates to `bufferSize - 1`
  (`minimodem_simple_receive`), Python uses `RECEIVE_BUFFER_SIZE = 512`, AHK uses
  `Buffer(512, 0)` with a 512 size argument. But the v1 path **never chunks and never
  compresses**, and `build_single_frame` / `ChunkMessage` impose **no send-side size
  cap**. Any message whose framed JSON exceeds ~511 bytes is silently truncated on
  receive → CRC fails → full retransmit is requested → the peer resends **the same
  oversized frame** from `last_sent_chunks` → truncated again → **livelock**. Formatted
  radiology reports will routinely exceed 511 bytes, so this is not a corner case. (The
  design spec claims "no size cap"; the code has a hard 512-byte receive cap.)
- **Compression is dead on the active path.** v1 sends plaintext JSON `ct`
  (`build_single_frame` does not call `lznt1_compress`; `crc` is over the raw `ct`), so
  the usable payload before hitting the 512-byte ceiling is even smaller than a compressed
  report would be — directly worsening the flaw above. The design spec's data-flow step 2
  ("LZNT1 compress → Base62 → single frame") does **not** match the code.
- **Retransmit has no attempt cap or backoff.** `_request_full_retransmit` /
  `SendRetransmissionRequest` and their handlers resend unconditionally; a persistently
  corrupt or oversized frame retransmits indefinitely with no dead-letter path and no
  user-facing failure. Combined with the ceiling above, this is what turns truncation into
  a livelock rather than a clean error.
- **Half-duplex correctness leans on a heuristic.** Echo suppression relies entirely on
  the `st`-presence rule (requests have `fn`/no `st`; responses have `st`). Any future
  response-shaped request (or request-shaped response) would defeat it and reopen the
  feedback-loop bug the guard was added to fix.
- **No forward error correction.** There is no Reed-Solomon or fountain coding; a single
  bit error that survives 8-N-1 framing fails the whole-message CRC and forces a complete
  retransmit round trip. On the acoustic rig this round trip can dominate latency.
- **CRC32 is detection only.** It is not error-correction and not authentication —
  adequate for a private point-to-point cable, but it is the **only** integrity mechanism
  on the wire.
- **Linux device selection is fragile.** Enumeration returns `0` / `"default"`
  (`minimodem_simple.c`), and `open_stream` formats the id as `"%d"`, so a `-1` "default"
  sentinel becomes the literal device string `"-1"` (the `plughw:-1,0` bug noted in
  STATE.md). The Pi must pass explicit `-i`/`-o` indices rather than relying on `-1`.
- **License change to GPLv3.** The wrapper is derived from minimodem (GPLv3); ggwave was
  MIT. A DLL/.so built from this source is GPLv3 and loads into the AHK/Python process —
  relevant before any distribution.
- **Breaking CLI change.** `backend.py` removed `-p/--protocol` in favor of `--baud`; any
  Pi service unit (systemd/cron) still invoking `-p` fails to start. The code flags this
  at startup but it cannot be verified from the repo.
- **Baud is a manual, un-negotiated link parameter.** Both ends must be set to the same
  baud by hand (`BAUD_RATE` / `--baud`); a mismatch produces silent garbage (failed
  carrier lock / CRC failures), not a clear diagnostic.

## Discrepancies

Where documentation/spec and implementation diverge, so a reader is not misled. **The code
is authoritative.**

| Topic | Documentation / spec says | Implementation actually does |
|---|---|---|
| Transport | `CLAUDE.md`, `AHK/CLAUDE.md`, `python-backend/CLAUDE.md` describe **ggwave + PyAudio**, active LZNT1 chunking, protocol ID 1 "Audible Fast" | **minimodem FSK** via `minimodem_simple` wrapper (WinMM / ALSA-Pulse); single frame; uncompressed |
| Compression | Design spec data-flow step 2: active **LZNT1 + Base62** before framing | v1 sends **uncompressed plaintext** `ct`; `crc` computed over raw `ct`; LZNT1/Base64 code is dormant |
| Size limit | Design spec: v1 has **"no size cap"** (ggwave's ~140-byte ceiling "is gone") | Hard **512-byte receive cap** (`bufferSize-1` / `RECEIVE_BUFFER_SIZE` / `Buffer(512)`); no send-side cap |
| "~140 byte per transmission limit" | `CLAUDE.md` / spec cite ~140 bytes as the ceiling | Not the real v1 limit; `MODEM_PAYLOAD_LIMIT = 140` only serves the **dormant** chunking path |
| AHK log file | `AHK/CLAUDE.md` says `ggwave_log.txt` | `config.ahk` `LOG_FILE` = **`minimodem_log.txt`** (Python side is `backend_log.txt`) |
| `INTER_CHUNK_DELAY` units | Implied consistent across sides | Python **0.5 s** vs AHK **200 ms** — harmless only because the path is dormant |
| Pipeline stages | `python-backend/CLAUDE.md` describes a **4-stage** pipeline (stage 4 deterministic render) | Top-level `CLAUDE.md` and code describe a **5-stage** pipeline (stages 1,3,4,5 use the LLM) |
| Backend CLI | Older docs imply a `-p/--protocol` flag | `backend.py` exposes **`--baud`** only; `-p` was removed (breaking change) |

---

## v1.1 Protocol Revision (Proposed)

> **Status: PROPOSED — not yet implemented.** This section fixes the design on paper
> before any code is touched. Everything above documents the current v1 code; everything
> below is a target specification an engineer can build both sides from without further
> design decisions.

v1.1 is a **backward-incompatible** revision at the framing layer (Layer 4). The physical
transport is **retained**: minimodem FSK, 8-N-1 byte framing, LSB-first, newline frame
delimiter, and the CRC32 integrity gate all carry over unchanged — **except** the Layer 1
tone plan, which gains a second disjoint tone pair so the two directions can run
simultaneously (see the [FDD channel plan](#full-duplex-channel-plan-fdd)).

The concurrency model is **stop-and-wait ARQ**: at most **one message in flight per
direction** at a time. The sender emits a whole message (one or more chunks), then blocks
awaiting a transport ACK before sending the next. At 1200 baud 8-N-1 the link carries
`baud / 10 = 120 bytes/sec`, so a full 511-byte frame occupies the wire for ~4.3 s.
Because a single message already saturates the channel for seconds, windowed/pipelined ARQ
would add protocol complexity for no throughput gain — stop-and-wait is sufficient and is
the chosen model. FDD (below) means the *reverse-direction* ACK travels on its own band
and never contends with the forward payload, so stop-and-wait per direction still allows
both ends to talk at once.

This revision locks **six** design decisions (referenced below as **D1–D6**):

- **D1** — Revive chunking + per-chunk CRC + a hard send-side `MAX_FRAME_BYTES` assertion.
- **D2** — Compress-then-chunk (LZNT1 whole-message, then Base64, then split).
- **D3** — Full-duplex (FDD) physical band separation for echo immunity.
- **D4** — An explicit `src` field on every frame (echo drop + version marker).
- **D5** — A transport-level ACK so total message loss is detected, not just CRC failure.
- **D6** — ACK timer + retry cap (`MAX_SEND_ATTEMPTS`) + duplicate suppression (LRU dedupe)
  + user-facing error surfacing.

### Motivation — v1 flaws mapped to v1.1 fixes

Each row cites the specific flaw from the [Critical Review](#c-what-is-not-good) section (c)
and the decision that resolves it.

| v1 flaw (Critical Review ref) | Root cause | v1.1 fix |
|---|---|---|
| **512-byte receive ceiling vs no send-side cap → livelock** (c, "the single most serious flaw"): oversized frame truncates on receive → CRC fails → peer resends the same oversized frame → truncated again, forever. | The v1 path never chunks; `build_single_frame` / `ChunkMessage` impose no size limit, but every receive drain is 512 bytes. | **D1** — revive multi-chunk split so no single frame exceeds `MAX_FRAME_BYTES = 511`, add a **send-side assertion** that rejects any frame ≥ 511 bytes before transmission, and raise the receive buffers toward `MM_LINE_MAX_LEN = 8192` as defense in depth. |
| **Compression dead on the active path** (c): plaintext `ct` wastes the already-scarce payload budget, worsening the ceiling flaw. | v1 producers never call `lznt1_compress`; `crc` is over the raw `ct`; the `z` flag was dropped. | **D2** — compress the whole message with LZNT1 when it exceeds `COMPRESSION_THRESHOLD = 100`, Base64-encode, *then* chunk the compressed blob. Re-activate the `z` boolean flag as the compression indicator. |
| **Retransmit has no attempt cap or backoff** (c): a persistently corrupt/oversized frame retransmits indefinitely — no dead-letter path, no user-facing failure; this is what turns truncation into a livelock. | `_request_full_retransmit` / handlers resend unconditionally. | **D6** — bound retransmission with `MAX_SEND_ATTEMPTS = 5`; on exhaustion enter a **FAILED** state that surfaces a user-visible error (MsgBox on fe / logged error response on be) rather than hanging silently. |
| **Half-duplex correctness leans on the `st`-presence heuristic** (c): any response-shaped request (or vice-versa) defeats echo suppression and reopens the feedback-loop bug. | Echo suppression relies entirely on "requests have `fn`/no `st`; responses have `st`." | **D3 + D4** — make echo immunity **physical** via disjoint FDD tone bands (each RX only locks its own band), and add an explicit `src` field so a receiver deterministically drops any frame it sent (`src == self`) instead of inferring intent from `st`. |
| **Total message loss is undetected** — v1 only reacts to CRC *failure*; a frame that never arrives (no carrier lock at all) produces no CRC event and no response. | There is no positive acknowledgement of receipt; the sender cannot distinguish "delivered" from "vanished." | **D5** — a **transport ACK** (`{"fn":"ack"}`) confirms whole-message receipt; the sender's ACK timer (D6) fires on total loss and drives a resend. |
| **No forward error correction; CRC32 is detection-only** (c). | No Reed-Solomon / fountain coding; CRC cannot correct, only detect. | **Out of scope for v1.1 — explicitly accepted.** FEC stays deferred (a private point-to-point cable makes retransmit cheaper than FEC overhead); CRC-being-detection-only is an accepted limitation, not a v1.1 deliverable. Selective retransmit (D1) narrows the retransmit cost that FEC would otherwise mitigate. |

### v1.1 Frame Schema

Extends the [v1 schema](#layer-4--message--framing-layer-the-v1-active-path)
(`id`, `fn`, `ct`, `st`, `ci`, `cc`, `crc`). Field names stay
**lowercase-with-underscores** per project conventions.

| Key | Type | v1 → v1.1 change | Meaning |
|---|---|---|---|
| `src` | string, `"fe"` or `"be"` | **NEW.** Present on **every** v1.1 frame. | Originating end (`fe` = AHK frontend, `be` = Python backend). Drives the self-echo drop (`src == self` → discard). Its **presence is also the v1.1 version marker** — v1 frames have no `src`. |
| `id` | string (7-char Base62) | unchanged | Unique message id; echoed in the response and in ACK/retx frames. |
| `fn` | string | extended | Function/command. New v1.1 values: `"ack"` (transport acknowledgement), `"retx"` (selective-retransmit request). |
| `ct` | string | **changed** | Content. When compression fires, `ct` is **Base64 of the LZNT1-compressed whole message**, sliced per chunk; otherwise plaintext. |
| `st` | string | unchanged | Status (`"S"` success, `"E"` error) on application responses. No longer load-bearing for echo suppression (that moves to `src`). |
| `ci` | int | **now genuinely used** | 0-based chunk **index** within the message. In a `retx` request, `ci` is instead a **JSON array** of the missing chunk indices. |
| `cc` | int | **now genuinely used** | Total chunk **count** for the message (≥ 1). |
| `crc` | int (JSON number) | **changed** | CRC32 over **this chunk's `ct` bytes** (per-chunk), replacing v1's single whole-message CRC on the one-and-only frame. Enables per-chunk NACK. |
| `z` | bool | **re-activated** | `true` when this message's `ct` is LZNT1-compressed (Base64 of compressed bytes); absent/false when plaintext. v1 dropped `z`; v1.1 restores it as the compression indicator. |

**ACK frame shape:** `{"id":<same id>, "fn":"ack", "src":<self>}` — no `ct`/`ci`/`cc`/`crc`;
a single small frame acknowledging receipt of the whole message `id`.

**Selective-retransmit (NACK) shape:** `{"id":<same id>, "fn":"retx", "src":<self>, "ci":[<missing indices>]}`
— `ci` is a JSON array of the chunk indices that failed CRC or never arrived.

### v1.1 Constants

Names use **ALL_CAPS_SNAKE_CASE**. Per-frame airtime at **1200 baud 8-N-1** is
`baud / 10 = 120 bytes/sec`, so a full 511-byte frame occupies the wire for
`511 / 120 ≈ 4.3 s`; a ~35-byte ACK is `35 / 120 ≈ 0.3 s`.

| Constant | Value | Applies to | Purpose |
|---|---|---|---|
| `MAX_FRAME_BYTES` | `511` | Send side (both ends) | Hard ceiling for the **entire framed JSON line** (all headers + `crc` + trailing `\n`). Asserted before every transmission; a frame that would exceed this is a build error, never sent. Chosen to sit just under the v1 512-byte receive drain so a legacy-sized buffer still holds one whole frame. |
| `CHUNK_INPUT_TARGET` | `200` | Send side (chunker) | Pre-compression chunk **input** size (chars), a safe starting point. After compression + Base64 + framing overhead, the resulting frame stays comfortably under `MAX_FRAME_BYTES`. Tunable per measured overhead. |
| `COMPRESSION_THRESHOLD` | `100` | Send side (compressor) | **Reused from v1.** Compress the whole message when its `ct` length exceeds this before chunking; shorter messages ship plaintext (compression overhead not worth it). |
| `ACK_TIMEOUT_MS` | `3000` | Send side (ACK timer) | Base wait for a single-frame ACK before a resend attempt. Covers one round of ACK airtime (~0.3 s) plus receiver processing and scheduling slack. |
| `PER_CHUNK_AIRTIME_MS` | `4300` | Send side (ACK timer) | Airtime of one worst-case 511-byte chunk: `MAX_FRAME_BYTES / (baud / 10) = 511 / 120 ≈ 4.3 s`. Used to scale the ACK timeout for multi-chunk messages. |
| ACK timeout (effective) | `ACK_TIMEOUT_MS + cc * PER_CHUNK_AIRTIME_MS` | Send side | Multi-chunk messages must wait for **all `cc` chunks** to clear the wire before an ACK can arrive; the effective timeout scales with chunk count. |
| `MAX_SEND_ATTEMPTS` | `5` | Send side (retry cap) | Maximum whole-message send attempts before entering **FAILED** and surfacing a user-facing error. Bounds retransmission and kills the v1 livelock. |
| `RECENT_IDS_LRU_SIZE` | `32` | Receive side (dedupe) | Size of the per-end LRU set of recently-completed message ids. A message whose `id` is already in the set is **re-ACKed but not reprocessed**, preventing duplicate LLM pipeline calls when an ACK is lost. |
| `RECEIVE_BUFFER_SIZE` | raise `512` → toward `MM_LINE_MAX_LEN = 8192` | Receive side (both ends) | Align the Python `create_string_buffer` / AHK `Buffer` receive drains with the wrapper's existing `MM_LINE_MAX_LEN = 8192` line cap as **defense in depth** — even though `MAX_FRAME_BYTES = 511` bounds well-behaved senders, a larger receive buffer stops a stray oversized line from silently truncating (the v1 failure mode). |

### Full-Duplex Channel Plan (FDD)

v1 is half-duplex: both directions share the Bell 202 tone pair (mark 1200 Hz / space
2200 Hz), so only one end may transmit at a time and echo suppression is a *software*
heuristic. v1.1 assigns each direction its **own disjoint tone band** so both ends
transmit and receive simultaneously (**frequency-division duplex**), and echo immunity
becomes **physical**: each RX demod band-pass only locks its own band and is deaf to the
local TX.

| Direction | Sender | Mark (Hz) | Space (Hz) | band_width | Guard |
|---|---|---|---|---|---|
| **A** (PC → Pi) | `fe` | **1200** | **2200** | 200 Hz | — (baseline) |
| **B** (Pi → PC) | `be` | **4800** | **5800** | 200 Hz | ≥ 2 kHz above Direction A |

**Guard band:** Direction B's lowest tone (mark 4800 Hz) sits **2600 Hz above** Direction
A's highest tone (space 2200 Hz) — well beyond the 200 Hz `band_width` of either demod, so
the two bands cannot cross-lock. The 1000 Hz mark→space shift is preserved in both
directions (2200 − 1200 = 1000; 5800 − 4800 = 1000), matching the v1 Bell 202 shift so the
same `band_width = 200 Hz` and confidence thresholds apply unchanged.

**Why UP, not DOWN:** the Layer 1 FSK constraint is that the **carrier must be ≥ baud**
(`fsk_plan_new` fails with "tone likely out of band" otherwise). A low second band such as
400/600 Hz cannot carry 1200 baud — the carrier would be below the symbol rate. So the
second channel moves **up** in frequency. All four tones (1200, 2200, 4800, 5800 Hz) stay
far inside the 48 kHz line-level audio band (Nyquist 24 kHz), leaving ample headroom.

With disjoint bands the v1 `st`-presence echo heuristic is **retired** — a receiver
physically cannot hear its own transmission, and the `src` field (D4) handles any residual
cross-coupling deterministically.

### Required C-Wrapper API Additions

Extends the Layer 2 [12-function C API](#layer-2--wrapper-transport--threading). Both ends
continue to load the **same wrapper source** (as in v1); these changes are symmetric.

| Change | Kind | Detail |
|---|---|---|
| `minimodem_simple_set_tones(txMark, txSpace, rxMark, rxSpace)` | **Additive** (new export) | Configure **independent TX and RX FSK plans** from explicit tone pairs, replacing the single baud-derived plan shared by both directions. `fe` sets `tx=1200/2200, rx=4800/5800`; `be` sets `tx=4800/5800, rx=1200/2200`. Returns **negative** on "tone out of band" (per `fsk_plan_new`), matching the existing `init` failure convention — never crashes. TX and RX plans become **separate objects**, not one shared plan. (May instead be realized as an extended `minimodem_simple_init` overload taking the four tones; the export contract above is the reference shape.) |
| Remove the half-duplex TX-discard gate in `rx_thread_main` | **Behavioral** | The v1 [half-duplex handling](#layer-2--wrapper-transport--threading) read-and-discards decoded bytes while `is_transmitting` is set. Under FDD the RX band no longer hears local TX, so this discard window is **removed** once FDD tones are configured. **Precondition:** both ends configured for FDD via `set_tones`; until then the gate must stay. The Windows `mm_winmm_drain` after TX is **kept** (it ensures playout completion) but **no longer gates RX**. |
| Binding updates | **Additive** | Python `ctypes` `_bind_signatures` and AHK `DllCall` must declare the new `set_tones` export with **explicit `restype`/`argtypes`** (per the Layer 3 memory-safety rule — no implicit signatures across the FFI boundary). |

### State Machines

Two per-end machines (`fe` = AHK frontend, `be` = Python backend), each with a **SEND**
path and a **RECEIVE** path. Under stop-and-wait ARQ each end runs one SEND flow per
in-flight outbound message and one RECEIVE flow per direction concurrently (FDD). `fe`
originates **requests** (radiologist draft → format); `be` originates **responses**
(formatted report) plus ACKs/NACKs; both originate transport ACKs and `retx` NACKs.

**SEND (both ends — stop-and-wait):**

- **BUILD** — if `ct` length > `COMPRESSION_THRESHOLD`, LZNT1-compress the **whole
  message** then Base64-encode (set `z = true`); else keep plaintext. Split into chunks of
  ~`CHUNK_INPUT_TARGET` input each; for every chunk build a frame carrying `id`, `src`,
  `ci`, `cc`, `ct` (its slice), `z`, and `crc = CRC32(chunk ct)`. **Assert** each framed
  line ≤ `MAX_FRAME_BYTES = 511` bytes — a violation is a build error, not a transmission.
- **SENDING** — emit all `cc` chunks in order.
- **AWAIT_ACK** — start the ACK timer sized `ACK_TIMEOUT_MS + cc * PER_CHUNK_AIRTIME_MS`.
  - On `ack` for this `id` → **DONE**.
  - On `retx` NACK (`fn":"retx"` with a `ci` array) → **resend only the listed chunks**
    (fast path), then return to AWAIT_ACK. A NACK-driven resend does **not** consume a
    whole-message send attempt the same way a timeout does — it is a targeted repair, so
    only the timeout/total-loss path increments the attempt counter toward the cap.
  - On **timeout** → increment attempt; resend (all chunks, or only those a prior NACK
    named); if attempt > `MAX_SEND_ATTEMPTS = 5` → **FAILED**.
- **FAILED** — surface a **user-visible** error, never a silent hang: `fe` shows a
  `MsgBox`; `be` logs an error and emits an error response (`"st":"E"`). The message is
  abandoned (dead-letter).

**RECEIVE (both ends):**

- **DRAIN** one line from the wrapper.
- **ECHO GUARD** — if `src == self`, **drop** the frame (self-echo). This replaces the v1
  `st`-presence heuristic.
- **PARSE + PER-CHUNK CRC** — parse JSON; verify `crc` over this chunk's `ct`. On CRC
  failure, send a NACK `{"fn":"retx","id":…,"src":self,"ci":[<failed index>]}` and do not
  buffer the bad chunk.
- **BUFFER** — store the chunk by `id` keyed on `ci` until all `cc` chunks are present.
  (A per-`id` timeout requests the still-missing `ci` list via `retx`.)
- **REASSEMBLE** — concatenate chunks 0..cc-1 → Base64-decode → LZNT1-decompress if `z` →
  whole message.
- **DEDUPE** — if `id` is already in the `RECENT_IDS` LRU (size `RECENT_IDS_LRU_SIZE = 32`):
  **re-send the ACK but do NOT reprocess** (prevents a duplicate LLM pipeline call when a
  prior ACK was lost). Otherwise record `id` in the LRU.
- **ACK + DELIVER** — send the transport ACK `{"id":…,"fn":"ack","src":self}`, then hand
  the reassembled message to the application layer (`be`: pipeline; `fe`: report review).

### Worked Wire Examples

Each frame is one line + a trailing `\n` (the delimiter the wrapper splits on), in the
style of the [v1 worked example](#layer-4--message--framing-layer-the-v1-active-path).
Contrast the first example with the v1 frame, which lacks `src`.

**1 — Single-chunk v1.1 request from `fe`** (short, uncompressed → no `z`; `ci":0`,
`cc":1`; per-chunk `crc`):

```
{"id":"Ab3D9xQ","fn":"format","src":"fe","ct":"CT abdomen, appendicitis","st":"","ci":0,"cc":1,"crc":2620177396}
```

Demonstrates the `src":"fe"` version marker and the genuine `ci`/`cc` fields on a
single-frame message. `crc` is CRC32 over this chunk's `ct` bytes.

**2 — Transport ACK from `be`, sent immediately on whole-message receipt:**

```
{"id":"Ab3D9xQ","fn":"ack","src":"be"}
```

~38 bytes → ~0.3 s airtime at 1200 baud. Confirms delivery of message `Ab3D9xQ`; no
`ct`/`ci`/`cc`/`crc`. On the FDD `be→PC` band (4800/5800 Hz) it does not contend with the
forward payload.

**3 — Multi-chunk response from `be`** (large report → LZNT1-compressed whole message,
Base64-encoded, then sliced; `z":true`; three frames sharing `id":"Ab3D9xQ"`, `cc":3`,
each with its own `crc` over its own `ct` slice):

```
{"id":"Ab3D9xQ","fn":"","src":"be","ct":"eF7b0Vc...<b64 slice 0>","st":"S","z":true,"ci":0,"cc":3,"crc":1180938047}
{"id":"Ab3D9xQ","fn":"","src":"be","ct":"pQ2mZ9x...<b64 slice 1>","st":"S","z":true,"ci":1,"cc":3,"crc":3355112902}
{"id":"Ab3D9xQ","fn":"","src":"be","ct":"Lk8Tn4a...<b64 slice 2>","st":"S","z":true,"ci":2,"cc":3,"crc":27584419}
```

Demonstrates D1 (chunking) + D2 (compress-then-chunk): `ct` on each frame is a Base64 slice
of the single LZNT1-compressed report, and each chunk is CRC'd independently so a single
corrupt chunk can be repaired without resending the whole report.

**4 — Selective-retransmit NACK from `fe`** (chunk 1 failed CRC or never arrived):

```
{"id":"Ab3D9xQ","fn":"retx","src":"fe","ci":[1]}
```

`be` resends **only chunk 1** (`ci":1` of the three above) — the fast repair path, not a
whole-message resend, and it does not consume a whole-message send attempt.

**5 — Duplicate delivery (lost ACK):** `fe`'s ACK for `Ab3D9xQ` is lost in the reverse
band; `be`'s ACK timer fires and it **resends all chunks**. `fe` reassembles, finds `id`
`Ab3D9xQ` already in its `RECENT_IDS` LRU, and **re-sends the ACK WITHOUT reprocessing**:

```
{"id":"Ab3D9xQ","fn":"ack","src":"fe"}
```

Demonstrates D6 dedupe — the report is not handed to the application layer a second time,
so no duplicate LLM call / duplicate review-window occurs; only the ACK is repeated.

### Backward Compatibility & Migration

v1.1 is **framing-incompatible** with v1. The migration rules:

- **`src` is the version discriminator.** A frame **with** `src` is v1.1; a frame
  **without** `src` is v1. This lets a receiver classify any line before acting on it.
- **Mixed-version operation is unsupported.** A v1.1 receiver that sees a frame **without**
  `src` should **reject it with a logged diagnostic** rather than silently treating it as
  v1 legacy. (Treat-as-v1 is technically possible but not recommended: one audio pipe
  cannot reliably carry two framing dialects, and per-chunk CRC vs whole-message CRC differ.)
  This mirrors the v1 **shared-baud rule** — both ends must be configured identically or
  the link produces silent garbage.
- **FDD requires BOTH ends upgraded.** A v1 end transmits Direction B on Bell 202
  (1200/2200 Hz); a v1.1 RX tuned to 4800/5800 Hz **would not hear it at all**. There is no
  partial-upgrade path — the tone change is atomic across both ends, exactly like the
  shared-baud constraint.
- **v1.1 revives dormant code, it does not invent it.** The compression + Base64 and the
  multi-chunk split/reassemble paths documented in
  [Dormant / retained-for-v2 paths](#dormant--retained-for-v2-paths) — `lznt1_compress` /
  `lznt1_decompress`, `ChunkMessageSplit` / `ReassembleChunks`, the `cc>1` branches of
  `handle_received_chunk` / `ProcessAudio`, `chunk_receive_buffer`, and the chunk-timeout
  logic — are the exact code v1.1 re-activates and extends with per-chunk CRC, `src`, and
  the ACK layer.

### Implementation Order (Recommended)

Sequenced so each step is **independently testable** and leaves the link working, deferring
the atomic FDD cutover to the end:

1. **Revive compress-then-chunk + per-chunk CRC + send-side `MAX_FRAME_BYTES` assertion +
   raise receive buffers.** Kills the livelock first (D1 + D2). The link stays half-duplex
   and v1-compatible on the wire except that large messages now chunk instead of truncating
   — testable in DLL loopback against oversized reports.
2. **Add the `src` field + switch echo suppression to `src`-drop** (D4). Still half-duplex;
   verify self-echo is dropped deterministically and that the `st`-heuristic is no longer
   relied upon.
3. **Add the transport ACK + ACK timer + `MAX_SEND_ATTEMPTS` + LRU dedupe + error
   surfacing** (D5 + D6). Verify total-loss detection, retry cap → FAILED with a user-facing
   error, and lost-ACK dedupe (re-ACK without reprocess) — all still half-duplex.
4. **Wrapper API: separate TX/RX tone configs** (`minimodem_simple_set_tones`, independent
   FSK plans, binding updates). Land the export while still transmitting on Bell 202 both
   ways, so nothing changes on the wire yet — a pure API/plumbing step.
5. **Enable FDD tones + remove the TX-discard gate** (D3). The atomic both-ends cutover:
   `fe` and `be` set their disjoint tone pairs and the half-duplex discard window is
   removed. After this step the two directions run simultaneously.
6. **Full-duplex integration test** — baud/tone sweep, simultaneous bidirectional traffic,
   induced-corruption/selective-retx, and lost-ACK/dedupe under real audio. This also clears
   the outstanding Phase-7 corruption + baud-sweep follow-ups noted in the Critical Review.

Rationale: steps 1–3 harden the *logical* protocol while the link stays half-duplex and
each is verifiable in loopback; step 4 introduces the *mechanism* for FDD without changing
behavior; only step 5 flips the physical duplex mode (the one non-incremental change), and
step 6 validates the whole under real conditions.
