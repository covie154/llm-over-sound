from concurrent.futures import Future
from pathlib import Path
import base64
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from lib import protocol_v12 as wire
from lib.compression import lznt1_compress, lznt1_decompress_strict

ID = "0123456789abcdef0123456789abcdef"
OTHER = "abcd" * 8
WINDOWS_VECTOR = "FLAAMDEyMzQ1NjcAODlhYmNkZWYB7f8esAAwMTIzNDU2NwA4OWFiY2RlZgEt8CDDlyByaWcAaHQ="


def test_wire_vectors_and_limits():
    vectors = Path(__file__).resolve().parents[2] / "minimodem-wrapper/test/protocol_v12_vectors.tsv"
    for line in vectors.read_text(encoding="utf-8").splitlines():
        body, crc, size = line.split("\t")
        frame = wire._read_object(body.encode())
        packet = b"\x1e" + body.encode() + b"\t" + crc.encode() + b"\n"
        assert len(packet) == int(size)
        assert wire.decode_frame(packet, frame["src"]) == frame
        with pytest.raises(ValueError):
            wire.decode_frame(packet, "fe" if frame["src"] == "be" else "be")

    data = dict(i=0, n=1, ct="x")
    data["ct"] *= 512 - len(wire.encode_frame("data", "fe", ID, **data))
    exact = wire.encode_frame("data", "fe", ID, **data)
    assert len(exact) == 511
    with pytest.raises(ValueError):
        wire.encode_frame("data", "fe", ID, **(data | {"ct": data["ct"] + "x"}))
    with pytest.raises(ValueError):
        wire.make_burst("fe", ID, {"fn": "report", "ct": "x" * 8192})


def test_lznt1_interop_and_compression_choice():
    raw = ("0123456789abcdef" * 260 + " × right").encode()
    windows = base64.b64decode(WINDOWS_VECTOR)
    assert lznt1_decompress_strict(windows, len(raw)) == raw
    assert lznt1_compress(raw, interoperable=True) == windows
    for encoded in (windows[:-1], windows + b"\x00\x00", windows + b"\x00"):
        with pytest.raises(ValueError):
            lznt1_decompress_strict(encoded, 8192)
    with pytest.raises(ValueError):
        lznt1_decompress_strict(windows, len(raw) - 1)

    payload = {"fn": "report", "ct": 'Line "\\" × 🫁\n' * 185}
    packed = wire.make_burst("fe", ID, payload)
    assert packed.encoding == "lznt1-b64"
    assert packed.checksum == wire.make_burst("fe", ID, payload, compress=False).checksum
    assert packed.wire_bytes < wire.make_burst("fe", ID, payload, compress=False).wire_bytes
    frames = [wire.decode_frame(frame, "fe") for frame in packed.frames]
    assembly = wire.Assembly(ID, len(frames) - 1)
    for frame in frames[:-1]:
        assembly.add(frame)
    assert wire.finish(assembly, frames[-1]) == payload
    assert wire.make_burst("fe", ID, {"fn": "report", "ct": "hi"}).encoding == "utf8"


class Worker:
    def __init__(self):
        self.task = None
        self.calls = 0

    def submit(self, fn, *args):
        self.calls += 1
        future = Future()
        future.set_running_or_notify_cancel()
        self.task = future, fn, args
        return future

    def finish(self):
        future, fn, args = self.task
        future.set_result(fn(*args))


def draft(identity=ID):
    return [
        wire.decode_frame(frame, "fe")
        for frame in wire.make_burst("fe", identity, {"fn": "report", "ct": "Synthetic findings. " * 90},
                                     compress=False).frames
    ]


def next_send(backend, now=100):
    tx = backend.next_frame(now)
    assert tx
    backend.sent(tx, 0, now)
    return wire.decode_frame(tx.wire, "be")


def test_pi_processing_early_busy_idempotent_admission_and_result_replay():
    worker = Worker()
    backend = wire.Backend(lambda request: {"st": "S", "ct": request["ct"]}, worker)
    frames = draft()
    for frame in frames:
        backend.handle(frame, 100)
    assert next_send(backend)["t"] == "ack"
    assert next_send(backend, 2000)["state"] == "processing"
    assert backend.next_frame(2001) is None

    blocked = draft(OTHER)
    backend.handle(blocked[0], 2000)
    assert next_send(backend, 2001)["state"] == "busy"
    backend.handle(blocked[1], 2010)
    assert backend.next_frame(2010) is None
    backend.handle(frames[-1], 2015)
    assert next_send(backend, 2015)["t"] == "ack"
    assert worker.calls == 1

    worker.finish()
    backend.tick(3000)
    assert backend.jobs[ID].future is None
    upload_retry = [next_send(backend, 3000) for _ in backend.delivery.burst.frames]
    assert upload_retry[-1]["t"] == "end"
    assert backend.next_frame(3000 + wire.ACK_MS - 1) is None
    replay = [next_send(backend, 3000 + wire.ACK_MS) for _ in upload_retry]
    assert replay == upload_retry
    backend.handle({"t": "ack", "id": ID, "sum": replay[-1]["sum"]}, 17_000)
    assert backend.delivery is None
    backend.handle(blocked[-1], 18_000)
    assert next_send(backend, 18_000)["state"] == "busy"
    assert worker.calls == 1


def test_malformed_upload_and_processing_timeout():
    worker = Worker()
    backend = wire.Backend(lambda _: {"st": "S", "ct": "late"}, worker)
    backend.handle({"t": "data", "id": ID, "n": 1, "i": 0, "ct": "A==="}, 1)
    backend.handle({"t": "end", "src": "fe", "id": ID, "n": 1, "enc": "lznt1-b64", "sum": "00000000"}, 2)
    assert next_send(backend)["state"] == "invalid_upload"
    assert worker.calls == 0

    for frame in draft(OTHER):
        backend.handle(frame, 100)
    assert next_send(backend)["t"] == "ack"
    backend.tick(wire.PROCESS_MS + 100)
    assert backend.active == OTHER
    delivery = backend.delivery
    frames = [wire.decode_frame(frame, "be") for frame in delivery.burst.frames]
    assembly = wire.Assembly(OTHER, len(frames) - 1)
    for frame in frames[:-1]:
        assembly.add(frame)
    assert wire.finish(assembly, frames[-1])["st"] == "E"
    worker.finish()
    backend.tick(wire.PROCESS_MS + 200)
    assert backend.active is None
    assert backend.delivery is delivery


@pytest.mark.parametrize("mask", ["00000000", "00000003", "00000004", "1", "FFFFFFFF", 1])
def test_invalid_repair_masks(mask):
    with pytest.raises(ValueError):
        wire.encode_frame("nack", "fe", ID, n=2, enc="utf8", sum="00000000", missing=mask)


def test_repair_mask_supports_chunk_31():
    frame = wire.encode_frame("nack", "be", ID, n=32, enc="utf8", sum="00000000", missing="80000000")
    assert wire.decode_frame(frame, "be")["missing"] == "80000000"


def test_pi_nacks_partial_upload_and_admits_after_missing_chunk():
    worker = Worker()
    backend = wire.Backend(lambda request: {"st": "S", "ct": request["ct"]}, worker)
    frames = draft()
    for row in frames[:1] + frames[2:]:
        backend.handle(row, 100)
    terminal = frames[-1]
    assert next_send(backend) == {
        "v": 12, "t": "nack", "src": "be", "id": ID, "missing": "00000002",
        "n": terminal["n"], "enc": terminal["enc"], "sum": terminal["sum"],
    }
    assert worker.calls == 0
    backend.handle(frames[1], 200)
    assert backend.handle(terminal, 300) == "admitted"
    assert next_send(backend, 300)["t"] == "ack"
    assert worker.calls == 1


def test_pi_sends_one_targeted_result_repair_then_full_fallback():
    backend = wire.Backend(None, Worker())
    burst = wire.make_burst("be", ID, {"st": "S", "ct": "Synthetic findings. " * 90}, compress=False)
    backend.delivery = wire.Delivery(ID, burst)
    complete = [wire.decode_frame(row, "be") for row in burst.frames]
    terminal = complete[-1]
    request = wire.decode_frame(wire.encode_frame("nack", "fe", ID, n=terminal["n"], enc=terminal["enc"],
                                                 sum=terminal["sum"], missing="00000002"), "fe")
    assert backend.handle(request, 100) is None
    for _ in complete[:-1]:
        assert next_send(backend, 100)["t"] == "data"
    end = backend.next_frame(200)
    assert end.wire == burst.frames[-1]
    assert backend.handle(dict(request, sum="00000000"), 210) is None
    assert backend.handle(request, 215) == "repair"
    assert backend.handle(request, 220) is None
    backend.sent(end, 0, 230)
    assert next_send(backend, 231) == complete[1]
    assert next_send(backend, 232) == terminal
    assert backend.handle(request, 233) is None
    assert backend.next_frame(232 + wire.ACK_MS - 1) is None
    assert [next_send(backend, 232 + wire.ACK_MS) for _ in complete] == complete
    assert backend.handle({"t": "ack", "id": ID, "sum": terminal["sum"]}, 14_000) == "delivered"
