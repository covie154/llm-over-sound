# Reflections on the minimodem v1.1 bench session

Updated 2026-11-30 23:13 SGT (UTC+08:00).

The original goal was a Windows-to-Pi audio upload. We verified byte-exact v1.1 delivery to `oboe.local`, then completed an AutoHotkey request and echo report over the same link. The manual AHK GUI attempt remains open.

See the [v1.1 transport spec](minimodem-v1.1-spec.md) for the release gate and [the June audio bring-up notes](testing-audio.md) for the earlier setup.

## Pi setup and version alignment

- SSH key login worked as `covie@oboe.local` (10.8.8.210 during the session). The checkout is `~/Git/llm-over-sound`. The initial pull fast-forwarded it from `ef9895d` to `9a2b62c`, which still used the earlier protocol. Both hosts were on `b6cb549` for the final v1.1 tests.
- On the Pi, `backend.py` initially failed with `ModuleNotFoundError: No module named 'llm_pipeline'`. The reporting-pipeline submodule directory was empty. The pinned commit, `b5afd65`, was restored from the Windows checkout using a Git bundle. The Pi's local Git config points at `~/.local/share/llm-over-sound/pipeline-b5afd65.bundle`. The tracked submodule URL is a relative filesystem path. Future checkouts still need access to the pinned submodule commit.
- The Pi's old `python-backend/lib/minimodem_simple.so` lacked the v1.1 exports. The replacement was built from the Pi checkout using the ALSA CMake build, passed `minimodem_loopback`, and was installed at that library path. The previous binary is backed up as `~/.local/share/llm-over-sound/minimodem_simple.previous.7liVJX.so`.

## What the measurements showed

| Check | Result |
| --- | --- |
| Initial Windows transmit and Pi stereo capture | Windows reported successful playout and its USB CODEC output meter reached 75%. Both Pi input channels stayed at the noise floor. The v1.1 receiver saw zero frame candidates. |
| Independent stereo probes | The initial reverse probe detected the Pi's left-channel tone on Windows. The forward retest detected the Windows right-channel tone on the Pi's left input with the reported **Windows OUTPUT R → Pi INPUT L** wiring. The capture measured about 9,400 counts for the 1511 Hz tone on Pi input L. The current reverse cable mapping was not remeasured after the forward retest. |
| v1.1 upload at 1200 baud | The receive harness admitted a synthetic UTF-8 draft after validating the frame CRCs and payload checksum. The two frames totaled 305 wire bytes, with matching SHA-256 and payload on both hosts. Windows playout took about 2.56 s. |
| Upload using the production Pi entry point | The Pi admitted a second upload and sent its ACK. Windows matched the ACK's request ID and checksum about 4.0 s after upload playback began. |
| AutoHotkey codec and protocol tests | The bundled AutoHotkey 2.0.4 interpreter passed the existing v1.1 fixtures and simulated exchange. |
| Live AutoHotkey exchange | A test script used the production `MM_Client`, `MM_Transport`, and Windows DLL at the standard 50% transmit level. It selected WinMM output 5 and input 3 by name, uploaded a synthetic draft, polled the Pi, and retrieved and checked the exact echo report. |
| Manual AHK GUI | Its log shows three upload retries ending in failure on the latest attempt. The Pi was running and logged no valid upload during that attempt. The frontend log omits the device choices, so the cause remains unconfirmed. |

## What to repeat

1. Start the Pi process from `~/Git/llm-over-sound/python-backend` using its existing virtual environment. `PIPELINE_MODE=test` selects the echo pipeline for the bench check.

   ~~~sh
   . .venv/bin/activate
   PIPELINE_MODE=test python backend.py --baud 1200 -i 0 -o 0
   ~~~

2. Launch [the v1.1 AutoHotkey entry point](../AHK/main_dll.ahk) with AutoHotkey v2. Select **Speakers (USB Audio CODEC)** and **Microphone (USB Audio CODEC)**. The separately listed **USB Audio** endpoints are another device. The GUI preselects the first entry in each list, which was Realtek playback and the Razer microphone on this machine. Use the endpoint names since the indices can move.
3. Send a short synthetic draft and look for the echo report. The Pi should log the upload's `end` reply, a `poll` reply, and the `get` reply. If the GUI fails again, record the selected device names, text size, and timestamp next to the logs in `AHK/minimodem_log.txt` and `python-backend/backend_log.txt`.

## Lessons and remaining checks

- Check the far end of the cable early. A software loopback proves the modem and a Windows meter proves the selected endpoint has a signal. A synchronized stereo recording on the Pi is what localized the initial forward failure. Separate tones per channel made the crossover visible without relying on the decoder.
- Confirm the protocol version, submodule, and native library on each host before changing audio settings. The Pi's USB CODEC was ALSA card 0. The backend held both PCM devices open, so stereo capture required stopping it briefly. Its log labels both selected device names as `default`, even though it opened the explicit card 0.
- The verified run used one short draft and the echo pipeline. Representative multi-chunk reports, injected corruption and loss, full timing measurements, and LLM mode remain open for the v1.1 release gate.

At wrap-up both checkouts reported `b6cb549`. The Pi backend was stopped, and a final import check loaded the v1.1 library and constructed `TestPipeline`. The Pi's generated library and older WAV captures are untracked. This note is the only workspace edit from the wrap-up. Existing local worktree and submodule changes are separate from this note.
