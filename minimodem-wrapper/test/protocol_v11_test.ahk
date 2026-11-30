#Requires AutoHotkey v2.0
#Include "../../AHK/include/config.ahk"
#Include "../../AHK/include/logging.ahk"
#Include "../../AHK/include/protocol_v11.ahk"
#Include "../../AHK/include/minimodem_client.ahk"

Check(condition, label) {
    if !condition
        throw Error(label)
}

CheckFixtures() {
    input := FileRead(A_ScriptDir "\protocol_v11_vectors.tsv", "UTF-8")
    for line in StrSplit(Trim(input, Chr(13) Chr(10)), Chr(10), Chr(13)) {
        fields := StrSplit(line, Chr(9))
        wire := MM_Wire(fields[1])
        bytes := MM_Utf8(wire)
        Check(bytes.size == Integer(fields[3]), "fixture byte length")
        Check(SubStr(wire, -9, 8) == fields[2], "fixture checksum")
        body := MM_ReadJson(fields[1])
        Check(MM_Decode(bytes.data, bytes.size, body["src"])["t"] == body["t"], "fixture decoding")
    }
    id := "0123456789abcdef0123456789abcdef"
    report := StrRepeat('12 "mm"' Chr(10) Chr(0x1fac1) Chr(0x53f3), 120)
    burst := MM_Upload(id, "report", report)
    joined := ""
    for part in StrSplit(RTrim(burst.wire, Chr(10)), Chr(10)) {
        bytes := MM_Utf8(part Chr(10))
        Check(bytes.size <= MM_FrameBytes, "upload frame byte limit")
        field := MM_Decode(bytes.data, bytes.size, "fe")
        if field["t"] == "data"
            joined .= field["ct"]
    }
    Check(MM_ReadJson(joined)["ct"] == report, "supplementary Unicode and escaped text")
    Check(MM_ReadJson('{"x":"\ud83e\udec1"}')["x"] == Chr(0x1fac1), "escaped surrogate pair")
    try {
        MM_ReadJson('{"x":1,"x":2}')
        throw Error("Duplicate fields accepted")
    } catch ValueError {
    }
}

StrRepeat(value, count) {
    result := ""
    Loop count
        result .= value
    return result
}

class FakeLink {
    __New(silent := false) {
        this.time := 0
        this.queue := []
        this.uploads := 0
        this.polls := 0
        this.fetches := 0
        this.acks := 0
        this.silent := silent
        this.content := "Valid report " Chr(0x53f3)
        this.payload := MM_Json(Map("st", "S", "ct", this.content))
        this.digest := MM_TextCrc(this.payload)
    }
    Now() {
        return this.time
    }
    Pause(ms) {
        this.time += Max(0, ms)
    }
    Phase(text) {
    }
    Send(wire, budget) {
        last := ""
        for line in StrSplit(RTrim(wire, Chr(10)), Chr(10))
            last := StrSplit(line, Chr(9))[1]
        sent := MM_ReadJson(SubStr(last, 2))
        id := sent["id"]
        this.time += 100
        switch sent["t"], true {
        case "end":
            this.uploads += 1
            if this.uploads == 2 && !this.silent {
                this.Push(Map("t", "ack", "id", "a" id, "sum", sent["sum"]), 320)
                this.Push(Map("t", "ack", "id", id, "sum", sent["sum"]), 480)
            }
        case "poll":
            this.polls += 1
            if this.polls == 1
                this.Push(Map("t", "status", "id", id, "state", "pending"), 400)
            else
                this.Push(Map("t", "status", "id", id, "state", "ready", "n", 2, "sum", this.digest), 400)
        case "get":
            this.fetches += 1
            if this.fetches == 2 {
                last := Map("t", "data", "id", id, "n", 2, "i", 1, "ct", SubStr(this.payload, 8))
                this.Push(last, 350)
                this.Push(last, 450)
                this.Push(Map("t", "data", "id", id, "n", 2, "i", 0, "ct", SubStr(this.payload, 1, 7)), 550)
            }
            this.Push(Map("t", "end", "id", id, "n", 2, "sum", this.digest), 650)
        case "ack":
            this.acks += 1
            Check(sent["sum"] == this.digest, "wrong result ACK")
        }
        return 0
    }
    Push(frame, after) {
        this.queue.Push({frame: frame, at: this.time + after})
    }
    Receive() {
        if this.queue.Length && this.queue[1].at <= this.time
            return this.queue.RemoveAt(1)
        return false
    }
}

CheckExchange() {
    id := "0123456789abcdef0123456789abcdef"
    link := FakeLink()
    result := MM_Client(link).Run(id, "report", "Draft")
    Check(result["ct"] == link.content, "missing valid result")
    Check(link.uploads == 2 && link.polls == 2 && link.fetches == 2 && link.acks == 1, "incorrect exchange counts")
    silent := FakeLink(true)
    try {
        MM_Client(silent).Run(id, "report", "lost")
        throw Error("Silent transfer completed unexpectedly")
    } catch Error as problem {
        Check(InStr(problem.Message, "Upload failed") && silent.uploads == 3, "failed retry bound")
    }
}

try {
    CheckFixtures()
    CheckExchange()
    FileAppend("AutoHotkey v1.1 fixtures and simulated exchange passed." Chr(10), "*")
    ExitApp(0)
} catch Error as problem {
    FileAppend(problem.Message Chr(10) problem.Stack Chr(10), "**")
    ExitApp(1)
}
