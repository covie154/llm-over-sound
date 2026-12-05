#Requires AutoHotkey v2.0

MM_DuplexBurst(identity, fn, draft, compress := true) {
    payload := MM_Json(Map("fn", fn, "ct", draft))
    bytes := MM_Utf8(payload)
    if bytes.size > MM_PayloadBytes
        throw ValueError("Draft exceeds the transport size limit")
    digest := MM_Crc(bytes.data, bytes.size)
    plain := MM_DuplexCandidate(identity, payload, "utf8", digest)
    packed := false
    if compress {
        text := CompressBytes(bytes.data, bytes.size)
        if text != "" && StrLen(text) <= MM_PayloadBytes
            packed := MM_DuplexCandidate(identity, text, "lznt1-b64", digest)
    }
    if packed && (!plain || packed.size < plain.size)
        return packed
    if !plain
        throw ValueError("Draft exceeds the transport chunk limit")
    return plain
}

MM_DuplexCandidate(identity, text, encoding, digest) {
    try {
        frames := MM_DataFrames(identity, text, 12)
    } catch ValueError {
        return false
    }
    frames.Push(MM_Frame("end", identity, Map("n", frames.Length, "enc", encoding, "sum", digest), 12))
    size := 0
    for frame in frames
        size += MM_Utf8(frame).size
    return {frames: frames, size: size, digest: digest, encoding: encoding}
}

MM_DuplexResult(assembly, terminal) {
    data := assembly.Assembled()
    if terminal["enc"] == "lznt1-b64" {
        bytes := MM_DuplexInflate(data)
        if !(MM_Crc(bytes.data, bytes.size) == terminal["sum"])
            throw ValueError("Invalid report checksum")
        loop bytes.size {
            if NumGet(bytes.data, A_Index - 1, "UChar") == 0
                throw ValueError("Invalid NUL in report")
        }
        data := MM_ReadUtf8(bytes.data.Ptr, bytes.size)
    } else if !(MM_TextCrc(data) == terminal["sum"]) {
        throw ValueError("Invalid report checksum")
    }
    return MM_Result(data)
}

MM_DuplexInflate(text) {
    bytes := Base64Decode(text)
    if !bytes.Size || !(Base64Encode(bytes, bytes.Size) == text)
        throw ValueError("Invalid Base64")

    ; The Windows decoder can stop at a terminator or a full output buffer.
    ; Validate every token and the exact output length before calling it.
    offset := 0, size := 0
    while offset < bytes.Size {
        if offset + 2 > bytes.Size
            throw ValueError("Truncated LZNT1 header")
        header := NumGet(bytes, offset, "UShort"), offset += 2
        stop := offset + (header & 0xfff) + 1
        if (header & 0x7000) != 0x3000 || stop > bytes.Size
            throw ValueError("Invalid LZNT1 chunk")
        chunk := 0
        if header & 0x8000 {
            while offset < stop {
                flags := NumGet(bytes, offset, "UChar"), offset += 1
                if offset == stop
                    throw ValueError("Empty LZNT1 token group")
                loop 8 {
                    bit := A_Index - 1
                    if offset == stop {
                        if flags >> bit
                            throw ValueError("Missing LZNT1 token")
                        break
                    }
                    if flags & (1 << bit) {
                        if offset + 2 > stop
                            throw ValueError("Truncated LZNT1 reference")
                        token := NumGet(bytes, offset, "UShort"), offset += 2
                        bits := 12, boundary := 16
                        while chunk > boundary
                            bits -= 1, boundary *= 2
                        if (token >> bits) + 1 > chunk
                            throw ValueError("Invalid LZNT1 distance")
                        chunk += (token & ((1 << bits) - 1)) + 3
                    } else {
                        chunk += 1, offset += 1
                    }
                    if chunk > 4096 || size + chunk > MM_PayloadBytes
                        throw ValueError("LZNT1 output exceeds bounds")
                }
            }
        } else {
            chunk := stop - offset, offset := stop
        }
        size += chunk
        if size > MM_PayloadBytes || (offset < bytes.Size && chunk != 4096)
            throw ValueError("Invalid LZNT1 output length")
    }

    output := Buffer(size)
    actual := 0
    if DllCall("ntdll\RtlDecompressBuffer", "UShort", 2, "Ptr", output, "UInt", size,
        "Ptr", bytes, "UInt", bytes.Size, "UInt*", &actual, "UInt") || actual != size
        throw ValueError("Invalid LZNT1 payload")
    return {data: output, size: size}
}

class MM_DuplexTransport extends MM_Transport {
    Trace(message) {
        LogMessage("V12", message)
    }

    Start(wire) {
        bytes := MM_Utf8(wire)
        return DllCall("minimodem_simple\minimodem_simple_start_v12",
            "Ptr", bytes.data, "Int", 50, "UInt", MM_FrameTime, "CDecl Int")
    }

    Poll() {
        return DllCall("minimodem_simple\minimodem_simple_poll_v12", "CDecl Int")
    }

    Receive() {
        loop {
            age := 0
            size := DllCall("minimodem_simple\minimodem_simple_receive_v12",
                "Ptr", this.buffer, "Int", this.buffer.Size, "UInt*", &age, "CDecl Int")
            if size < 0
                throw MM_LinkError("Could not read the audio device.")
            if !size
                return false
            try {
                return {frame: MM_Decode(this.buffer, size, "be", 12), at: this.Now() - age}
            } catch ValueError {
                continue
            }
        }
    }
}

class MM_DuplexClient {
    __New(link) {
        this.link := link
        this.history := []
        this.controls := Map()
        this.tx := false
        this.running := false
        this.fault := false
    }

    Run(identity, fn, content) {
        if this.fault
            throw this.fault
        this.running := true
        try {
            return this.Exchange(identity, MM_DuplexBurst(identity, fn, content))
        } finally {
            this.running := false
        }
    }

    Exchange(identity, burst) {
        job := {id: identity, sum: burst.digest, accepted: false, endStarted: false,
            refusal: "", deadline: 0, count: 0, assembly: false, result: false,
            uploadCount: burst.frames.Length - 1, encoding: burst.encoding, attempt: 1, repair: 0}
        frames := burst.frames
        position := 1, ackAt := 0, sendFailed := false
        job.startedAt := this.link.Now()
        this.link.Trace(Format("id={} upload frames={} wire_bytes={} encoding={}",
            job.id, burst.frames.Length, burst.size, burst.encoding))
        this.link.Phase("Sending draft")
        loop {
            this.Drain(job)
            sent := this.FinishPlayback()
            now := this.link.Now()
            if sent && sent.upload && !job.accepted {
                if sent.code < 0 {
                    sendFailed := true, ackAt := now
                } else if sent.last {
                    sendFailed := false, ackAt := now + 13000
                }
            }
            if !this.tx {
                if job.result && (!this.controls.Count || this.fault) {
                    job.result["linkFailed"] := !!this.fault
                    return job.result
                }
                if this.fault
                    throw this.fault
                if job.refusal != "" {
                    this.link.Trace(Format("id={} {} elapsed_ms={}", job.id, job.refusal, now - job.startedAt))
                    throw Error(job.refusal == "busy" ? "The Pi is busy. Try again." : "The Pi rejected the draft.")
                }
                if !job.accepted && (job.repair || (ackAt && now >= ackAt)) {
                    if job.attempt >= MM_Attempts
                        throw Error(sendFailed ? "Could not play the draft after three attempts."
                            : "Upload admission timed out after three attempts.")
                    frames := burst.frames
                    if job.repair && !sendFailed {
                        frames := []
                        Loop job.uploadCount {
                            if job.repair & (1 << (A_Index - 1))
                                frames.Push(burst.frames[A_Index])
                        }
                        frames.Push(burst.frames[-1])
                        this.link.Trace(Format("id={} selecting upload repair missing={:08x}", job.id, job.repair))
                    }
                    job.attempt += 1, job.repair := 0, position := 1, ackAt := 0
                }
                if job.accepted && !job.result && now >= job.deadline {
                    if this.controls.Has(job.id)
                        this.controls.Delete(job.id)
                    throw Error(job.count ? "The Pi sent an incomplete report." : "Timed out waiting for the report.")
                }
                if !this.SendControl() && !job.accepted && position <= frames.Length && !ackAt {
                    last := position == frames.Length
                    code := this.Start(frames[position], true, last)
                    if code < 0
                        sendFailed := true, ackAt := now
                    else {
                        job.endStarted := job.endStarted || last
                        position += 1
                    }
                }
            }
            this.link.Pause(10)
        }
    }

    Idle() {
        if this.running || this.fault
            return
        try {
            this.Drain()
            this.FinishPlayback()
            if !this.tx && !this.fault
                this.SendControl()
        } catch MM_LinkError as problem {
            this.fault := problem
        }
    }

    Drain(job := false) {
        while packet := this.link.Receive() {
            frame := packet.frame
            if job && frame["id"] == job.id && !job.result {
                this.Handle(job, frame, packet.at)
            } else if frame["t"] == "end" {
                for record in this.history {
                    if record.expires > this.link.Now() && frame["id"] == record.id
                        && frame["n"] == record.count && frame["enc"] == record.encoding
                        && frame["sum"] == record.sum {
                        this.QueueAck(record.id, record.sum)
                        break
                    }
                }
            }
        }
    }

    Handle(job, frame, received) {
        kind := frame["t"]
        if job.refusal != "" || (job.accepted && received >= job.deadline)
            return
        if kind == "nack" {
            if !job.accepted && job.endStarted && job.attempt == 1 && !job.repair
                && frame["n"] == job.uploadCount && frame["enc"] == job.encoding && frame["sum"] == job.sum
                job.repair := Integer("0x" frame["missing"])
            return
        }
        if kind == "status" && frame["state"] != "processing" {
            if !job.accepted
                job.refusal := frame["state"]
            return
        }
        if !job.endStarted || ((kind == "ack" || kind == "status") && !(frame["sum"] == job.sum))
            return
        if !job.accepted {
            job.accepted := true
            this.link.Trace(Format("id={} admitted elapsed_ms={}", job.id, received - job.startedAt))
            job.deadline := received + MM_ReportWait + MM_DeliveryBudget(MM_MaxChunks)
            this.link.Phase("Waiting for report")
        }
        if kind == "status" && !job.count
            this.link.Phase("Pi is formatting the report")
        if kind != "data" && kind != "end"
            return
        if !job.count {
            job.count := frame["n"]
            job.deadline := Min(job.deadline, received + MM_DeliveryBudget(job.count))
            this.link.Phase("Receiving report")
        }
        if frame["n"] != job.count {
            job.assembly := false
            return
        }
        if kind == "data" {
            if !job.assembly
                job.assembly := MM_Assembly(job.count)
            try {
                job.assembly.Add(frame)
            } catch ValueError {
                job.assembly := false
            }
            return
        }
        if !job.assembly
            return
        if job.assembly.chunks.Count != job.count {
            missing := 0
            Loop job.count {
                if !job.assembly.chunks.Has(A_Index - 1)
                    missing |= 1 << (A_Index - 1)
            }
            wire := MM_Frame("nack", job.id, Map("n", job.count, "enc", frame["enc"],
                "sum", frame["sum"], "missing", Format("{:08x}", missing)), 12)
            this.QueueControl(job.id, wire)
            return
        }
        try {
            job.result := MM_DuplexResult(job.assembly, frame)
        } catch ValueError {
            job.assembly := false
            return
        }

        now := this.link.Now()
        this.link.Trace(Format("id={} result validated frames={} encoding={} elapsed_ms={}",
            job.id, job.count + 1, frame["enc"], now - job.startedAt))
        while this.history.Length && (this.history.Length >= 128 || this.history[1].expires <= now)
            this.history.RemoveAt(1)
        this.history.Push({id: job.id, count: job.count, encoding: frame["enc"],
            sum: frame["sum"], expires: now + 1800000})
        this.QueueAck(job.id, frame["sum"])
    }

    QueueAck(identity, digest) {
        this.QueueControl(identity, MM_Frame("ack", identity, Map("sum", digest), 12))
    }

    QueueControl(identity, wire) {
        if !this.tx || !(this.tx.wire == wire)
            this.controls[identity] := wire
    }

    SendControl() {
        for identity, wire in this.controls {
            this.controls.Delete(identity)
            this.Start(wire)
            return true
        }
        return false
    }

    Start(wire, upload := false, last := false) {
        code := this.link.Start(wire)
        if code == 0
            this.tx := {wire: wire, upload: upload, last: last, code: 0}
        return code
    }

    FinishPlayback() {
        if !this.tx
            return false
        code := this.link.Poll()
        if code == 1
            return false
        sent := this.tx, this.tx := false
        sent.code := code
        if code == -4
            this.fault := MM_LinkError("Playback could not be stopped. Restart the audio link.")
        return sent
    }
}

MM_DeliveryBudget(count) {
    return MM_Attempts * (7000 + MM_FrameTime * (count + 1) + 13000)
}
