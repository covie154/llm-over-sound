"""Probe each RCA direction using distinct left and right tones."""

import argparse
from array import array
from math import cos, hypot, pi, sin, sqrt
from pathlib import Path
import subprocess
import sys
import tempfile
import time

RATE = 48_000
TONES = (997, 1511)
MIN_TONE_COUNTS = 100
BLOCK = RATE // 10


def stereo_signal():
    samples = array("h")
    for channel, frequency in enumerate(TONES):
        samples.extend([0] * (RATE // 4 * 2))
        for i in range(RATE):
            envelope = min(1, i / 500, (RATE - i) / 500)
            value = int(10_000 * envelope * sin(2 * pi * frequency * i / RATE))
            samples.extend((value, 0) if channel == 0 else (0, value))
    return samples.tobytes()


def measure(raw):
    samples = array("h")
    samples.frombytes(raw)
    basis = {
        hz: ([cos(2 * pi * hz * i / RATE) for i in range(BLOCK)],
             [sin(2 * pi * hz * i / RATE) for i in range(BLOCK)])
        for hz in TONES
    }
    found = []
    for channel, label in enumerate(("L", "R")):
        signal = samples[channel::2]
        blocks = [signal[i:i + BLOCK] for i in range(0, len(signal) - BLOCK + 1, BLOCK)]
        if not blocks:
            raise RuntimeError("Capture ended before a full measurement window.")
        rms = [sqrt(sum(x * x for x in block) / BLOCK) for block in blocks]
        peaks = {}
        for hz, (real, imag) in basis.items():
            peaks[hz] = max(
                hypot(sum(x * y for x, y in zip(block, real)),
                      sum(x * y for x, y in zip(block, imag))) * 2 / BLOCK
                for block in blocks
            )
        print(f"  Input {label}: RMS min/max {min(rms):.1f}/{max(rms):.1f}, "
              f"peak {max(map(abs, signal))}, tone peaks L/R "
              f"{peaks[TONES[0]]:.1f}/{peaks[TONES[1]]:.1f} counts", flush=True)
        for source, hz in zip(("L", "R"), TONES):
            if peaks[hz] >= MIN_TONE_COUNTS:
                found.append(f"output {source} -> input {label}")
    print("  Detected: " + (", ".join(found) if found else "no channel above 100 counts"), flush=True)
    return 0 if found else 2


def pi_probe(mode, card):
    tool = "arecord" if mode == "capture" else "aplay"
    args = [tool, "-q", "-D", f"hw:{card},0", "-f", "S16_LE", "-r",
            str(RATE), "-c", "2", "-t", "raw"]
    if mode == "play":
        subprocess.run(args, input=stereo_signal(), timeout=8, check=True)
        return 0

    with tempfile.TemporaryFile() as recording:
        with subprocess.Popen(args + ["-d", "6"], stdout=recording) as capture:
            time.sleep(0.3)
            if capture.poll() is not None:
                raise RuntimeError("Pi capture did not start. Is the ALSA device busy?")
            print("READY", flush=True)
            if capture.wait(timeout=9) != 0:
                raise RuntimeError("Pi capture failed.")
        recording.seek(0)
        return measure(recording.read())


def find_device(audio, direction, name):
    matches = []
    for i in range(audio.get_device_count()):
        device = audio.get_device_info_by_index(i)
        host = audio.get_host_api_info_by_index(device["hostApi"])["name"]
        if host == "Windows WASAPI" and device[f"max{direction}Channels"] >= 2:
            if name.casefold() in device["name"].casefold():
                matches.append((i, device["name"]))
    if len(matches) != 1:
        raise RuntimeError(f"Expected one WASAPI {direction.lower()} matching {name!r}. Found {matches}.")
    return matches[0]


def start_pi(target, mode, card, program):
    args = ["ssh.exe", "-T", "-o", "BatchMode=yes", "-o", "ConnectTimeout=8",
            "-o", "ServerAliveInterval=5", "-o", "ServerAliveCountMax=2", "--", target,
            f"timeout -k 2s 14s python3 -B - {mode} {card}"]
    process = subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    try:
        process.stdin.write(program)
        process.stdin.close()
    except OSError:
        process.kill()
        process.wait()
        raise
    return process


def windows_probe(target, pi_input, pi_output, playback, microphone):
    try:
        import pyaudio
    except ImportError as exc:
        raise RuntimeError("Audio mode needs Windows Python with PyAudio. Select it with -Python.") from exc

    program = Path(__file__).read_bytes()
    tone = stereo_signal()
    audio = pyaudio.PyAudio()
    try:
        output, speaker_name = find_device(audio, "Output", playback)
        input_device, mic_name = find_device(audio, "Input", microphone)
        print(f"Windows WASAPI output {output}: {speaker_name} | input {input_device}: {mic_name}", flush=True)
        print(f"Windows stereo output -> Pi input card {pi_input}", flush=True)
        with start_pi(target, "capture", pi_input, program) as receiver:
            if receiver.stdout.readline().strip() != b"READY":
                raise RuntimeError("Pi capture did not become ready. Check SSH, ALSA, and whether the backend is running.")
            output_stream = audio.open(format=pyaudio.paInt16, channels=2, rate=RATE,
                                       output=True, output_device_index=output)
            try:
                output_stream.write(tone)
            finally:
                output_stream.close()
            print(receiver.stdout.read().decode("utf-8"), end="", flush=True)
            forward = receiver.wait(timeout=5)
            if forward not in (0, 2):
                raise RuntimeError(f"Pi capture exited with status {forward}.")

        print(f"Pi output card {pi_output} -> Windows stereo input", flush=True)
        input_stream = audio.open(format=pyaudio.paInt16, channels=2, rate=RATE,
                                  input=True, input_device_index=input_device, frames_per_buffer=2400)
        try:
            recording = bytearray()
            with start_pi(target, "play", pi_output, program) as sender:
                until = time.monotonic() + 12
                while time.monotonic() < until and sender.poll() is None:
                    recording.extend(input_stream.read(2400, exception_on_overflow=False))
                for _ in range(10):
                    recording.extend(input_stream.read(2400, exception_on_overflow=False))
                if sender.wait(timeout=5) != 0:
                    raise RuntimeError("Pi playback failed. Is the ALSA device busy?")
            reverse = measure(recording)
        finally:
            input_stream.close()
    finally:
        audio.terminate()
    return 2 if forward or reverse else 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    if sys.argv[1:2] in (["play"], ["capture"]):
        parser.add_argument("mode", choices=("play", "capture"))
        parser.add_argument("card", type=int)
        args = parser.parse_args()
        return pi_probe(args.mode, args.card)
    parser.add_argument("target")
    parser.add_argument("pi_input", type=int)
    parser.add_argument("pi_output", type=int)
    parser.add_argument("playback")
    parser.add_argument("microphone")
    args = parser.parse_args()
    return windows_probe(args.target, args.pi_input, args.pi_output, args.playback, args.microphone)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, RuntimeError, subprocess.SubprocessError) as exc:
        print(f"FAIL: {exc}", file=sys.stderr)
        sys.exit(1)
