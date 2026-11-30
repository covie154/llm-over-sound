"""Wire codec and Raspberry Pi transport state for minimodem v1.1."""

import json
import re
from dataclasses import dataclass
from zlib import crc32

BAUD = 1200
MAX_FRAME = 511
MAX_PAYLOAD = 8192
MAX_CHUNKS = 32
GUARD_MS = 300
REPLY_START_MS = 1000
FRAME_MS = 6000
PARTIAL_MS = 12 * 60_000
RECORD_MS = 30 * 60_000
MAX_RECORDS = 128

_COMMON = {"v", "t", "src", "id"}
_FIELDS = {
    "data": {"i", "n", "ct"},
    "end": {"n", "sum"},
    "ack": {"sum"},
    "poll": set(),
    "status": {"state"},
    "get": {"n", "sum"},
}


def reply_window_ms(frames):
    return REPLY_START_MS + frames * FRAME_MS + GUARD_MS


def checksum(data):
    return f"{crc32(data):08x}"


def json_bytes(obj):
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def _unique_object(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError("Duplicate JSON key")
        obj[key] = value
    return obj


def _read_object(data):
    try:
        obj = json.loads(data.decode("utf-8"), object_pairs_hook=_unique_object)
    except RecursionError as exc:
        raise ValueError("JSON nesting limit exceeded") from exc
    if type(obj) is not dict:
        raise ValueError("Expected a JSON object")
    return obj


def _valid_text(value):
    if type(value) is not str or "\0" in value:
        return False
    try:
        value.encode("utf-8")
    except UnicodeError:
        return False
    return True


def _check_frame(frame):
    kind = frame.get("t")
    src = frame.get("src")
    if type(kind) is not str or kind not in _FIELDS or src not in ("fe", "be"):
        raise ValueError("Invalid frame type or sender")
    if (kind in ("get", "poll") and src != "fe") or (kind == "status" and src != "be"):
        raise ValueError("Invalid sender for frame type")
    identity = frame.get("id")
    if type(identity) is not str or not re.fullmatch(r"[0-9a-f]{32}", identity):
        raise ValueError("Invalid request ID")
    if type(frame.get("v")) is not int or frame["v"] != 11:
        raise ValueError("Unsupported version")
    expected = _COMMON | _FIELDS[kind]
    if kind == "status":
        state = frame.get("state")
        if state not in ("pending", "ready", "unknown", "busy"):
            raise ValueError("Invalid report state")
        if state == "ready":
            expected |= {"n", "sum"}
    if frame.keys() != expected:
        raise ValueError("Unexpected frame fields")
    if "n" in frame and (type(frame["n"]) is not int or not 1 <= frame["n"] <= MAX_CHUNKS):
        raise ValueError("Invalid chunk count")
    if "sum" in frame and (
        type(frame["sum"]) is not str or not re.fullmatch(r"[0-9a-f]{8}", frame["sum"])
    ):
        raise ValueError("Invalid checksum field")
    if kind == "data" and (
        type(frame["i"]) is not int or not 0 <= frame["i"] < frame["n"]
        or not frame["ct"] or not _valid_text(frame["ct"])
    ):
        raise ValueError("Invalid chunk")


def encode_frame(kind, src, identity, **fields):
    frame = {"v": 11, "t": kind, "id": identity, "src": src, **fields}
    _check_frame(frame)
    return _encode_wire(frame)


def _encode_wire(frame):
    body = json_bytes(frame)
    wire = b"\x1e" + body + b"\t" + checksum(body).encode("ascii") + b"\n"
    if len(wire) > MAX_FRAME:
        raise ValueError("Frame exceeds wire byte limit")
    return wire


def decode_frame(wire, peer):
    """Decode one complete candidate (including RS and LF) from the native wrapper."""
    frame = _decode_wire(wire)
    _check_frame(frame)
    if frame["src"] != peer:
        raise ValueError("Discarded local echo")
    return frame


def _decode_wire(wire):
    if not (11 < len(wire) <= MAX_FRAME and wire.startswith(b"\x1e") and wire.endswith(b"\n")):
        raise ValueError("Invalid frame boundary")
    body, separator, crc = wire[1:-1].rpartition(b"\t")
    if not separator or any(byte < 32 for byte in body) or crc != checksum(body).encode("ascii"):
        raise ValueError("Invalid frame checksum or envelope")
    return _read_object(body)


@dataclass(frozen=True)
class Burst:
    wire: bytes
    count: int
    checksum: str


def _application_payload(payload, src):
    fields = {"fn", "ct"} if src == "fe" else {"st", "ct"}
    if payload.keys() != fields or not all(map(_valid_text, payload.values())):
        raise ValueError("Invalid application payload")
    if src == "be" and payload["st"] not in ("S", "E"):
        raise ValueError("Invalid result status")
    return payload


def make_burst(src, identity, payload):
    raw = json_bytes(_application_payload(payload, src))
    if len(raw) > MAX_PAYLOAD:
        raise ValueError("Payload exceeds byte limit")
    digest = checksum(raw)
    frames = _data_frames(raw.decode("utf-8"), src, identity, encode_frame)
    count = len(frames)
    frames.append(encode_frame("end", src, identity, n=count, sum=digest))
    return Burst(b"".join(frames), count, digest)


def _data_frames(rest, src, identity, encode):
    chunks = []
    while rest:
        if len(chunks) == MAX_CHUNKS:
            raise ValueError("Payload exceeds chunk limit")
        # The maximum count has the widest possible decimal representation.
        # Probe actual encoded lengths and split only at Unicode scalar boundaries.
        low, high = 1, min(len(rest), MAX_FRAME)
        while low <= high:
            size = (low + high) // 2
            try:
                encode("data", src, identity, i=len(chunks), n=MAX_CHUNKS, ct=rest[:size])
            except ValueError:
                high = size - 1
            else:
                low = size + 1
        chunks.append(rest[:high])
        rest = rest[high:]
    return [encode("data", src, identity, i=i, n=len(chunks), ct=chunk) for i, chunk in enumerate(chunks)]


class Assembly:
    def __init__(self, identity, count):
        self.identity = identity
        self.count = count
        self.chunks = {}
        self.size = 0

    def add(self, frame):
        index, text = frame["i"], frame["ct"]
        if frame["n"] != self.count or (index in self.chunks and self.chunks[index] != text):
            raise ValueError("Conflicting chunk")
        if index not in self.chunks:
            self.size += len(text.encode("utf-8"))
            if self.size > MAX_PAYLOAD:
                raise ValueError("Assembly exceeds byte limit")
            self.chunks[index] = text

    def assembled(self, count):
        if count != self.count or len(self.chunks) != self.count:
            raise ValueError("Incomplete assembly")
        return "".join(self.chunks[index] for index in range(self.count)).encode("utf-8")

    def finish(self, frame):
        raw = self.assembled(frame["n"])
        if checksum(raw) != frame["sum"]:
            raise ValueError("Assembly checksum mismatch")
        return _application_payload(_read_object(raw), frame["src"])


@dataclass(frozen=True)
class Reply:
    wire: bytes
    frames: int = 1


@dataclass
class Job:
    request_checksum: str
    future: object = None
    payload: dict | None = None
    result: Burst | None = None
    expires: int | None = None
    ack_open: int | None = None


class Backend:
    """The audio loop owns this state. Only formatting runs on the worker."""

    def __init__(self, process, executor):
        self.process = process
        self.executor = executor
        self.jobs = {}
        self.active = None
        self.partial = None
        self.partial_at = 0

    def _format(self, identity, payload):
        try:
            result = self.process({"id": identity, **payload})
            return make_burst("be", identity, {"st": result["st"], "ct": result["ct"]})
        except (ValueError, UnicodeError):
            return make_burst("be", identity, {"st": "E", "ct": "The result could not be transported."})
        except Exception:
            return make_burst("be", identity, {"st": "E", "ct": "The backend could not format the report."})

    def tick(self, now):
        if self.active is not None:
            job = self.jobs[self.active]
            if job.future is not None and job.future.done():
                job.result = job.future.result()
                job.future = None
                job.expires = now + RECORD_MS
                self.active = None
        for identity, job in list(self.jobs.items()):
            if job.expires is not None and now >= job.expires:
                del self.jobs[identity]
        if self.partial is not None and now - self.partial_at >= PARTIAL_MS:
            self.partial = None

    def handle(self, frame, now, received):
        self.tick(now)
        kind, identity = frame["t"], frame["id"]
        job = self.jobs.get(identity)
        if kind == "data":
            if job is None:
                self._add_chunk(frame, received)
            return None
        if kind == "ack":
            if (job and job.result and job.ack_open is not None
                    and job.ack_open <= received < job.ack_open + reply_window_ms(1)
                    and frame["sum"] == job.result.checksum):
                job.result = None
            return None
        if now - received >= REPLY_START_MS:
            return None
        if kind == "end":
            return self._admit(frame, job)
        if kind == "poll":
            if job is None or (job.expires is not None and job.result is None):
                return self._control("status", identity, state="unknown")
            if job.result is None:
                return self._control("status", identity, state="pending")
            return self._control("status", identity, state="ready", n=job.result.count, sum=job.result.checksum)
        if kind == "get" and job and job.result:
            burst = job.result
            if (frame["n"], frame["sum"]) == (burst.count, burst.checksum):
                job.ack_open = None
                return Reply(burst.wire, burst.count + 1)
        return None

    def _add_chunk(self, frame, received):
        if self.partial is None or self.partial.identity != frame["id"]:
            self.partial = Assembly(frame["id"], frame["n"])
        try:
            if frame["i"] not in self.partial.chunks:
                self.partial_at = received
            self.partial.add(frame)
        except ValueError:
            self.partial = None

    def _admit(self, frame, job):
        identity, digest = frame["id"], frame["sum"]
        if job is not None:
            if job.request_checksum == digest:
                return self._control("ack", identity, sum=digest)
            return None
        if self.partial is None or self.partial.identity != identity:
            return None
        if frame["n"] != self.partial.count:
            self.partial = None
            return None
        if len(self.partial.chunks) != self.partial.count:
            return None
        try:
            payload = self.partial.finish(frame)
        except ValueError:
            self.partial = None
            return None
        self.partial = None
        if self.active is not None or len(self.jobs) >= MAX_RECORDS:
            return self._control("status", identity, state="busy")
        # Reserve the job before replying. Dispatch after the ACK attempt.
        self.jobs[identity] = Job(digest, payload=payload)
        self.active = identity
        return self._control("ack", identity, sum=digest)

    def transmitted(self, opening_frame, completed):
        if opening_frame["t"] == "get":
            self.jobs[opening_frame["id"]].ack_open = completed

    def dispatch(self, now):
        if self.active is None:
            return
        identity = self.active
        job = self.jobs[identity]
        if job.payload is None:
            return
        payload, job.payload = job.payload, None
        try:
            job.future = self.executor.submit(self._format, identity, payload)
        except RuntimeError:
            job.result = make_burst("be", identity, {"st": "E", "ct": "The formatting worker is unavailable."})
            job.expires = now + RECORD_MS
            self.active = None

    @staticmethod
    def _control(kind, identity, **fields):
        return Reply(encode_frame(kind, "be", identity, **fields))
