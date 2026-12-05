"""Minimodem v1.2 wire codec and Pi push-transport state."""

import base64
import re
from dataclasses import dataclass

from .compression import lznt1_compress, lznt1_decompress_strict
from .protocol_v11 import (
    FRAME_MS, MAX_CHUNKS, MAX_PAYLOAD, MAX_RECORDS, PARTIAL_MS, RECORD_MS,
    Assembly, _application_payload, _data_frames, _decode_wire, _encode_wire,
    _read_object, _valid_text, checksum, json_bytes,
)

ACK_MS = 13_000
PROCESS_MS = 180_000
ATTEMPTS = 3
PROCESSING_NOTICE_MS = 1_500
ENCODINGS = ("utf8", "lznt1-b64")
FIELDS = {
    "data": {"i", "n", "ct"},
    "end": {"n", "enc", "sum"},
    "ack": {"sum"},
    "nack": {"n", "enc", "sum", "missing"},
    "status": {"state"},
}


def _check_frame(frame):
    kind, src, identity = frame.get("t"), frame.get("src"), frame.get("id")
    if (
        type(frame.get("v")) is not int or frame["v"] != 12
        or type(kind) is not str or kind not in FIELDS or src not in ("fe", "be")
        or type(identity) is not str or not re.fullmatch(r"[0-9a-f]{32}", identity)
    ):
        raise ValueError("Invalid version, frame type, source, or ID")
    expected = {"v", "t", "src", "id"} | FIELDS[kind]
    if kind == "status":
        state = frame.get("state")
        if src != "be" or state not in ("busy", "invalid_upload", "processing"):
            raise ValueError("Invalid status")
        if state == "processing":
            expected.add("sum")
    if frame.keys() != expected:
        raise ValueError("Unexpected frame fields")
    if "sum" in frame and (type(frame["sum"]) is not str or not re.fullmatch(r"[0-9a-f]{8}", frame["sum"])):
        raise ValueError("Invalid checksum")
    if "n" in frame and (type(frame["n"]) is not int or not 1 <= frame["n"] <= MAX_CHUNKS):
        raise ValueError("Invalid frame count")
    if "enc" in frame and frame["enc"] not in ENCODINGS:
        raise ValueError("Invalid encoding")
    if kind == "nack":
        mask = frame["missing"]
        if (type(mask) is not str or not re.fullmatch(r"[0-9a-f]{8}", mask)
                or not 0 < int(mask, 16) < (1 << frame["n"]) - 1):
            raise ValueError("Invalid missing-chunk mask")
    if kind == "data" and (
        type(frame["i"]) is not int or not 0 <= frame["i"] < frame["n"]
        or not frame["ct"] or not _valid_text(frame["ct"])
    ):
        raise ValueError("Invalid data frame")


def encode_frame(kind, src, identity, **fields):
    frame = {"v": 12, "t": kind, "src": src, "id": identity, **fields}
    _check_frame(frame)
    return _encode_wire(frame)


def decode_frame(wire, peer):
    frame = _decode_wire(wire)
    _check_frame(frame)
    if frame["src"] != peer:
        raise ValueError("Discarded local echo")
    return frame


@dataclass(frozen=True)
class Burst:
    frames: tuple[bytes, ...]
    checksum: str
    encoding: str

    @property
    def wire_bytes(self):
        return sum(map(len, self.frames))


def make_burst(src, identity, payload, *, compress=True):
    raw = json_bytes(_application_payload(payload, src))
    if len(raw) > MAX_PAYLOAD:
        raise ValueError("Payload exceeds byte limit")
    digest = checksum(raw)

    def candidate(text, encoding):
        if len(text.encode("utf-8")) > MAX_PAYLOAD:
            return None
        try:
            frames = _data_frames(text, src, identity, encode_frame)
            frames.append(encode_frame("end", src, identity, n=len(frames), enc=encoding, sum=digest))
        except ValueError:
            return None
        return Burst(tuple(frames), digest, encoding)

    plain = candidate(raw.decode("utf-8"), "utf8")
    packed = None
    if compress:
        text = base64.b64encode(lznt1_compress(raw, interoperable=True)).decode("ascii")
        packed = candidate(text, "lznt1-b64")
    if packed is not None and (plain is None or packed.wire_bytes < plain.wire_bytes):
        return packed
    if plain is None:
        raise ValueError("Payload exceeds chunk limit")
    return plain


class BadPayload(ValueError):
    """A complete payload contains invalid encoding or application data."""


def finish(assembly, frame):
    raw = assembly.assembled(frame["n"])
    if frame["enc"] == "lznt1-b64":
        try:
            encoded = base64.b64decode(raw, validate=True)
            if base64.b64encode(encoded) != raw:
                raise ValueError("Noncanonical Base64")
            raw = lznt1_decompress_strict(encoded, MAX_PAYLOAD)
        except ValueError as exc:
            raise BadPayload("Invalid compressed payload") from exc
    if checksum(raw) != frame["sum"]:
        raise ValueError("Assembly checksum mismatch")
    try:
        return _application_payload(_read_object(raw), frame["src"])
    except ValueError as exc:
        raise BadPayload("Invalid application payload") from exc


def transfer_key(frame):
    return frame["n"], frame["enc"], frame["sum"]


@dataclass
class Admission:
    transfer: tuple[int, str, str]
    admitted_at: int
    future: object = None
    expires: int | None = None
    outcome_committed: bool = False
    processing_sent: bool = False


@dataclass
class Refusal:
    identity: str
    state: str
    at: int
    last_sent: int


@dataclass
class Delivery:
    identity: str
    burst: Burst
    position: int = 0
    attempts: int = 1
    ack_at: int | None = None
    end_started: bool = False
    requested: int = 0
    repair: tuple[bytes, ...] = ()

    @property
    def frames(self):
        return self.repair or self.burst.frames


@dataclass(frozen=True)
class Transmission:
    wire: bytes
    kind: str
    identity: str
    delivery: Delivery | None = None


class Backend:
    """The audio loop owns protocol state. Only formatting runs on the worker."""

    def __init__(self, process, executor):
        self.process = process
        self.executor = executor
        self.jobs = {}
        self.active = None
        self.delivery = None
        self.partial = None
        self.partial_at = 0
        self.refusal = None
        self.controls = {}

    def _format(self, identity, payload):
        try:
            result = self.process({"id": identity, **payload})
        except Exception:
            return self._error(identity, "The backend could not format the report.")
        try:
            return make_burst("be", identity, {"st": result["st"], "ct": result["ct"]})
        except (KeyError, TypeError, ValueError):
            return self._error(identity, "The result could not be transported.")

    @staticmethod
    def _error(identity, message):
        return make_burst("be", identity, {"st": "E", "ct": message}, compress=False)

    def _complete(self, identity, job, result):
        job.outcome_committed = True
        self.delivery = Delivery(identity, result)

    def tick(self, now):
        if self.active is not None:
            identity = self.active
            job = self.jobs[identity]
            if job.future.done():
                if not job.outcome_committed:
                    self._complete(identity, job, job.future.result())
                job.future = None
                job.expires = now + RECORD_MS
                self.active = None
            elif not job.outcome_committed and now >= job.admitted_at + PROCESS_MS:
                self._complete(identity, job, self._error(identity, "The formatting deadline expired."))
                job.future.cancel()
        for identity, job in list(self.jobs.items()):
            if job.expires is not None and now >= job.expires:
                del self.jobs[identity]
                self.controls.pop(("ack", identity), None)
        if self.partial is not None and now - self.partial_at >= PARTIAL_MS:
            self._discard_partial()
        if self.refusal is not None and now - self.refusal.at >= PARTIAL_MS:
            self.controls.pop(("status", self.refusal.identity), None)
            self.refusal = None

    def handle(self, frame, now):
        kind, identity = frame["t"], frame["id"]
        if kind in ("ack", "nack"):
            delivery = self.delivery
            if not (delivery and delivery.identity == identity and delivery.end_started
                    and frame["sum"] == delivery.burst.checksum):
                return None
            if kind == "ack":
                self.delivery = None
                return "delivered"
            if (delivery.attempts == 1 and not delivery.requested
                    and frame["n"] == len(delivery.burst.frames) - 1
                    and frame["enc"] == delivery.burst.encoding):
                delivery.requested = int(frame["missing"], 16)
                return "repair"
            return None

        job = self.jobs.get(identity)
        if job is not None:
            if kind == "end" and job.transfer == transfer_key(frame):
                self._control("ack", identity, sum=frame["sum"])
            return None
        if self.refusal is not None and identity == self.refusal.identity:
            if (kind == "end" or frame.get("i") == 0) and now - self.refusal.last_sent >= 1000:
                self.refusal.last_sent = now
                self._control("status", identity, state=self.refusal.state)
            return None
        if kind == "data":
            self._add_chunk(frame, now)
        elif kind == "end":
            return self._admit(frame, now)
        return None

    def _at_capacity(self):
        return self.active is not None or len(self.jobs) >= MAX_RECORDS

    def _add_chunk(self, frame, now):
        identity = frame["id"]
        if self.partial is None or self.partial.identity != identity:
            self._discard_partial()
            if self.refusal is not None:
                self.controls.pop(("status", self.refusal.identity), None)
                self.refusal = None
            if self._at_capacity():
                self._refuse(identity, "busy", now)
                return
            self.partial = Assembly(identity, frame["n"])
        try:
            if frame["i"] not in self.partial.chunks:
                self.partial_at = now
            self.partial.add(frame)
        except ValueError:
            self._discard_partial()

    def _discard_partial(self):
        if self.partial is not None:
            self.controls.pop(("nack", self.partial.identity), None)
            self.partial = None

    def _control(self, kind, identity, **fields):
        frame = encode_frame(kind, "be", identity, **fields)
        self.controls[kind, identity] = Transmission(frame, fields.get("state", kind), identity)

    def _refuse(self, identity, state, now):
        self._discard_partial()
        self.refusal = Refusal(identity, state, now, now)
        self._control("status", identity, state=state)

    def _admit(self, frame, now):
        identity = frame["id"]
        partial = self.partial
        if partial is None or partial.identity != identity:
            return None
        if frame["n"] != partial.count:
            self._discard_partial()
            return None
        if len(partial.chunks) != partial.count:
            missing = sum(1 << i for i in range(partial.count) if i not in partial.chunks)
            self._control("nack", identity, n=partial.count, enc=frame["enc"],
                          sum=frame["sum"], missing=f"{missing:08x}")
            return None
        self._discard_partial()
        try:
            payload = finish(partial, frame)
        except BadPayload:
            self._refuse(identity, "invalid_upload", now)
            return None
        except ValueError:
            return None
        if self._at_capacity():
            self._refuse(identity, "busy", now)
            return None

        job = Admission(transfer_key(frame), now)
        self.jobs[identity] = job
        self.delivery = None
        self._control("ack", identity, sum=frame["sum"])
        try:
            job.future = self.executor.submit(self._format, identity, payload)
            self.active = identity
        except RuntimeError:
            job.expires = now + RECORD_MS
            self._complete(identity, job, self._error(identity, "The formatting worker is unavailable."))
        return "admitted"

    def next_frame(self, now):
        if self.controls:
            return self.controls.pop(next(iter(self.controls)))
        if self.active is not None:
            job = self.jobs[self.active]
            if (not job.outcome_committed and not job.processing_sent
                    and now >= job.admitted_at + PROCESSING_NOTICE_MS):
                job.processing_sent = True
                wire = encode_frame("status", "be", self.active, state="processing", sum=job.transfer[2])
                return Transmission(wire, "processing", self.active)
        delivery = self.delivery
        if delivery is None:
            return None
        if delivery.requested:
            self._retry(delivery, delivery.requested)
        elif delivery.ack_at is not None:
            if now < delivery.ack_at:
                return None
            self._retry(delivery)
            if self.delivery is None:
                return None
        wire = delivery.frames[delivery.position]
        if delivery.position == len(delivery.frames) - 1:
            delivery.end_started = True
        return Transmission(wire, "result", delivery.identity, delivery)

    def sent(self, tx, outcome, now):
        delivery = tx.delivery
        if delivery is None or delivery is not self.delivery:
            return
        if outcome:
            self._retry(delivery)
        else:
            delivery.position += 1
            if delivery.position == len(delivery.frames):
                delivery.ack_at = now + ACK_MS

    def _retry(self, delivery, missing=0):
        if delivery.attempts >= ATTEMPTS:
            self.delivery = None
            return
        delivery.attempts += 1
        delivery.position = 0
        delivery.ack_at = None
        delivery.requested = 0
        delivery.repair = ()
        if missing:
            data = delivery.burst.frames[:-1]
            delivery.repair = tuple(frame for i, frame in enumerate(data) if missing & (1 << i))
            delivery.repair += delivery.burst.frames[-1:]
