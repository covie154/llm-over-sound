#Requires AutoHotkey v2.0
#Include "include/config.ahk"
#Include "include/logging.ahk"
#Include "include/dll_manager.ahk"
#Include "include/protocol_v11.ahk"
#Include "include/minimodem_client.ahk"
#Include "include/compression.ahk"
#Include "include/minimodem_duplex.ahk"

BenchLog(text) {
    time := Buffer(8)
    DllCall("GetSystemTimePreciseAsFileTime", "Ptr", time)
    stamp := NumGet(time, 0, "Int64") // 10000 - 11644473600000
    FileAppend(stamp " | " text Chr(10), "*")
}

FindBenchDevice(kind) {
    count := DllCall("minimodem_simple\minimodem_simple_get_" kind "_device_count", "Int")
    choices := []
    Loop count {
        name := StrGet(DllCall("minimodem_simple\minimodem_simple_get_" kind "_device_name",
            "Int", A_Index - 1, "Ptr"), "UTF-8")
        if InStr(name, "USB Audio CODEC")
            choices.Push({index: A_Index - 1, name: name})
    }
    if choices.Length != 1
        throw Error("USB Audio CODEC device count (" kind "): " choices.Length)
    return choices[1]
}

class BenchDuplex extends MM_DuplexTransport {
    __New() {
        super.__New(false)
        this.started := this.Now()
        this.ack := false
        this.dataFrames := 0
        this.endFrames := 0
        this.busyAt := 0
        this.busyOverlap := false
        this.playing := false
        this.processing := false
        this.droppedAck := false
        this.testFault := ""
        this.injected := false
        this.virtualSend := false
        this.resultAcks := 0
        this.validations := 0
        this.resultDataFrames := 0
        this.resultEndFrames := 0
        this.dropAck := false
    }

    Trace(text) {
        if InStr(text, " result validated ")
            this.validations += 1
        BenchLog(text)
    }

    Phase(text) {
        BenchLog("+" (this.Now() - this.started) " ms | " text)
    }

    Receive() {
        packet := super.Receive()
        if packet {
            kind := packet.frame["t"]
            if kind == "data"
                this.resultDataFrames += 1
            else if kind == "end"
                this.resultEndFrames += 1
            if kind == "ack" {
                if this.dropAck && !this.droppedAck {
                    this.droppedAck := true
                    BenchLog("Injected lost upload ACK " packet.frame["id"])
                    return super.Receive()
                }
                this.ack := packet.frame["id"]
                BenchLog("+" (packet.at - this.started) " ms | RX ACK " this.ack)
            } else if kind == "status" {
                state := packet.frame["state"]
                this.processing := this.processing || state == "processing"
                if state == "busy" {
                    this.busyAt := packet.at - this.started
                    this.busyOverlap := this.playing
                }
                BenchLog("+" (packet.at - this.started) " ms | RX " state " " packet.frame["id"]
                    " | Windows playing=" this.playing)
            }
        }
        return packet
    }

    Start(wire) {
        frame := MM_ReadJson(SubStr(StrSplit(wire, Chr(9))[1], 2))
        kind := frame["t"]
        if kind == "ack"
            this.resultAcks += 1
        if !this.injected && ((kind == "data" && frame["i"] == 1
            && (this.testFault == "drop-upload" || this.testFault == "corrupt-upload"))
            || (kind == "ack" && this.testFault == "lost-result-ack")) {
            this.injected := true
            BenchLog("Injected " this.testFault " " frame["id"])
            if this.testFault == "corrupt-upload" {
                wire := SubStr(wire, 1, -2) "." Chr(10)
            } else {
                this.virtualSend := true
                this.dataFrames += kind == "data"
                return 0
            }
        }
        outcome := super.Start(wire)
        if outcome == 0 {
            this.playing := true
            this.dataFrames += frame["t"] == "data"
            this.endFrames += frame["t"] == "end"
        }
        return outcome
    }

    Poll() {
        if this.virtualSend {
            this.virtualSend := false
            return 0
        }
        outcome := super.Poll()
        if outcome != 1
            this.playing := false
        return outcome
    }
}

MakePage() {
    content := ""
    Loop 50
        content .= Format("Segment {} shows preserved contour and uniform enhancement across the sampled region.", A_Index)
            . (Mod(A_Index, 5) == 0 ? Chr(10) : " ")
    return RTrim(content, " " Chr(10))
}

RunEcho(test) {
    link := BenchDuplex()
    identity := MM_Id()
    draft := (test == "short" || test == "ackloss" || test == "error") ? 'Synthetic wired bench "UTF-8": 12 ' Chr(0xd7) ' 8 mm, ' Chr(0x53f3) Chr(10) 'second line.' : MakePage()
    client := MM_DuplexClient(link)
    link.testFault := test
    fn := test == "drop-result" || test == "corrupt-result" ? test : "report"
    BenchLog("START " test " | id=" identity " | draft bytes=" MM_Utf8(draft).size " words=" StrSplit(RegExReplace(draft, "\s+", " "), " ").Length)
    if test == "plain" || test == "corrupt-upload"
        result := client.Exchange(identity, MM_DuplexBurst(identity, fn, draft, false))
    else
        result := client.Run(identity, fn, draft)
    if (test == "ackloss" ? !link.droppedAck : !(link.ack == identity))
        throw Error("Expected a matching upload ACK.")
    expectedStatus := test == "error" ? "E" : "S"
    expectedText := "Processed function " fn " with content: " draft
    if result["linkFailed"] || result["st"] != expectedStatus || result["ct"] !== expectedText
        throw Error("Result status, content or local ACK playback failed.")
    if test == "lost-result-ack" {
        waitDeadline := link.Now() + 30000
        while link.Now() < waitDeadline && (link.resultAcks < 2 || client.tx) {
            client.Idle()
            Sleep(10)
        }
        if link.resultAcks != 2 || link.validations != 1
            throw Error("Result ACK replay or deduplication failed.")
    }
    if (test == "drop-upload" || test == "corrupt-upload") && (!link.injected || link.endFrames != 2)
        throw Error("Upload fault did not exercise a replay.")
    if (test == "drop-result" || test == "corrupt-result") && link.resultEndFrames != 2
        throw Error("Result fault did not exercise a replay.")
    BenchLog(Format("PASS {} id={} elapsed_ms={} upload_data={} upload_end={} result_data={} result_end={} result_acks={} validations={}",
        test, identity, link.Now() - link.started, link.dataFrames, link.endFrames, link.resultDataFrames,
        link.resultEndFrames, link.resultAcks, link.validations))
    Sleep(350)
}

RunBusy() {
    link := BenchDuplex()
    first := MM_Id()
    firstBurst := MM_DuplexBurst(first, "hold", "Synthetic long-running job")
    for wire in firstBurst.frames {
        if link.Start(wire) != 0
            throw Error("Could not prime the busy test.")
        while (outcome := link.Poll()) == 1
            Sleep(10)
        if outcome != 0
            throw Error("Priming transmission failed.")
    }
    deadline := link.Now() + 4000
    while link.Now() < deadline && !(link.ack == first) {
        link.Receive()
        Sleep(10)
    }
    if !(link.ack == first)
        throw Error("Busy test priming ACK missing.")
    contender := MM_Id()
    link.started := link.Now()
    link.dataFrames := 0
    link.endFrames := 0
    burst := MM_DuplexBurst(contender, "report", MakePage(), false)
    try {
        MM_DuplexClient(link).Exchange(contender, burst)
        throw Error("Expected early busy but received a result.")
    } catch Error as failure {
        if !InStr(failure.Message, "Pi is busy")
            throw failure
    }
    if !link.processing || !link.busyAt || !link.busyOverlap || link.dataFrames >= burst.frames.Length - 1 || link.endFrames
        throw Error("Busy did not interrupt an active multi-frame upload.")
    BenchLog(Format("PASS busy id={} busy_ms={} stopped_data={}/{} end_sent={} overlap={}",
        contender, link.busyAt, link.dataFrames, burst.frames.Length - 1, link.endFrames, link.busyOverlap))
}

code := 0
try {
    trialDll := EnvGet("MM_TEST_DLL_2400")
    minimodemDll := DllCall("LoadLibrary", "Str", trialDll, "Ptr")
    if !minimodemDll
        throw Error("Load 2400-baud DLL failed (" A_LastError ").")
    BenchLog("Experimental 2400 baud. TX 1800/3800 Hz. RX 6600/8600 Hz.")
    speaker := FindBenchDevice("playback")
    mic := FindBenchDevice("capture")
    BenchLog(Format("Windows WinMM output {}: {} | input {}: {} | AHK {}",
        speaker.index, speaker.name, mic.index, mic.name, A_AhkVersion))
    if DllCall("minimodem_simple\minimodem_simple_init_v12",
        "Int", speaker.index, "Int", mic.index, "Int", 0, "CDecl Int") < 0
        throw Error("Audio initialization failed: " GetMinimodemError())
    isInitialized := true
    for scenario in A_Args {
        if scenario == "busy"
            RunBusy()
        else
            RunEcho(scenario)
    }
} catch Error as problem {
    FileAppend("FAIL: " problem.Message Chr(10) problem.Stack Chr(10), "**")
    code := 1
} finally {
    if isInitialized
        DllCall("minimodem_simple\minimodem_simple_cleanup", "CDecl")
    UnloadMinimodemDll()
}
ExitApp(code)