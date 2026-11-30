# Minimodem transport v1.1

**Implementation baseline. Hardware validation pending.** · 2026-11-28

v1.1 carries a radiology draft from the Windows AutoHotkey frontend to the Raspberry Pi backend and returns a complete report or an application error. Deliver a payload only after validating the complete transfer. Detect silent loss, bound retries, and report failures to the user.

This draft revises the [July v1.1 proposal](../protocol.md#v11-protocol-revision-proposed). The baseline uses the [tested wired profile](testing-audio.md) of 1200 baud, 8-N-1 and Bell 202 tones (1200/2200 Hz) in half duplex. It carries uncompressed UTF-8, acknowledges complete transfers, and retries whole bursts. Compression, selective retransmission, and frequency-division duplex are deferred pending hardware measurements.

## 1. Wire framing

~~~text
RS | UTF-8 JSON object | TAB | eight lowercase CRC32 hex digits | LF
~~~

The bars and spaces above show boundaries. `RS` is one byte (`0x1E`), `TAB` is `0x09`, and `LF` is `0x0A`. There is no BOM or literal C0 control byte (0x00 through 0x1F) inside the JSON body. Strings can carry control characters via JSON escapes. A frame can contain up to **511 bytes**, including the markers and checksum. Exactly 511 bytes is valid. A burst is a sequence of frames sent under one transmit turn.

Use CRC-32/ISO-HDLC (reflected polynomial `0xEDB88320`, initial register and final XOR `0xFFFFFFFF`). It covers the exact bytes of the JSON body on every frame, including control frames. Verify the raw bytes before decoding UTF-8 or acting on fields. Receivers accept different key orders and valid escape choices because the checksum covers the transmitted bytes. Reject invalid UTF-8, duplicate JSON keys, unpaired surrogates, and bodies that fail the frame schema.

The byte parser ignores input until `RS`. Each `RS` starts a fresh frame, even mid-candidate. At `LF`, validate the candidate and return to waiting for `RS`. On overflow, discard the candidate and wait for the next `RS`. Drop invalid frames and echoes silently. The sender's timeout recovers loss when the receiver cannot trust the header.

The wrapper and bindings must preserve raw bytes through checksum validation and recognize `RS` before a missing `LF` can cause the next frame to be lost. The current truncation, replacement-character decoding, and brace scan need to be replaced in this receive path. Retain half-duplex receive suppression while transmitting.

## 2. Frame types and payloads

Every frame body contains `v` (integer `11`), `t` (type below), `src` (`fe` or `be`), and `id` (32 lowercase hex digits, generated from 128 random bits by the frontend for a new request). Keep the ID on retries and use it to correlate the result. The source distinguishes request data from result data. Reject local-source frames and any fields, types, roles, or values outside the schema.

| `t` | Sender | Additional fields and meaning |
| --- | --- | --- |
| `data` | Either | `i` is the zero-based chunk index, `n` is the total chunk count, and `ct` is a nonempty string slice of the application payload. Require `1 <= n <= 32` and `0 <= i < n`. Both values are integers. |
| `end` | Either | `n` and `sum` finish the sender's burst. `sum` is the lowercase eight-digit CRC32 of the complete application payload's UTF-8 bytes. |
| `ack` | Either | `sum` identifies the transfer received from the opposite side. The Pi ACKs an admitted request. The frontend ACKs a validated result. |
| `poll` | `fe` | Asks for the state of the request. |
| `status` | `be` | `state` is `pending`, `ready`, `unknown`, or `busy`. Only `ready` includes `n` and `sum` for the result. `busy` is a reply to request upload. Other states are replies to `poll`. |
| `get` | `fe` | `n` and `sum` repeat the values from `ready` and grant the Pi a result burst of up to `n` data frames plus `end`. |

The application request is a UTF-8 JSON object with string fields `fn` and `ct`. Application strings must be representable in the frontend text controls, so decoded NUL characters are rejected. The result is a UTF-8 JSON object with string `ct` and `st` equal to `S` or `E`. Supply the request ID to the existing application adapter at the transport boundary. Only a validated request enters the reporting pipeline.

Limit each logical payload to **8192 UTF-8 bytes** and **32 data frames**. Split on Unicode scalar boundaries and size each frame after actual JSON escaping and UTF-8 encoding, using its final index and count. Reject an oversize draft locally before transmitting it. If the Pi cannot frame the report within the limits, send a short `E` result. On replay, reuse the original chunks and terminal frame.

Keep bounded partial state by source and ID. Identical duplicates are harmless. Conflicting copies of a chunk, inconsistent counts, and size violations invalidate the incomplete assembly. A valid `end` permits delivery only when all indices are present, the concatenated UTF-8 bytes match `sum`, and the reconstructed application object passes strict decoding and schema validation. Once admitted or delivered, the same ID and checksum can be acknowledged again. Reject a different checksum for that ID and direction.

## 3. Half-duplex exchange

Only the frontend starts a turn. The Pi can transmit only in the reply window opened by a valid request `end`, `poll`, or `get`. A short reply is one frame. A result burst ends with `end`. The Pi never sends a report solely because formatting finished.

1. **Upload.** The frontend sends the request chunks and `end`. The Pi records the admitted ID and checksum before ACKing, then dispatches the job once, even if the ACK send fails. If it has no capacity, it replies `busy` without admitting the request. A duplicate request `end` with the same admitted ID and checksum receives another ACK without a second formatting call. An incomplete request receives silence. On a missing ACK, the frontend replays the full burst with the original ID. The Pi may retain matching chunks across attempts. Transport servicing continues while formatting runs.
2. **Wait for the report.** After the upload ACK, the frontend polls until `ready`, `unknown`, or its deadline. A request ACK means the Pi admitted the draft. `pending` means there is no result yet. `ready` announces an immutable result's frame count and checksum. `unknown` ends the exchange with a visible failure. The frontend displays a waiting state between request ACK and result.
3. **Fetch.** The frontend sends `get` for the count and checksum advertised by `ready`. The Pi replies only for a matching cached result. The frontend retries `get` after a lost or incomplete reply and the Pi replays the whole result burst. A matching, valid `end` closes the burst and opens the frontend's ACK turn. When the complete result validates, the frontend records delivery, sends the ACK, and displays the result once. A duplicate delivery receives another ACK without another display. On a matching ACK received in the granted slot, the Pi may release the cached result body and retains the admission record until expiry. If the ACK is lost, the Pi keeps the result until expiry and the frontend still considers the exchange complete.

Allow one outstanding frontend request and one active Pi formatting job. The Pi may retain earlier results while formatting. Retain admission and result records for **30 minutes after job termination**. Allow at most **128 records**, with no eviction of unexpired records to admit new work. Return `busy` when at capacity. Also expire partial uploads after **12 minutes** without progress and keep no more than one incomplete upload. A valid chunk for a new ID can replace an unfinished upload. Deduplication is in memory for this release. A Pi restart can cause `unknown` for a previously admitted job. The frontend never automatically resubmits a failed exchange with a fresh ID.

## 4. Timing and failure

Both sides use the same 1200-baud timing profile and measure deadlines with monotonic clocks. These values are provisional until measured on the Windows/Pi setup.

| Parameter | Draft value | Meaning |
| --- | ---: | --- |
| Guard interval | 0.30 s | Quiet time before the other side transmits. Covers playback/capture skew and receiver recovery. |
| Reply start budget | 1.0 s | Maximum time from the end of the opening transmission to the start of a granted reply, including the guard and scheduling. |
| Maximum frame time | 6.0 s | Maximum airtime for one frame, including modem and driver overhead and inter-frame gaps. A 511-byte frame takes about 4.26 s before overhead. |
| Poll interval | 2.0 s | Minimum wait after a `pending` reply before the next poll. |
| Report-ready deadline | 180 s | Maximum frontend wait from request ACK to `ready`, including polls. |
| Attempt limit | 3 | Total attempts for upload, an unanswered poll, or fetch. The initial transmission counts. |

After actual local playback completion, reserve a reply window of `reply start budget + k × maximum frame time + guard interval`. Use `k = 1` for a short reply and `k = n + 1` for a result burst. The side granted the turn uses the arrival time of the last byte to enforce the guard and start budget. Drop a late command or a reply that cannot fit within its slot. The frontend may reclaim the turn after the guard following a valid matching short reply or terminal `end`. Otherwise it waits for the whole slot, even if it already has all data chunks. A result `end` grants one short ACK slot under the same rule. The Pi stays silent after that slot. Both platforms need a reliable playout-complete signal, including when Pi playback is buffered.

Bound each upload attempt by its local burst budget, `(n + 1) × maximum frame time`, plus the short reply slot. Bound each fetch attempt by one local control frame plus its reserved result slot. A send error consumes an attempt. After a partial send, honor the quiet period and the applicable reply window before retrying. If local playback cannot be stopped within budget, fail the link locally. Retry `busy` only within the upload budget. Ignore stale or mismatched control frames without resetting timers. End polling at the report-ready deadline. On terminal failure, clear the pending frontend exchange and identify the failed phase. Keep the link reserved through the end of any open reply window before allowing a new transmission. Log frame counts, timing and failure reasons without report text.

## 5. Shared fixtures and acceptance tests

The bodies below are literal UTF-8 test vectors. Add `RS` before each body and `TAB`, the listed checksum, and `LF` after it. The backslashes are literal wire bytes. The request's reassembled text is `{"fn":"format","ct":"test"}`, with checksum `319cf2d9`.

| Body | Frame CRC | Wire bytes |
| --- | --- | ---: |
| `{"v":11,"t":"data","id":"0123456789abcdef0123456789abcdef","src":"fe","i":0,"n":1,"ct":"{\"fn\":\"format\",\"ct\":\"test\"}"}` | `ff544ad2` | 136 |
| `{"v":11,"t":"end","id":"0123456789abcdef0123456789abcdef","src":"fe","n":1,"sum":"319cf2d9"}` | `f15822b5` | 103 |
| `{"v":11,"t":"ack","id":"0123456789abcdef0123456789abcdef","src":"be","sum":"319cf2d9"}` | `b6028011` | 97 |
| `{"v":11,"t":"data","id":"0123456789abcdef0123456789abcdef","src":"be","i":0,"n":1,"ct":"{\"st\":\"S\",\"ct\":\"Liver: 12 × 8 mm\\n右\"}"}` | `07f627bd` | 150 |

1. **Shared codec tests.** Decode the same fixtures in AutoHotkey and Python. Round-trip quotes, escaped newlines, multibyte characters, and supplementary Unicode. Accept 510/511 bytes and reject 512 bytes. Mutate headers, payloads, and ACKs. Recover after noise, overflow, and missing `LF`. Reject v1 frames, duplicate JSON keys, and malformed UTF-8.
2. **Reassembly tests.** Use out-of-order, duplicate, conflicting, and missing chunks. Require the complete checksum and a valid `end` before delivery. Reject payloads over either size limit.
3. **State-machine tests.** Use a fake clock, fake transport, and pipeline spy. Drop the first request ACK while the Pi is formatting and assert two ACKs, one formatting call, and one display. Exercise `busy`, `unknown`, lost terminal frames, retry exhaustion, stale ACKs, self-echo, and reply slot expiry. Drop the result ACK and check that the frontend stays complete and the Pi expires its cache. Check that a fast result never transmits outside a frontend-granted turn.
4. **Hardware release gate.** On the wired UCA202 pair at 1200 baud, send short drafts and representative multi-chunk reports in both directions. Induce a dropped frame, a corrupt frame, and a lost ACK. Require byte-exact delivery or a visible failure, with no partial report, duplicate formatting, or turn collision. Record turnaround, wire bytes, clean transfer time, and retry time. Use those measurements to confirm the timing profile.

## Rollout and review decisions

Upgrade both ends together and roll back both ends as a pair. The Windows entry point is [AHK/main_dll.ahk](../AHK/main_dll.ahk) with the bundled v1.1 DLL. Build the shared library on the Pi in `minimodem-wrapper/build`, then run [python-backend/backend.py](../python-backend/backend.py) with matching 1200-baud settings and the selected device indices. The default pipeline mode echoes input for bench testing. Set `PIPELINE_MODE=llm` to use the reporting service. Each side rejects unsupported framing and surfaces a link failure after retry exhaustion.

The offline checks are `python -m pytest python-backend/tests/test_minimodem_v11.py`, [the AutoHotkey fixture and fake-link script](../minimodem-wrapper/test/protocol_v11_test.ahk), and the CMake `minimodem_loopback` target.

Review the frontend-led polling trade-off and confirm that the size and wait limits fit representative reports. The 180-second readiness wait excludes upload and download. With the draft profile, a phase at the 32-chunk ceiling reserves about ten minutes across three full attempts. Measure payload airtime, replay cost, and turnaround separately to guide decisions about compression, selective retransmission, and full duplex.
