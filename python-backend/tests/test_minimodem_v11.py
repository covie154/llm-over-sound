from concurrent.futures import Future
from pathlib import Path

import pytest

from lib.protocol_v11 import (
    MAX_FRAME, RECORD_MS, Assembly, Backend, checksum, decode_frame, encode_frame, make_burst,
)

VECTORS = Path(__file__).resolve().parents[2] / "minimodem-wrapper/test/protocol_v11_vectors.tsv"
REQUEST_ID = "0123456789abcdef0123456789abcdef"


def raw_frame(body):
    return b"\x1e" + body + b"\t" + checksum(body).encode("ascii") + b"\n"


def frames(burst, peer):
    return [decode_frame(line + b"\n", peer) for line in burst.wire.split(b"\n")[:-1]]


def test_shared_wire_vectors():
    for line in VECTORS.read_text(encoding="utf-8").splitlines():
        body, crc, length = line.split("\t")
        body = body.encode("utf-8")
        wire = raw_frame(body)
        assert checksum(body) == crc
        assert len(wire) == int(length)
        peer = "fe" if b'"src":"fe"' in body else "be"
        frame = decode_frame(wire, peer)
        transport_fields = {"v", "t", "src", "id"}
        fields = {key: value for key, value in frame.items() if key not in transport_fields}
        assert encode_frame(frame["t"], peer, frame["id"], **fields) == wire
        with pytest.raises(ValueError):
            decode_frame(wire, "be" if peer == "fe" else "fe")


def test_length_boundaries_and_bad_header():
    fields = {"i": 0, "n": 1}
    base = encode_frame("data", "fe", REQUEST_ID, ct="x", **fields)
    room = MAX_FRAME - len(base) + 1
    for padding in (room - 1, room):
        wire = encode_frame("data", "fe", REQUEST_ID, ct="x" * padding, **fields)
        assert len(wire) == len(base) + padding - 1
        assert decode_frame(wire, "fe")["ct"] == "x" * padding
    with pytest.raises(ValueError):
        encode_frame("data", "fe", REQUEST_ID, ct="x" * (room + 1), **fields)
    with pytest.raises(ValueError):
        decode_frame(base.replace(b'"i":0', b'"i":1'), "fe")
    ack = encode_frame("ack", "be", REQUEST_ID, sum="319cf2d9")
    with pytest.raises(ValueError):
        decode_frame(ack.replace(b"319cf2d9", b"419cf2d9"), "be")


@pytest.mark.parametrize("prefix,value", [
    (b'"v":11,', b'"x"'), (b"", b'"\xff"'), (b"", b'"\\ud800"'), (b"", b'"\\u0000"'),
])
def test_bad_json_with_valid_frame_crc(prefix, value):
    body = (b'{' + prefix + b'"v":11,"t":"data","id":"' + REQUEST_ID.encode()
            + b'","src":"fe","i":0,"n":1,"ct":' + value + b'}')
    with pytest.raises(ValueError):
        decode_frame(raw_frame(body), "fe")


def test_reassembles_multibyte_chunks_only_on_valid_end():
    message = {"st": "S", "ct": ('\n"12 × 8 mm" 右 🫁' * 180)}
    burst = make_burst("be", REQUEST_ID, message)
    *chunks, end = frames(burst, "be")
    assert len(chunks) > 1
    assembly = Assembly(REQUEST_ID, burst.count)
    with pytest.raises(ValueError):
        assembly.finish(end)
    for chunk in reversed(chunks):
        assembly.add(chunk)
        assembly.add(chunk)
    assert assembly.finish(end) == message
    with pytest.raises(ValueError):
        assembly.add({**chunks[0], "ct": "different"})
    with pytest.raises(ValueError):
        assembly.finish({**end, "sum": "00000000"})
    with pytest.raises(ValueError):
        make_burst("be", REQUEST_ID, {"st": "S", "ct": "x" * 8192})


class HeldWorker:
    def __init__(self):
        self.future = Future()
        self.invocations = []

    def submit(self, function, *args):
        self.invocations.append((function, args))
        return self.future

    def finish(self):
        function, args = self.invocations[0]
        self.future.set_result(function(*args))


def test_lost_request_ack_reacks_while_worker_pending_and_result_needs_grant():
    jobs = []

    def process(request):
        jobs.append(request)
        return {"st": "S", "ct": "A complete result"}

    worker = HeldWorker()
    backend = Backend(process, worker)
    request = make_burst("fe", REQUEST_ID, {"fn": "report", "ct": "Draft"})
    *chunks, end = frames(request, "fe")

    def command(kind, now, identity=REQUEST_ID, **fields):
        control = decode_frame(encode_frame(kind, "fe", identity, **fields), "fe")
        return backend.handle(control, now, now)

    for frame in chunks:
        assert backend.handle(frame, 0, 0) is None
    assert backend.handle(end, 1001, 0) is None  # expired reply window
    first_ack = backend.handle(end, 1010, 1010)
    assert not worker.invocations
    backend.dispatch(1015)
    assert decode_frame(command("poll", 1020).wire, "be")["state"] == "pending"
    assert command("get", 1021, n=1, sum="00000000") is None

    repeated_ack = backend.handle(end, 1030, 1030)
    backend.dispatch(1031)
    assert first_ack == repeated_ack
    assert decode_frame(first_ack.wire, "be")["sum"] == request.checksum
    assert len(worker.invocations) == 1

    worker.finish()
    assert len(jobs) == 1
    backend.tick(1040)
    ready = decode_frame(command("poll", 1050).wire, "be")
    assert ready["state"] == "ready"
    assert command("get", 1060, n=ready["n"], sum="00000000") is None
    result = command("get", 1070, n=ready["n"], sum=ready["sum"])
    assert result == command("get", 1080, n=ready["n"], sum=ready["sum"])
    assert result.frames == ready["n"] + 1

    # A lost result ACK leaves the cached result available until expiry.
    backend.tick(1040 + RECORD_MS)
    assert decode_frame(command("poll", 1041 + RECORD_MS).wire, "be")["state"] == "unknown"


def test_backend_ignores_incomplete_upload_and_reports_busy_for_new_job():
    worker = HeldWorker()
    backend = Backend(lambda payload: {"st": "S", "ct": ""}, worker)
    first = make_burst("fe", REQUEST_ID, {"fn": "report", "ct": "first"})
    *chunks, end = frames(first, "fe")
    assert backend.handle(end, 0, 0) is None
    for frame in chunks:
        backend.handle(frame, 1, 1)
    assert decode_frame(backend.handle(end, 2, 2).wire, "be")["t"] == "ack"

    second_id = "a" * 32
    second = make_burst("fe", second_id, {"fn": "report", "ct": "second"})
    *chunks, end = frames(second, "fe")
    for frame in chunks:
        backend.handle(frame, 3, 3)
    assert decode_frame(backend.handle(end, 4, 4).wire, "be")["state"] == "busy"
    assert second_id not in backend.jobs


def test_result_ack_applies_only_in_the_matching_granted_turn():
    worker = HeldWorker()
    backend = Backend(lambda request: {"st": "S", "ct": "Result"}, worker)
    for frame in frames(make_burst("fe", REQUEST_ID, {"fn": "report", "ct": "Draft"}), "fe"):
        backend.handle(frame, 0, 0)
    backend.dispatch(200)
    worker.finish()
    backend.tick(300)
    job = backend.jobs[REQUEST_ID]
    ack = {"t": "ack", "id": REQUEST_ID, "sum": job.result.checksum}
    get = {"t": "get", "id": REQUEST_ID, "sum": job.result.checksum, "n": job.result.count}
    backend.handle(ack, 310, 310)
    assert job.result is not None
    assert backend.handle(get, 400, 400) is not None
    backend.transmitted(get, 1000)
    backend.handle(ack, 9000, 9000)
    assert job.result is not None
    assert backend.handle(get, 9500, 9500) is not None
    backend.transmitted(get, 10_000)
    backend.handle(ack, 10_500, 10_500)
    assert job.result is None
