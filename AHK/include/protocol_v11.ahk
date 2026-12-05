#Requires AutoHotkey v2.0

; These are the protocol v1.1 limits, not the legacy chunking settings.
global MM_FrameBytes := 511
global MM_PayloadBytes := 8192
global MM_MaxChunks := 32
global MM_Guard := 300
global MM_StartBudget := 1000
global MM_FrameTime := 6000
global MM_Attempts := 3
global MM_PollInterval := 2000
global MM_ReportWait := 180000

MM_Utf8(text) {
    if (text == "")
        return {data: Buffer(1, 0), size: 0}
    length := StrLen(text)
    size := DllCall("WideCharToMultiByte", "UInt", 65001, "UInt", 0x80,
        "WStr", text, "Int", length, "Ptr", 0, "Int", 0, "Ptr", 0, "Ptr", 0, "Int")
    if !size
        throw ValueError("Invalid Unicode text")
    data := Buffer(size + 1, 0)
    if !DllCall("WideCharToMultiByte", "UInt", 65001, "UInt", 0x80, "WStr", text,
        "Int", length, "Ptr", data, "Int", size, "Ptr", 0, "Ptr", 0, "Int")
        throw ValueError("Could not encode UTF-8")
    return {data: data, size: size}
}

MM_ReadUtf8(ptr, size) {
    length := DllCall("MultiByteToWideChar", "UInt", 65001, "UInt", 8,
        "Ptr", ptr, "Int", size, "Ptr", 0, "Int", 0, "Int")
    if !length
        throw ValueError("Invalid UTF-8")
    data := Buffer((length + 1) * 2, 0)
    if !DllCall("MultiByteToWideChar", "UInt", 65001, "UInt", 8,
        "Ptr", ptr, "Int", size, "Ptr", data, "Int", length, "Int")
        throw ValueError("Could not decode UTF-8")
    return StrGet(data, length, "UTF-16")
}

MM_Crc(ptr, size) {
    return Format("{:08x}", DllCall("ntdll\RtlComputeCrc32", "UInt", 0, "Ptr", ptr, "UInt", size, "UInt"))
}

MM_TextCrc(text) {
    bytes := MM_Utf8(text)
    return MM_Crc(bytes.data, bytes.size)
}

MM_Quote(text) {
    text := StrReplace(StrReplace(text, "\", "\\"), '"', '\"')
    pos := 1
    while (pos := RegExMatch(text, "[\x01-\x1f]", &hit, pos)) {
        text := SubStr(text, 1, pos - 1) Format("\u{:04x}", Ord(hit[0])) SubStr(text, pos + 1)
        pos += 6
    }
    return '"' text '"'
}

MM_Json(obj) {
    body := ""
    for key, val in obj
        body .= (body == "" ? "" : ",") MM_Quote(key) ":" (Type(val) == "Integer" ? val : MM_Quote(val))
    return "{" body "}"
}

MM_Unquote(token) {
    text := SubStr(token, 2, -1)
    if !InStr(text, "\")
        return text
    static simple := Map('"', '"', "\", "\", "/", "/", "b", Chr(8), "f", Chr(12),
        "n", Chr(10), "r", Chr(13), "t", Chr(9))
    pos := 1, result := ""
    while (offset := RegExMatch(text, '\\(?:u[0-9a-fA-F]{4}|.)', &hit, pos)) {
        result .= SubStr(text, pos, offset - pos)
        pos := offset + StrLen(hit[0])
        code := SubStr(hit[0], 2, 1)
        if code != "u" {
            result .= simple[code]
            continue
        }
        scalar := Integer("0x" SubStr(hit[0], 3))
        if scalar >= 0xd800 && scalar <= 0xdbff {
            if !RegExMatch(SubStr(text, pos, 6), '^\\u([0-9a-fA-F]{4})$', &low)
                throw ValueError("Unpaired JSON surrogate")
            tail := Integer("0x" low[1])
            if tail < 0xdc00 || tail > 0xdfff
                throw ValueError("Unpaired JSON surrogate")
            scalar := 0x10000 + (scalar - 0xd800) * 0x400 + tail - 0xdc00
            pos += 6
        } else if (scalar >= 0xdc00 && scalar <= 0xdfff) || scalar == 0 {
            throw ValueError("Unsupported JSON scalar")
        }
        result .= Chr(scalar)
    }
    return result SubStr(text, pos)
}

; The wire and application schemas contain only a flat object with strings and integers.
MM_ReadJson(body) {
    static quoted := '"[^"\\\x00-\x1f]*+(?:\\(?:["\\/bfnrt]|u[0-9a-fA-F]{4})[^"\\\x00-\x1f]*+)*+"'
    static pair := "\G[\x20\x09\x0a\x0d]*(" quoted ")[\x20\x09\x0a\x0d]*:[\x20\x09\x0a\x0d]*("
        . quoted "|-?(?:0|[1-9][0-9]*))[\x20\x09\x0a\x0d]*([,}])"
    if !RegExMatch(body, "^[\x20\x09\x0a\x0d]*\{", &start)
        throw ValueError("Expected object")
    pos := StrLen(start[0]) + 1
    obj := Map()
    loop {
        if !RegExMatch(body, pair, &item, pos)
            throw ValueError("Invalid JSON field")
        key := MM_Unquote(item[1])
        if obj.Has(key)
            throw ValueError("Duplicate JSON key")
        obj[key] := SubStr(item[2], 1, 1) == '"' ? MM_Unquote(item[2]) : Integer(item[2])
        pos += StrLen(item[0])
        if item[3] == "}"
            break
    }
    if !RegExMatch(body, "\G[\x20\x09\x0a\x0d]*\z", , pos)
        throw ValueError("Unexpected data after JSON")
    return obj
}

MM_Wire(body, enforceLimit := true) {
    bytes := MM_Utf8(body)
    if enforceLimit && bytes.size + 11 > MM_FrameBytes
        throw ValueError("Frame exceeds wire byte limit")
    return Chr(30) body Chr(9) MM_Crc(bytes.data, bytes.size) Chr(10)
}

MM_Frame(kind, identity, fields := unset, version := 11) {
    frame := Map("v", version, "t", kind, "id", identity, "src", "fe")
    if IsSet(fields) {
        for key, val in fields
            frame[key] := val
    }
    return MM_Wire(MM_Json(frame))
}

MM_Decode(buffer, size, peer := "be", version := 11) {
    if size <= 11 || size > MM_FrameBytes || NumGet(buffer, 0, "UChar") != 30
        || NumGet(buffer, size - 1, "UChar") != 10 || NumGet(buffer, size - 10, "UChar") != 9
        throw ValueError("Invalid wire boundaries")
    bodySize := size - 11
    loop bodySize {
        if NumGet(buffer, A_Index, "UChar") < 32
            throw ValueError("Invalid wire control byte")
    }
    crc := StrGet(buffer.Ptr + size - 9, 8, "CP0")
    if !(crc == MM_Crc(buffer.Ptr + 1, bodySize))
        throw ValueError("Invalid frame checksum")
    frame := MM_ReadJson(MM_ReadUtf8(buffer.Ptr + 1, bodySize))
    MM_CheckFrame(frame, peer, version)
    return frame
}

MM_CheckFrame(frame, peer, version := 11) {
    for key in ["v", "src", "id", "t"] {
        if !frame.Has(key)
            throw ValueError("Missing frame field")
    }
    if Type(frame["v"]) != "Integer" || frame["v"] != version || !(frame["src"] == peer)
        || Type(frame["id"]) != "String" || !RegExMatch(frame["id"], "^[0-9a-f]{32}\z")
        throw ValueError("Invalid version, sender, or ID")
    expected := []
    switch frame["t"], true {
    case "ack":
        expected := ["sum"]
    case "nack":
        if version != 12
            throw ValueError("Unexpected repair request")
        expected := ["n", "enc", "sum", "missing"]
    case "poll":
        if version != 11 || peer != "fe"
            throw ValueError("Unexpected poll sender")
    case "get":
        if version != 11 || peer != "fe"
            throw ValueError("Unexpected get sender")
        expected := ["n", "sum"]
    case "end":
        expected := version == 12 ? ["n", "enc", "sum"] : ["n", "sum"]
    case "data":
        expected := ["i", "n", "ct"]
    case "status":
        if peer != "be"
            throw ValueError("Unexpected status sender")
        if !frame.Has("state")
            throw ValueError("Missing status")
        if version == 12 {
            if !RegExMatch(frame["state"], "^(busy|invalid_upload|processing)\z")
                throw ValueError("Invalid status")
            expected := frame["state"] == "processing" ? ["state", "sum"] : ["state"]
        } else {
            if !RegExMatch(frame["state"], "^(pending|ready|unknown|busy)\z")
                throw ValueError("Invalid status")
            expected := frame["state"] == "ready" ? ["state", "n", "sum"] : ["state"]
        }
    default:
        throw ValueError("Unexpected frame type")
    }
    if frame.Count != 4 + expected.Length
        throw ValueError("Unexpected frame fields")
    for key in expected {
        if !frame.Has(key)
            throw ValueError("Missing " key)
    }
    if frame.Has("n") && (Type(frame["n"]) != "Integer" || frame["n"] < 1 || frame["n"] > MM_MaxChunks)
        throw ValueError("Invalid chunk count")
    if frame.Has("sum") && (Type(frame["sum"]) != "String" || !RegExMatch(frame["sum"], "^[0-9a-f]{8}\z"))
        throw ValueError("Invalid message checksum")
    if frame.Has("enc") && !(frame["enc"] == "utf8" || frame["enc"] == "lznt1-b64")
        throw ValueError("Invalid encoding")
    if frame.Has("missing") {
        mask := frame["missing"]
        if Type(mask) != "String" || !RegExMatch(mask, "^[0-9a-f]{8}\z")
            throw ValueError("Invalid missing-chunk mask")
        missing := Integer("0x" mask)
        if missing <= 0 || missing >= (1 << frame["n"]) - 1
            throw ValueError("Invalid missing-chunk mask")
    }
    if frame.Has("i") && (Type(frame["i"]) != "Integer" || frame["i"] < 0 || frame["i"] >= frame["n"]
        || Type(frame["ct"]) != "String" || frame["ct"] == "")
        throw ValueError("Invalid data frame")
}

MM_Id() {
    bytes := Buffer(16)
    if DllCall("bcrypt\BCryptGenRandom", "Ptr", 0, "Ptr", bytes, "UInt", 16, "UInt", 2, "Int")
        throw Error("Could not generate a request ID")
    id := ""
    Loop 16
        id .= Format("{:02x}", NumGet(bytes, A_Index - 1, "UChar"))
    return id
}

MM_Upload(identity, fn, content) {
    payload := MM_Json(Map("fn", fn, "ct", content))
    bytes := MM_Utf8(payload)
    if bytes.size > MM_PayloadBytes
        throw ValueError("Draft exceeds the transport size limit")
    digest := MM_Crc(bytes.data, bytes.size)
    frames := MM_DataFrames(identity, payload, 11)
    wire := ""
    for frame in frames
        wire .= frame
    wire .= MM_Frame("end", identity, Map("n", frames.Length, "sum", digest))
    return {wire: wire, count: frames.Length + 1, digest: digest}
}

MM_DataFrames(identity, payload, version) {
    boundaries := [1], position := 1
    while position <= StrLen(payload) {
        unit := Ord(SubStr(payload, position, 1))
        position += (unit >= 0xd800 && unit <= 0xdbff) ? 2 : 1
        boundaries.Push(position)
    }
    chunks := [], cursor := 1
    while cursor < boundaries.Length {
        if chunks.Length == MM_MaxChunks
            throw ValueError("Draft exceeds the transport chunk limit")
        low := cursor + 1, high := Min(cursor + MM_FrameBytes, boundaries.Length)
        while low <= high {
            candidate := (low + high) // 2
            slice := SubStr(payload, boundaries[cursor], boundaries[candidate] - boundaries[cursor])
            try {
                MM_Frame("data", identity, Map("i", chunks.Length, "n", MM_MaxChunks, "ct", slice), version)
                low := candidate + 1
            } catch ValueError {
                high := candidate - 1
            }
        }
        if high == cursor
            throw ValueError("Unable to fit a character into a frame")
        chunks.Push(SubStr(payload, boundaries[cursor], boundaries[high] - boundaries[cursor]))
        cursor := high
    }
    frames := []
    for index, slice in chunks
        frames.Push(MM_Frame("data", identity, Map("i", index - 1, "n", chunks.Length, "ct", slice), version))
    return frames
}

class MM_Assembly {
    __New(count) {
        this.count := count
        this.chunks := Map()
        this.size := 0
    }

    Add(frame) {
        index := frame["i"], content := frame["ct"]
        if frame["n"] != this.count || (this.chunks.Has(index) && !(this.chunks[index] == content))
            throw ValueError("Conflicting chunks")
        if !this.chunks.Has(index) {
            this.size += MM_Utf8(content).size
            if this.size > MM_PayloadBytes
                throw ValueError("Result exceeds byte limit")
            this.chunks[index] := content
        }
    }

    Assembled() {
        if this.chunks.Count != this.count
            throw ValueError("Incomplete report")
        payload := ""
        Loop this.count
            payload .= this.chunks[A_Index - 1]
        return payload
    }

    Finish(sum) {
        payload := this.Assembled()
        if !(MM_TextCrc(payload) == sum)
            throw ValueError("Invalid report checksum")
        return MM_Result(payload)
    }
}

MM_Result(payload) {
    result := MM_ReadJson(payload)
    if result.Count != 2 || !result.Has("ct") || !result.Has("st") || Type(result["ct"]) != "String"
        || !(result["st"] == "S" || result["st"] == "E")
        throw ValueError("Invalid report payload")
    return result
}
