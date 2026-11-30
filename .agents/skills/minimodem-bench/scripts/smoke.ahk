#Requires AutoHotkey v2.0
#Include "../../../../AHK/include/config.ahk"
#Include "../../../../AHK/include/logging.ahk"
#Include "../../../../AHK/include/dll_manager.ahk"
#Include "../../../../AHK/include/protocol_v11.ahk"
#Include "../../../../AHK/include/minimodem_client.ahk"

global LOG_ENABLED := false

BenchLog(text) {
    FileAppend(text Chr(10), "*")
}

FindDevice(kind, match) {
    count := DllCall("minimodem_simple\minimodem_simple_get_" kind "_device_count", "Int")
    devices := []
    Loop count {
        name := StrGet(DllCall("minimodem_simple\minimodem_simple_get_" kind "_device_name",
            "Int", A_Index - 1, "Ptr"), "UTF-8")
        if InStr(name, match)
            devices.Push({index: A_Index - 1, name: name})
    }
    if devices.Length != 1
        throw Error("Expected one Windows " kind " match for '" match "'. Found " devices.Length ".")
    return devices[1]
}

class BenchTransport extends MM_Transport {
    __New() {
        super.__New({})
        this.started := this.Now()
        this.attempts := Map()
        this.ackMatched := false
    }

    Phase(text) {
        this.ackMatched := this.ackMatched || text == "Waiting for report"
        BenchLog("+" (this.Now() - this.started) " ms | " text)
    }

    Send(wire, budget) {
        lines := StrSplit(RTrim(wire, Chr(10)), Chr(10))
        sent := MM_ReadJson(SubStr(StrSplit(lines[lines.Length], Chr(9))[1], 2))
        kind := sent["t"]
        attempt := this.attempts.Get(kind, 0) + 1
        this.attempts[kind] := attempt
        size := MM_Utf8(wire).size
        start := this.Now()
        status := super.Send(wire, budget)
        BenchLog(Format("TX {} attempt {} | {} frames, {} bytes, {} ms | rc={}",
            kind, attempt, lines.Length, size, this.Now() - start, status))
        return status
    }

    Receive() {
        packet := super.Receive()
        if packet {
            kind := packet.frame["t"]
            BenchLog("+" (packet.at - this.started) " ms | RX " kind)
        }
        return packet
    }
}

RunSmoke() {
    global minimodemDll, isInitialized
    minimodemDll := DllCall("LoadLibrary", "Str",
        A_ScriptDir "\..\..\..\..\AHK\minimodem_simple.dll", "Ptr")
    if !minimodemDll
        throw Error("Could not load the project minimodem DLL. Use the matching AHK bitness.")
    for symbol in ["init", "send", "receive"] {
        if !DllCall("GetProcAddress", "Ptr", minimodemDll,
                "AStr", "minimodem_simple_" symbol "_v11", "Ptr")
            throw Error("The Windows DLL lacks the v1.1 exports.")
    }
    speaker := FindDevice("playback", A_Args[1])
    mic := FindDevice("capture", A_Args[2])
    BenchLog(Format("Windows WinMM output {}: {} | input {}: {} | AHK {}",
        speaker.index, speaker.name, mic.index, mic.name, A_AhkVersion))
    if DllCall("minimodem_simple\minimodem_simple_init_v11",
            "Int", speaker.index, "Int", mic.index, "CDecl Int") < 0
        throw Error("Windows audio initialization failed: " GetMinimodemError())
    isInitialized := true
    draft := 'AHK live bench "Windows to Pi".' Chr(10) "UTF-8: 12 " Chr(0xd7) " 8 mm; " Chr(0x53f3) "."
    identity := MM_Id()
    transport := BenchTransport()
    BenchLog("Request " identity " | 1200 baud | 50% modem level")
    result := MM_Client(transport).Run(identity, "report", draft)
    if !transport.ackMatched
        throw Error("Upload ACK did not match.")
    if result["linkFailed"]
        throw Error("Report arrived, but local final ACK playback could not be stopped.")
    if result["st"] != "S" || result["ct"] !== "Processed function report with content: " draft
        throw Error("Echo status or content mismatch.")
    BenchLog("PASS: matching upload ACK and exact echo report in " (transport.Now() - transport.started) " ms")
}

code := 0
try {
    if A_Args.Length != 2
        throw Error("Provide Windows playback and capture substrings.")
    RunSmoke()
} catch Error as problem {
    text := "FAIL: " problem.Message
    FileAppend(text Chr(10), "**")
    code := 1
} finally {
    if isInitialized
        DllCall("minimodem_simple\minimodem_simple_cleanup", "CDecl")
    UnloadMinimodemDll()
}
ExitApp(code)
