#!/usr/bin/env python3
#%%
"""Raspberry Pi entry point for the minimodem audio transport."""

import os
import sys
import argparse
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

REPOSITORY_ROOT = Path(__file__).resolve().parent.parent
if str(REPOSITORY_ROOT) not in sys.path:
    sys.path.insert(0, str(REPOSITORY_ROOT))

from llm_reporting_harness.adapters import MinimodemReportAdapter
from llm_reporting_harness.audit import JsonlAuditSink
from llm_reporting_harness.config import ReportingSettings
from llm_reporting_harness.pydantic_ai_stages import PydanticAIStages
from llm_reporting_harness.service import ReportingService
from lib.templates.registry import TemplateRegistry

from lib import TestPipeline, list_devices, log_session_end, log_session_start, logger, minimodem
from lib import protocol_v12
from lib.protocol_v11 import (
    BAUD, FRAME_MS, GUARD_MS, REPLY_START_MS, Backend, decode_frame,
)

POLL_SLEEP = 0.01


def monotonic_ms():
    return time.monotonic_ns() // 1_000_000


def serve_audio(backend, volume):
    while True:
        packet = minimodem.receive_v11()
        now = monotonic_ms()
        if packet is None:
            backend.tick(now)
            time.sleep(POLL_SLEEP)
            continue
        wire, age = packet
        received = now - age
        try:
            frame = decode_frame(wire, "fe")
        except ValueError:
            continue
        reply = backend.handle(frame, now, received)
        if reply is not None:
            try:
                remaining_guard = received + GUARD_MS - monotonic_ms()
                if remaining_guard > 0:
                    time.sleep(remaining_guard / 1000)
                if monotonic_ms() < received + REPLY_START_MS:
                    result = minimodem.send_v11(reply.wire, volume, reply.frames * FRAME_MS)
                    if result == -4:
                        raise RuntimeError("minimodem playback could not be stopped")
                    if result < 0:
                        logger.warning("v1.1 %s reply send failed, frames=%d", frame["t"], reply.frames)
                    else:
                        completed = monotonic_ms()
                        backend.transmitted(frame, completed)
                        logger.info("v1.1 %s reply sent, frames=%d, elapsed_ms=%d",
                                    frame["t"], reply.frames, completed - received)
                else:
                    logger.warning("v1.1 %s reply missed its start window", frame["t"])
            finally:
                backend.dispatch(monotonic_ms())


def serve_duplex(backend, volume):
    transmission = None
    reported_ready = None
    while True:
        now = monotonic_ms()
        backend.tick(now)
        while (packet := minimodem.receive_v12()) is not None:
            try:
                frame = protocol_v12.decode_frame(packet[0], "fe")
            except ValueError:
                continue
            event = backend.handle(frame, now)
            if event == "admitted":
                logger.info("v1.2 id=%s admitted data_frames=%d", frame["id"], frame["n"])
            elif event == "delivered":
                logger.info("v1.2 id=%s result acknowledged", frame["id"])
            elif event == "repair":
                logger.info("v1.2 id=%s selecting result repair missing=%s", frame["id"], frame["missing"])

        delivery = backend.delivery
        if delivery is not None and delivery.identity != reported_ready:
            reported_ready = delivery.identity
            job = backend.jobs[delivery.identity]
            logger.info("v1.2 id=%s result ready frames=%d wire_bytes=%d encoding=%s elapsed_ms=%d",
                        delivery.identity, len(delivery.burst.frames), delivery.burst.wire_bytes,
                        delivery.burst.encoding, now - job.admitted_at)

        if transmission is not None:
            outcome = minimodem.poll_v12()
            if outcome != 1:
                if outcome == -4:
                    raise RuntimeError("minimodem playback could not be stopped")
                if outcome < 0:
                    logger.warning("v1.2 id=%s %s send failed", transmission.identity, transmission.kind)
                backend.sent(transmission, outcome, monotonic_ms())
                if transmission.delivery is None and outcome == 0:
                    logger.info("v1.2 id=%s %s sent", transmission.identity, transmission.kind)
                transmission = None
        if transmission is None:
            transmission = backend.next_frame(monotonic_ms())
            if transmission is not None:
                outcome = minimodem.start_v12(transmission.wire, volume, FRAME_MS)
                if outcome < 0:
                    logger.warning("v1.2 id=%s %s could not start", transmission.identity, transmission.kind)
                    backend.sent(transmission, outcome, monotonic_ms())
                    transmission = None
        time.sleep(POLL_SLEEP)


def build_pipeline(mode: str, service=None):
    """Build the selected report pipeline without changing the wire contract."""
    if mode != "llm":
        return TestPipeline()
    if service is None:
        settings = ReportingSettings.from_env()
        service = ReportingService(
            TemplateRegistry(Path(__file__).parent / "rpt_templates"),
            PydanticAIStages(settings),
            settings,
            JsonlAuditSink(settings),
        )
    return MinimodemReportAdapter(service)


def parse_args():
    """Parse command-line arguments."""
    parser = argparse.ArgumentParser(
        description="minimodem backend server for AHK frontend.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  python backend.py
  python backend.py -i 5 -o 3
  python backend.py -i 5 -o 3 -v 80
  python backend.py -l

Select the same --protocol and --baud on the Windows frontend.
        """,
    )

    parser.add_argument(
        "-i", "--input-device",
        type=int, default=None,
        help="Input (capture) device index (default: system default)",
    )
    parser.add_argument(
        "-o", "--output-device",
        type=int, default=None,
        help="Output (playback) device index (default: system default)",
    )
    parser.add_argument(
        "-v", "--volume",
        type=int, default=50,
        help="Transmission volume level 0-100 (default: 50)",
    )
    parser.add_argument(
        "--baud",
        type=int, choices=(BAUD, 2400), default=BAUD,
        help="Wired link rate (2400 requires protocol 1.2)",
    )
    parser.add_argument(
        "--protocol", choices=("1.1", "1.2"), default="1.1",
        help="Transport profile (default: 1.1)",
    )
    parser.add_argument(
        "-l", "--list",
        action="store_true",
        help="List available audio devices and exit",
    )

    args = parser.parse_args()
    if args.protocol == "1.1" and args.baud != BAUD:
        parser.error("--baud 2400 requires --protocol 1.2")
    return args


def main():
    """Main loop — listen for minimodem input, process, and transmit response."""

    args = parse_args()

    input_device_index = args.input_device
    output_device_index = args.output_device
    volume = args.volume
    baud = args.baud
    duplex = args.protocol == "1.2"

    # minimodem device indices: -1 means "system default".
    playback_id = output_device_index if output_device_index is not None else -1
    capture_id = input_device_index if input_device_index is not None else -1

    # Initialize the minimodem transport (loads libminimodem_simple.so).
    try:
        if duplex:
            init_result = minimodem.init_v12(playback_id, capture_id, baud)
        else:
            init_result = minimodem.init_v11(playback_id, capture_id)
    except (OSError, RuntimeError) as exc:
        logger.error("Could not load minimodem v%s: %s", args.protocol, exc)
        sys.exit(1)
    if init_result < 0:
        logger.error(f"[INIT_FAIL] minimodem init failed: {minimodem.get_error()}")
        sys.exit(1)

    # List devices if requested (after init so the backend has enumerated them).
    if args.list:
        list_devices()
        minimodem.cleanup()
        return

    log_session_start()

    # Select the pipeline implementation via PIPELINE_MODE env var (UNCHANGED).
    pipeline_mode = os.environ.get("PIPELINE_MODE", "test")
    pipeline = build_pipeline(pipeline_mode)
    logger.info("Pipeline: %s (mode=%s)", type(pipeline).__name__, pipeline_mode)

    # Log resolved device info.
    in_name = minimodem.get_capture_device_name(capture_id) if capture_id >= 0 else "default"
    out_name = minimodem.get_playback_device_name(playback_id) if playback_id >= 0 else "default"
    logger.info(f"Input  device: {input_device_index if input_device_index is not None else 'default'} ({in_name})")
    logger.info(f"Output device: {output_device_index if output_device_index is not None else 'default'} ({out_name})")
    logger.info("Protocol: v%s | Baud: %d | Volume: %d", args.protocol, baud, volume)

    worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="report")
    try:
        if duplex:
            serve_duplex(protocol_v12.Backend(pipeline.process, worker), volume)
        else:
            serve_audio(Backend(pipeline.process, worker), volume)
    except KeyboardInterrupt:
        pass
    except RuntimeError as exc:
        logger.error("minimodem v%s link failure: %s", args.protocol, exc)
        sys.exit(1)
    finally:
        minimodem.cleanup()
        worker.shutdown(wait=False, cancel_futures=True)
        log_session_end("Link closed")


if __name__ == "__main__":
    main()
