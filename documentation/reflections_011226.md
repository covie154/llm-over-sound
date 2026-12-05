# Reflections on the minimodem v1.2 bench session

Updated 2026-12-01 01:24 SGT (UTC+08:00).

## Objective and outcome

Implement v1.2 full-duplex uploads and pushed replies, measure the time for a full page, and find a faster wired profile. The Windows AutoHotkey client and the Pi echoed short UTF-8 drafts and a 600-word synthetic draft byte for byte at **1,200 and 2,400 baud**. The bench used the production transport with the echo pipeline. [v1.2 transport spec](minimodem-v1.2-spec.md) · [Previous v1.1 bench](reflections_301126.md)

The transport pushes processing status, reports, and application errors. The sender compares complete framed sizes and uses LZNT1 + Base64 when it saves wire bytes. At 2,400 baud, the matched tone pairs are 1,800/3,800 Hz toward the Pi and 6,600/8,600 Hz toward Windows. Both entry points accept `--protocol 1.2 --baud 2400`, and the rebuilt Windows DLL exposes the baud-selecting initializer.

## Wired measurements

The 600-word draft contained 4,290 UTF-8 bytes. Both versions of the upload received a compressed reply. Round-trip time includes the final result ACK.

| Baud | Upload | Wire bytes | Upload to Pi ACK | Round trip |
| ---: | --- | ---: | ---: | ---: |
| 1,200 | Compressed | 1,268 | 11.7 s | 23.4 s |
| 1,200 | Plain UTF-8 | 5,615 | 48.3 s | 59.9 s |
| 2,400 | Compressed | 1,268 | 6.2 s | 11.9 s |
| 2,400 | Plain UTF-8 | 5,615 | 24.4 s | 30.1 s |

The sample was repetitive. Its compression savings apply to this draft. Clean uploads succeeded on the first attempt. The bench verified the delivered bytes and acknowledgements. The raw bit-error rate remains unknown.

A deliberately occupied Pi sent `processing` and `busy` while Windows was transmitting. At 2,400 baud, Windows received `busy` after 2.7 seconds and stopped after two of the 11 data frames. A pushed formatting error arrived intact. After the test discarded an upload ACK, the pushed result established admission and the exchange completed without re-uploading the draft.

### Raw baud sweep

Each one-direction trial sent three 480-byte synthetic frames. At the higher rates, repeated reverse trials lost the final frame at both 50% and 65% Pi playback. A 33-byte trailer of 32 `U` characters and a newline made all three reverse bursts at each higher rate complete. The cause of the end-of-burst loss is still open.

| Baud | Windows → Pi | Pi → Windows | Pi → Windows with trailer |
| ---: | ---: | ---: | ---: |
| 1,200 | 3/3 | 3/3 | — |
| 2,400 | 3/3 | 3/3 | — |
| 4,800 | 3/3 | 2/3 per run | 9/9 across three runs |
| 9,600 | 3/3 | 2/3 per run | 9/9 across three runs |

## Fault recovery and selective retransmission

The 2,400-baud whole-burst baseline recovered a dropped and a CRC-corrupt data frame in each direction. Losing one compressed upload chunk added about **16 seconds** before the Pi ACK. Corrupting one plain upload chunk added about **37 seconds**. Losing the result ACK caused a replay and a second ACK. Windows validated and displayed the result once.

Those costs justified selective retransmission. After a valid `end`, a receiver with some chunks missing can send a `nack` with a missing-index mask. A matching request triggers one targeted retry of the missing chunks and the original `end`. Timeouts and subsequent failures fall back to complete replay. A local cross-language test dropped an upload chunk and corrupted a result chunk. Each sender retransmitted only the affected chunk, and the client received the exact result. On the wired link the updated Windows client also recovered a dropped result from the older Pi through full replay. [Windows duplex client](../AHK/include/minimodem_duplex.ahk) · [Pi protocol and state machine](../python-backend/lib/protocol_v12.py)

## Lessons

- A short echo can pass while a page fails in the application parser. The first page reached Windows intact, then AutoHotkey hit a PCRE execution limit when parsing the long JSON string. Matching runs of ordinary characters fixed it. Keep the 8 KiB regression cases with plain text and dense JSON escapes. [Parser](../AHK/include/protocol_v11.ahk) · [AutoHotkey tests](../minimodem-wrapper/test/protocol_v12_test.ahk)
- Check the Pi's actual `HEAD` and the loaded library before starting a bench run. The Pi had fetched `f49db69` while its checkout was still on v1.1. The bench fast-forwarded the checkout, built the ALSA library in a temporary directory, and loaded that library explicitly. Windows matched the USB Audio CODEC endpoints by name, which resolved to playback 5 and capture 3. The Pi used card 0.
- Keep one-off harnesses outside the worktree. A running temporary AutoHotkey harness was picked up in the v1.2.5 commit. Its cleanup appears as a deletion in the working diff.
- A Windows share can allow reads and deny DLL execution. The v1.2 loader's local temporary copy worked on this share.

## Verification and handoff

- `python -m pytest python-backend/tests/test_minimodem_v11.py python-backend/tests/test_minimodem_v12.py -q` passed all 23 tests at wrap-up. AutoHotkey validated `main_dll.ahk` and passed the v1.1 and v1.2 fixture and exchange scripts.
- Windows and Linux passed `minimodem_loopback` at both duplex rates with simulated overlap. The Linux ALSA test also passed selector initialization, asynchronous playback, and cleanup. An earlier run of the broader Python suite had 202 passes and nine failures in reporting snapshots, templates, and the mock frontend.
- Windows `HEAD` is `cb1df9e`, the v1.2.5 commit. Selective retry, its tests and spec, the rebuilt DLL, and temporary-harness cleanup are in the working diff. The Pi was on `f49db69` at the last bench check, with capture and playback closed.
- Next, sync the selective-retry implementation to the Pi and repeat the 2,400-baud wired fault run with both updated endpoints. Record replayed frame counts and recovery times for dropped and corrupt chunks. Keep the lost-result-ACK case to verify one display. The GUI interaction and LLM generation still need their own runs.
