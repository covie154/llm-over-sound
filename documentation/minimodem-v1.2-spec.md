# Minimodem transport v1.2

**Selectable wired profiles.** · 2026-12-01

v1.2 lets the Raspberry Pi reply while the Windows frontend is sending, push status after admission, and send the report or application error as soon as it is ready. The latency measures are time to early rejection and time from a ready result on the Pi to display on Windows. Compression reduces airtime in both directions. v1.2 offers 1,200 and 2,400 baud.

The [v1.1 specification](minimodem-v1.1-spec.md) supplies the envelope, validation rules, and application payload schemas where this document carries them forward. The wired bench verified byte-exact 600-word v1.2 echo exchanges at both rates, including simultaneous early refusal. One lost compressed upload chunk added 16 seconds to the 2,400-baud upload with whole-burst replay. One corrupt chunk in the uncompressed upload added 37 seconds.

## 1. Wired full-duplex profile

| Direction | Source | Mark | Space | Line settings |
| --- | --- | ---: | ---: | --- |
| Windows → Pi | `fe` | 1,200 Hz | 2,200 Hz | 1,200 baud, 8-N-1 |
| Pi → Windows | `be` | 4,800 Hz | 5,800 Hz | 1,200 baud, 8-N-1 |
| Windows → Pi | `fe` | 1,800 Hz | 3,800 Hz | 2,400 baud, 8-N-1 |
| Pi → Windows | `be` | 6,600 Hz | 8,600 Hz | 2,400 baud, 8-N-1 |

Use the wired UCA202 pair and 48 kHz audio on both hosts. The 1,200-baud pairs come from the [FDD channel proposal](../protocol.md#full-duplex-channel-plan-fdd). The 2,400-baud pairs come from the wired trial. Verify the reverse band and simultaneous reception on the actual hardware. Local playback can still leak into capture, overload the input, or interfere through harmonics. Apply the peer-source check after CRC validation even when the bands are separated.

Configure separate TX and RX tones at initialization. The TX path uses its own mark and space for the leader, data, start and stop bits, and trailer. The RX path uses the peer band for acquisition and demodulation. The v1.2 wrapper and bindings keep RX active during playback and drain playback independently. Windows and Pi must each service receive, transmit, and protocol timers concurrently, including while the Pi formats a report.

Serialize each direction through one writer. Schedule ACKs, repair requests, and refusals ahead of optional status and queued data at each frame boundary. Coalesce duplicate pending controls. Submit only the current data frame to the playback device and check for a refusal before submitting the next frame. Preserve the receiver's byte stream across frame boundaries. The two directions can overlap, including during ACKs and while either side drains playback.

## 2. Wire format

Use the v1.1 `RS | JSON | TAB | CRC32 | LF` envelope and raw-byte validation, including the 511-byte frame limit, strict UTF-8 and JSON checks, and resynchronization on `RS`. The common fields are `v` (integer `12`), `t`, `src`, and `id`. Keep the same random 128-bit ID for every frame and retry of a request. Ignore wrong-version frames, local echoes, and invalid frame candidates. Logs record IDs, timing, frame counts, and errors without draft or report text.

| `t` | Sender | Additional fields |
| --- | --- | --- |
| `data` | Either | `i` is the zero-based chunk index, `n` is the total data-frame count, and `ct` is a nonempty string slice of the encoded payload. |
| `end` | Either | `n`, `enc`, and `sum` describe the complete transfer. |
| `ack` | Either | `sum` identifies the opposite-direction payload that was accepted. A Pi ACK confirms upload admission. A Windows ACK confirms result delivery. |
| `nack` | Either | `n`, `enc`, and `sum` repeat the received `end`. `missing` is an eight-digit lowercase hexadecimal mask of missing chunks, with bit 0 for index 0. |
| `status` | Pi | `state: "busy"` refuses the upload. `state: "invalid_upload"` refuses a complete but invalid upload. `state: "processing"` has an additional `sum` field containing the admitted request checksum. |

Accept only the listed fields and sender roles. Require `1 <= n <= 32` and `0 <= i < n`. The mask contains at least one missing index and at least one received index, with no bits set at or above `n`. A checksum is eight lowercase hexadecimal digits. The `end` checksum covers the original UTF-8 application JSON bytes before compression. The per-frame CRC covers the exact transmitted JSON body.

The decoded request is `{"fn": string, "ct": string}`. The decoded result is `{"st": "S" | "E", "ct": string}`. Apply the v1.1 application string rules, including rejection of decoded NUL. Application errors use a complete `E` result and follow the same validation, acknowledgement, and retry rules as a report. Use fixed transport status values for upload refusal.

### Payload encoding

| `enc` | Encoded payload |
| --- | --- |
| `utf8` | The original application JSON as a UTF-8 string. |
| `lznt1-b64` | LZNT1 of the entire original UTF-8 application JSON, encoded as standard padded Base64 with no whitespace. |

Both peers decode both encodings. The sender uses compression when the full framed burst is smaller, or when compression is the only way to fit a payload within the frame limits. Reuse the existing LZNT1 implementations subject to bidirectional fixtures. Compare actual wire bytes after escaping and framing. Keep the selected encoding and exact frames for replay. A sender may use only `utf8` during bring-up.

Cap both the concatenated encoded payload and the decoded JSON at 8,192 UTF-8 bytes. Enforce the output limit during decompression and reject malformed Base64, invalid LZNT1, or trailing compressed input. Split text on Unicode scalar boundaries and size each frame using its actual escaped UTF-8 length. For compressed transfers, concatenate the slices before Base64 decoding. Reject a draft that fits neither encoding before TX. If a Pi result fits neither, substitute a short `E` result.

### Starter wire fixtures

Use the same request ID in two independent tests. In the refusal test, send the `busy` frame. In the admission test, send `data`, `end`, `ack`, and `processing` in order. For each body, prefix `RS` and append `TAB`, the listed checksum, and `LF`. The application payload checksum is `319cf2d9`.

| Exact JSON body | Frame CRC | Wire bytes |
| --- | --- | ---: |
| `{"v":12,"t":"status","src":"be","id":"0123456789abcdef0123456789abcdef","state":"busy"}` | `8a84396d` | 98 |
| `{"v":12,"t":"data","src":"fe","id":"0123456789abcdef0123456789abcdef","i":0,"n":1,"ct":"{\"fn\":\"format\",\"ct\":\"test\"}"}` | `b622cb6d` | 136 |
| `{"v":12,"t":"end","src":"fe","id":"0123456789abcdef0123456789abcdef","n":1,"enc":"utf8","sum":"319cf2d9"}` | `66466d60` | 116 |
| `{"v":12,"t":"ack","src":"be","id":"0123456789abcdef0123456789abcdef","sum":"319cf2d9"}` | `3c9c65d4` | 97 |
| `{"v":12,"t":"status","src":"be","id":"0123456789abcdef0123456789abcdef","state":"processing","sum":"319cf2d9"}` | `b07dc701` | 121 |

An independent two-chunk repair fixture uses the same ID and checksum.

| Exact JSON body | Frame CRC | Wire bytes |
| --- | --- | ---: |
| `{"v":12,"t":"nack","src":"be","id":"0123456789abcdef0123456789abcdef","n":2,"enc":"utf8","sum":"319cf2d9","missing":"00000002"}` | `3720d51c` | 138 |

## 3. Push exchange

### Upload and early refusal

1. Windows starts transmitting `data` frames followed by `end`. It receives Pi control frames throughout playback. The Pi checks already-admitted IDs first, then checks capacity on the first valid data frame for a new ID and again before admission.
2. If the Pi is busy, it sends `busy` at the next available reverse frame boundary. Keep the refusal for the current upload ID, discard subsequent chunks for it, and repeat the refusal at most once per second in response to a retry's index-zero frame or an `end`. Apply the same retained refusal behavior to `invalid_upload`. A valid data frame for a new ID can replace the current incomplete upload or refusal. An `end` alone cannot replace it.
3. On a matching refusal during upload, Windows stops scheduling further data and `end` frames, lets the current frame drain, and displays the failure. The same refusal also ends an upload waiting for admission. A refusal ends automatic retries for that ID.
4. The Pi admits a request only after a valid `end`, all chunks, a valid complete checksum, and application-schema validation. On a valid `end` with some chunks missing, send a `nack` for the missing indices. An unmatched `end` or a complete checksum mismatch receives silence so Windows can replay the burst. When all frames are present and the assembled encoding or application payload is structurally invalid, send `invalid_upload`.
5. Record admission before queuing the request ACK. Dispatch formatting exactly once per admitted ID even if ACK playback fails. An identical admitted `end` gets another ACK without a second job. Drop an `end` for an admitted ID with different `n`, `enc`, or `sum`. Preserve matching partial chunks across retry attempts and invalidate a partial assembly on conflicting data, inconsistent counts, or a size violation.

### Status and result delivery

1. The Pi queues the request ACK before its optional `processing` status or result frames. Send `processing` at most once per job when useful. A matching request ACK, `processing` with the request checksum, or a valid Pi result frame for the active ID after Windows has started transmitting an upload `end` is evidence of admission. Windows then stops scheduling upload retries and continues receiving. Only a complete validated result can be displayed.
2. When formatting finishes, the Pi caches an immutable result and immediately queues its `data` frames and `end`. There is no poll or fetch exchange. On a formatting error or processing deadline, construct a short `E` result for that ID. Ignore late completion after recording that outcome. Count a timed-out worker as active until it exits or is cancelled.
3. Windows accepts result frames as soon as they can establish admission, preserves matching chunks across retries, and applies the same reassembly and integrity rules as the Pi. After a valid complete result, record its ID, count, encoding, and checksum, queue the result ACK ahead of any new upload, and display the outcome once. An identical replayed `end` gets another ACK without another display. Drop stale or conflicting frames. A `processing` status cannot move a completed or failed exchange back to an earlier state.
4. Windows sends a `nack` after a valid result `end` if some chunks are missing. The Pi uses the repair rules below for that result. A matching ACK releases the result body and cancels queued replay frames. A newly admitted ID supersedes any outstanding delivery for an older ID after the current TX frame drains. Keep older admission records for deduplication. Windows ignores new results for IDs it has already failed, while still acknowledging identical replays of results it delivered.

Allow one outstanding foreground request, one active Pi formatting worker, one active Pi result delivery, and one Pi incomplete upload or refusal. Expire incomplete uploads and refusals after 12 minutes without new progress. Keep up to 128 Pi admission records for 30 minutes after job termination. Return `busy` at capacity. On Windows, retain up to 128 recent delivery records for 30 minutes so a lost result ACK can be recovered after the UI advances. Evict the oldest delivery record at capacity. Records are in memory. After a restart or timeout, surface the failed phase and preserve the user's draft. An automatic retry never changes the request ID.

## 4. Timing and recovery

Use monotonic clocks. The same conservative deadline budgets apply at both rates. A 511-byte frame has about 4.26 seconds of raw airtime at 1,200 baud and 2.13 seconds at 2,400 baud.

| Parameter | Draft value | Rule |
| --- | ---: | --- |
| Frame budget | 6 s | Covers one frame, modem overhead, and any gap before the next queued frame. A burst of `n` data frames plus `end` has a `6 × (n + 1)` second budget. |
| Scheduling budget | 1 s | Start eligible control traffic or a ready burst within 1 second of an available frame boundary. An already-playing frame can add up to 6 seconds. |
| ACK wait | 13 s | Starts at local `end` playout completion. Allows up to 6 seconds for a peer frame already playing, 1 second to schedule, and 6 seconds for the ACK. |
| Processing deadline | 180 s | Starts at Pi admission. Commit an `E` result at expiry if formatting has produced no outcome. |
| Attempt limit | 3 | Apply independently to the upload and result. Every complete replay, targeted retry, partial send, or local send failure consumes an attempt. |

At its first evidence of admission, Windows starts a fixed deadline of 180 seconds plus the maximum result delivery budget. For result count `n`, the delivery budget is `3 × (7 + 6 × (n + 1) + 13)` seconds, covering a frame already playing, scheduling, playout and ACK wait for each attempt. Use `n = 32` until the first valid result frame establishes the count. Then also cap the deadline at that frame's receipt time plus the budget for its advertised count. Later frames, statuses, and duplicates do not extend either deadline. Distinguish upload admission timeout, report timeout, and incomplete result in the UI.

After starting the first `end`, a sender accepts one `nack` that matches the request ID, count, encoding, and checksum. After the current frame drains, send the requested data frames in ascending order and retransmit the original `end`. A targeted retry consumes attempt two. On any later timeout, replay the entire burst within the original attempt limit. When the first `nack` or `end` is lost, an unacknowledged sender waits out the ACK window and replays the whole burst. Older v1.2 peers ignore the optional `nack` and recover through whole-burst replay.

Count a local send error as an attempt, then retry the full burst after playback is idle if the link is still usable. A valid matching ACK can finish an attempt at any point, including during a replay. Stop queueing further replay frames and let the current frame drain. If playback cannot stop within the frame budget, report a local link error.

## 5. Implementation and release checks

1. **Establish the v1.1 baseline.** Run the production AutoHotkey entry point and Pi echo backend with selected device names recorded. Send a short draft and a synthetic 600-word draft with a comparable response. Capture wire bytes, send-to-ACK, result-ready-to-display, and completion time. Repeat with a dropped or corrupt frame and a dropped ACK. Record the actual cable mapping and audio endpoints.
2. **Prove duplex before switching the default.** Run the same UCA202 pair with the proposed tone plan, one direction at a time and then with sustained overlapping traffic. Verify byte-exact delivery in both directions, including when a long forward upload overlaps a Pi control frame. Record CRC failures, retries, capture levels, and frame timing against the one-way baseline. Check that local playback alone never yields a valid peer frame. Resolve overlap-related decode failures before release.
3. **Verify interoperability and fault handling.** Share AutoHotkey and Python fixtures for all frame types, both LZNT1 encoder directions, Unicode and newline handling, 511/512-byte boundaries, and malformed or oversized encoded payloads. Simulate early `busy` during a multi-frame draft, loss of the request ACK followed by a pushed result, complete loss of the first result burst, missing and corrupt frames in both directions, failure of targeted repair, a lost result ACK, stale status, and processing deadline expiry. Require a complete byte-exact outcome or a visible phase-specific failure, with one formatting call per admitted ID and one display per delivered result.
4. **Verify the latency win.** On the production GUI and Pi, demonstrate that a `busy` reply during an uncompressed multi-frame 600-word upload stops the remaining frames after the current frame drains. Measure result-ready-to-display for a short error and a representative report. Compare against v1.1 polling and fetching. Record first-pass airtime with and without compression and retry cost separately from formatting time.
5. **Roll out as a matched pair.** Add versioned native entry points and update the Windows DLL, Pi shared library, and both bindings together. Configure v1.2 explicitly during the trial. Roll back by selecting or restoring v1.1 on both hosts. Validate 4,800 and 9,600 baud separately with tone plans suited to those rates and the same overlap and fault tests before changing the release profile.

At 1,200 baud the link carries 120 wire bytes per second in each direction. The v1.1 estimate for a 600-word upload was 33–39 seconds of raw airtime including its frames. The corresponding v1.2 upload depends on the encoded wire size. Measure the time saved by compression independently of the time saved by pushing replies.


## Running the trial

Select v1.2 and the same baud rate on both hosts. The default is v1.1 at 1,200 baud. The commands below select the tested 2,400-baud tone profile.

On Windows, run from the repository root and choose the UCA202 input and output by name. The trial loads its DLL from `AHK/v12`. If the share serves the DLL without execute permission, Windows stages a copy in the current user's temporary directory.

~~~powershell
.\AHK\ahk_v2.exe .\AHK\main_dll.ahk --protocol 1.2 --baud 2400
~~~

On the Pi, run from the repository root. The echo pipeline uses synthetic drafts for the bench. Adjust the card indices to match the UCA202.

~~~sh
cmake -S minimodem-wrapper -B minimodem-wrapper/build -DCMAKE_BUILD_TYPE=Release
cmake --build minimodem-wrapper/build
cp minimodem-wrapper/build/minimodem_simple.so python-backend/minimodem_simple.so
cd python-backend
PIPELINE_MODE=test .venv/bin/python backend.py --protocol 1.2 --baud 2400 -i 0 -o 0
~~~

The offline checks are the CMake `minimodem_loopback` target, [the AutoHotkey fixture and exchange test](../minimodem-wrapper/test/protocol_v12_test.ahk), and `python -m pytest python-backend/tests/test_minimodem_v12.py` from the repository root.
