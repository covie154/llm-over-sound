#Requires AutoHotkey v2.0
#Include "../../AHK/include/config.ahk"
#Include "../../AHK/include/logging.ahk"
#Include "../../AHK/include/protocol_v11.ahk"
#Include "../../AHK/include/minimodem_client.ahk"
#Include "../../AHK/include/compression.ahk"
#Include "../../AHK/include/minimodem_duplex.ahk"

Check(condition, label) {
    if !condition
        throw Error(label)
}

Repeat(text, count) {
    result := ""
    loop count
        result .= text
    return result
}

CheckCodec() {
    input := FileRead(A_ScriptDir "\protocol_v12_vectors.tsv", "UTF-8")
    for line in StrSplit(Trim(input, Chr(13) Chr(10)), Chr(10), Chr(13)) {
        fields := StrSplit(line, Chr(9))
        bytes := MM_Utf8(MM_Wire(fields[1]))
        Check(bytes.size == Integer(fields[3]), "wire length")
        Check(StrGet(bytes.data.Ptr + bytes.size - 9, 8, "CP0") == fields[2], "wire CRC")
        frame := MM_ReadJson(fields[1])
        Check(MM_Decode(bytes.data, bytes.size, frame["src"], 12)["t"] == frame["t"], "wire decode")
    }

    raw := Repeat("0123456789abcdef", 260) " " Chr(215) " right"
    packed := "FLAAMDEyMzQ1NjcAODlhYmNkZWYB7f8esAAwMTIzNDU2NwA4OWFiY2RlZgEt8CDDlyByaWcAaHQ="
    bytes := MM_DuplexInflate(packed)
    Check(MM_ReadUtf8(bytes.data.Ptr, bytes.size) == raw, "Python LZNT1 on Windows")
    bytes := MM_Utf8(raw)
    repacked := MM_DuplexInflate(CompressBytes(bytes.data, bytes.size))
    Check(MM_ReadUtf8(repacked.data.Ptr, repacked.size) == raw, "Windows LZNT1 round trip")
    malformed := Base64Decode(packed), trailing := Buffer(malformed.Size + 2, 0)
    DllCall("RtlMoveMemory", "Ptr", trailing, "Ptr", malformed, "UPtr", malformed.Size)
    try {
        MM_DuplexInflate(Base64Encode(trailing, trailing.Size))
        throw Error("Trailing compressed input accepted")
    } catch ValueError {
    }

    id := "0123456789abcdef0123456789abcdef"
    text := Repeat("Measured " Chr(0x53f3) " " Chr(0x1fac1) Chr(10), 120)
    burst := MM_DuplexBurst(id, "report", text)
    Check(burst.encoding == "lznt1-b64", "beneficial compression")
    Check(burst.size < MM_DuplexBurst(id, "report", text, false).size, "wire savings")
    Check(MM_DuplexBurst(id, "report", "hi").encoding == "utf8", "short payload remains plain")

    for text in [Repeat("a", 8174), Repeat('"\', 2043), Repeat(Chr(10) "x", 1167)] {
        application := MM_Json(Map("st", "S", "ct", text))
        Check(MM_Utf8(application).size <= MM_PayloadBytes, "long fixture fits payload cap")
        Check(MM_Result(application)["ct"] == text, "long JSON report and escapes")
    }
}

class FakeDuplexLink {
    __New(busy := false) {
        this.busy := busy
        this.time := 10
        this.doneAt := 0
        this.queue := []
        this.uploadFrames := 0
        this.ackAttempts := 0
        this.phases := []
        this.content := "Report " Chr(0x53f3) Chr(0x1fac1)
    }

    Now() {
        return this.time
    }

    Pause(ms) {
        this.time += ms
    }

    Trace(message) {
    }

    Phase(text) {
        this.phases.Push(text)
    }

    Start(wire) {
        Check(!this.doneAt, "overlapping TX")
        this.doneAt := this.time + 100
        bytes := MM_Utf8(wire)
        frame := MM_Decode(bytes.data, bytes.size, "fe", 12)
        id := frame["id"]
        switch frame["t"] {
        case "data":
            this.uploadFrames += 1
            if this.busy
                this.Enqueue(Map("id", id, "t", "status", "state", "busy"), 30)
        case "end":
            payload := MM_Json(Map("st", "S", "ct", this.content))
            this.terminal := Map("id", id, "t", "end", "n", 2, "enc", "utf8", "sum", MM_TextCrc(payload))
            ; Lose the upload ACK and one result chunk on the first burst.
            this.Enqueue(Map("id", id, "t", "data", "i", 1, "n", 2, "ct", SubStr(payload, 11)), 300)
            this.Enqueue(this.terminal, 400)
            this.Enqueue(Map("id", id, "t", "data", "i", 0, "n", 2, "ct", SubStr(payload, 1, 10)), 14000)
            this.Enqueue(this.terminal, 14100)
        case "ack":
            Check(frame["sum"] == this.terminal["sum"], "result ACK checksum")
            this.ackAttempts += 1
        }
        return 0
    }

    Poll() {
        if this.Now() < this.doneAt
            return 1
        this.doneAt := 0
        return 0
    }

    Enqueue(frame, delay) {
        frame["v"] := 12, frame["src"] := "be"
        this.queue.Push({frame: frame, at: this.Now() + delay})
    }

    Receive() {
        if this.queue.Length && this.queue[1].at <= this.Now()
            return this.queue.RemoveAt(1)
        return false
    }
}

CheckExchange() {
    id := "0123456789abcdef0123456789abcdef"
    link := FakeDuplexLink()
    client := MM_DuplexClient(link)
    result := client.Run(id, "report", "Synthetic draft")
    Check(result["ct"] == link.content && link.ackAttempts == 1, "pushed report after lost upload ACK")
    link.Enqueue(link.terminal, 0)
    client.Idle()
    link.Pause(100)
    client.Idle()
    Check(link.ackAttempts == 2, "re-acknowledge duplicate while idle")

    busy := FakeDuplexLink(true)
    client := MM_DuplexClient(busy)
    draft := Repeat("Synthetic uncompressed draft. ", 120)
    try {
        client.Exchange(id, MM_DuplexBurst(id, "report", draft, false))
        throw Error("Busy upload unexpectedly completed")
    } catch Error as problem {
        Check(InStr(problem.Message, "Pi is busy"), problem.Message)
    }
    Check(busy.uploadFrames == 1 && !busy.doneAt, "early busy stops before the next frame")
}

class FakeRepairLink extends FakeDuplexLink {
    __New(loseRepair := false) {
        super.__New()
        this.loseRepair := loseRepair
        this.bursts := []
        this.indices := []
        this.repairRequests := 0
    }

    Start(wire) {
        Check(!this.doneAt, "overlapping repair TX")
        this.doneAt := this.time + 100
        bytes := MM_Utf8(wire)
        frame := MM_Decode(bytes.data, bytes.size, "fe", 12)
        id := frame["id"]
        switch frame["t"] {
        case "data":
            this.indices.Push(frame["i"])
        case "end":
            this.bursts.Push(this.indices)
            this.indices := []
            if this.bursts.Length == 1 || (this.bursts.Length == 2 && this.loseRepair) {
                this.Enqueue(Map("t", "nack", "id", id, "n", frame["n"],
                    "enc", frame["enc"], "sum", "00000000", "missing", "00000001"), 20)
                this.Enqueue(Map("t", "nack", "id", id, "n", frame["n"],
                    "enc", frame["enc"], "sum", frame["sum"], "missing", "00000002"), 40)
            } else {
                this.Enqueue(Map("t", "ack", "id", id, "sum", frame["sum"]), 120)
                payload := MM_Json(Map("st", "S", "ct", this.content))
                this.firstChunk := SubStr(payload, 1, 10)
                this.terminal := Map("id", id, "t", "end", "n", 2, "enc", "utf8", "sum", MM_TextCrc(payload))
                this.Enqueue(Map("id", id, "t", "data", "i", 1, "n", 2, "ct", SubStr(payload, 11)), 160)
                this.Enqueue(this.terminal, 180)
            }
        case "nack":
            Check(frame["missing"] == "00000001" && frame["sum"] == this.terminal["sum"], "result NACK tracks the missing chunk")
            this.repairRequests += 1
            this.Enqueue(Map("id", id, "t", "data", "i", 0, "n", 2, "ct", this.firstChunk), 40)
            this.Enqueue(this.terminal, 60)
        case "ack":
            this.ackAttempts += 1
        }
        return 0
    }
}

CheckSelectiveExchange() {
    id := "0123456789abcdef0123456789abcdef"
    burst := MM_DuplexBurst(id, "report", Repeat("Synthetic uncompressed draft. ", 120), false)
    for loseRepair in [false, true] {
        link := FakeRepairLink(loseRepair)
        result := MM_DuplexClient(link).Exchange(id, burst)
        Check(result["ct"] == link.content && link.ackAttempts == 1, "selective result reconstructed and acknowledged")
        Check(link.repairRequests == 1, "one result repair request")
        Check(link.bursts.Length == (loseRepair ? 3 : 2), "bounded upload repair attempts")
        Check(link.bursts[1].Length == burst.frames.Length - 1, "initial upload sends all chunks")
        Check(link.bursts[2].Length == 1 && link.bursts[2][1] == 1, "upload repeats only the requested chunk")
        if loseRepair
            Check(link.bursts[3].Length == link.bursts[1].Length, "failed repair falls back to full replay")
    }
}

try {
    CheckCodec()
    CheckExchange()
    CheckSelectiveExchange()
    FileAppend("v1.2 wire, compression, and fake full-duplex exchange passed." Chr(10), "*")
    ExitApp(0)
} catch Error as failure {
    FileAppend(failure.Message " at line " failure.Line Chr(10) failure.Stack Chr(10), "**")
    ExitApp(1)
}
