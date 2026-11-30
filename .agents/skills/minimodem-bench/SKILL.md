---
name: minimodem-bench
description: Run or diagnose the llm-over-sound v1.1 wired minimodem bench between Windows AutoHotkey and a Raspberry Pi. Use for live RCA signal checks, an end-to-end echo smoke test, or isolating upload, poll, or fetch failures.
---

# Minimodem bench

From the repository root on Windows, use PowerShell 7 and the existing SSH key.

```powershell
.\.agents\skills\minimodem-bench\scripts\bench.ps1 smoke
.\.agents\skills\minimodem-bench\scripts\bench.ps1 audio
```

- Start with `smoke` for a deployment or application check. It runs the production AutoHotkey protocol client and Pi backend using a synthetic UTF-8 draft and the echo pipeline. A pass requires a matching upload ACK and the exact echo report.
- Use `audio` for a suspected RCA, routing, or signal issue. It sends distinct stereo tones in each direction and reports their levels and channel mapping. It exits nonzero if either direction has no detected channel. This mode needs Windows Python with PyAudio and the Pi ALSA tools `arecord` and `aplay`. Pass `-Python` to select a Python executable if needed.
- Defaults are `covie@oboe.local`, Pi checkout `/home/covie/Git/llm-over-sound`, Pi input and output card `0`, and the Windows playback/capture endpoints containing `USB Audio CODEC`. Use `-Target`, `-PiRepo`, `-PiInput`, `-PiOutput`, `-PlaybackName`, or `-CaptureName` when the bench changes. Windows device names must each match one endpoint.
- If the Pi audio device is busy, have the operator stop the backend they started. The runner stops only its own timed test backend. It expects the Pi checkout, `.venv`, pinned reporting-pipeline submodule, and v1.1 `.so` to be ready.
- If headless smoke passes while the manual GUI fails, reopen `AHK/main_dll.ahk` with the real backend running and check both selections are `USB Audio CODEC`. The `USB Audio` endpoints are a different device. The GUI, reporting model, and hardware fault injection have their own checks.

Use [the session reflection](../../../documentation/reflections_301126.md) for the measured setup and [the v1.1 spec](../../../documentation/minimodem-v1.1-spec.md) for the broader hardware release gate. The offline C loopback and AHK/Python protocol fixtures remain useful for isolating software failures.
