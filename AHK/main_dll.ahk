#Requires AutoHotkey v2.0
#Include "include/config.ahk"
#Include "include/logging.ahk"
#Include "include/dll_manager.ahk"
#Include "include/gui.ahk"
#Include "include/protocol_v11.ahk"
#Include "include/minimodem_client.ahk"
#Include "include/compression.ahk"
#Include "include/minimodem_duplex.ahk"

OnExit(ExitFunc)
Main()

Main() {
    global selectedSpeakerIndex, selectedMicrophoneIndex, isInitialized, minimodemDll

    version := "1.1"
    if A_Args.Length {
        if A_Args.Length != 2 || A_Args[1] != "--protocol" || !(A_Args[2] == "1.1" || A_Args[2] == "1.2") {
            MsgBox("Choose --protocol 1.1 or --protocol 1.2.", "Audio link", "Icon!")
            return
        }
        version := A_Args[2]
    }
    duplex := version == "1.2"
    if !LoadMinimodemDll(version) {
        MsgBox("Failed to load the minimodem v" version " DLL from the frontend directory.", "Audio link", "Icon!")
        return
    }
    symbols := duplex ? ["init", "start", "poll", "receive"] : ["init", "send", "receive"]
    suffix := duplex ? "_v12" : "_v11"
    for symbol in symbols {
        if !DllCall("GetProcAddress", "Ptr", minimodemDll,
            "AStr", "minimodem_simple_" symbol suffix, "Ptr") {
            MsgBox("Rebuild or install minimodem_simple.dll for protocol v" version ".", "Audio link", "Icon!")
            return
        }
    }
    if !SelectAudioDevices(version)
        return

    if duplex {
        result := DllCall("minimodem_simple\minimodem_simple_init_v12",
            "Int", selectedSpeakerIndex, "Int", selectedMicrophoneIndex, "Int", 0, "CDecl Int")
    } else {
        result := DllCall("minimodem_simple\minimodem_simple_init_v11",
            "Int", selectedSpeakerIndex, "Int", selectedMicrophoneIndex, "CDecl Int")
    }
    if result < 0 {
        MsgBox("Failed to initialize minimodem: " GetMinimodemError(), "Audio link", "Icon!")
        return
    }
    isInitialized := true
    InitializeLog()
    LogMessage("SESSION", "Started minimodem v" version " at 1200 baud")
    draft := ""
    if duplex {
        link := MM_DuplexTransport(false)
        client := MM_DuplexClient(link)
        idle := ObjBindMethod(client, "Idle")
        SetTimer(idle, 10)
    }

    try {
        RunDialogs(duplex, draft, duplex ? client : false)
    } finally {
        if duplex
            SetTimer(idle, 0)
    }
}

RunDialogs(duplex, draft, client) {
    Loop {
        input := GetMultilineInput(draft)
        if input.cancelled
            return
        if input.text == "" {
            MsgBox("Please enter a draft.", "Audio link", "Icon!")
            continue
        }
        statusGui := Gui("+AlwaysOnTop", "minimodem")
        status := statusGui.AddText("w260", "Preparing draft")
        statusGui.Show("NoActivate")
        if duplex {
            client.link.status := status
            draft := input.text
        } else {
            client := MM_Client(MM_Transport(status))
        }
        response := false, failed := false
        try {
            response := client.Run(MM_Id(), "report", input.text)
        } catch Error as problem {
            LogMessage("LINK_FAIL", problem.Message)
            MsgBox(problem.Message, "Audio link", "Icon!")
            failed := problem is MM_LinkError
        } finally {
            statusGui.Destroy()
        }
        if response {
            if response["st"] == "S" {
                MsgBox(response["ct"], "Report ready", "Iconi")
                draft := ""
            } else {
                MsgBox(response["ct"], "Report failed", "Icon!")
            }
            if response["linkFailed"] {
                MsgBox("Playback could not be stopped. Restart the audio link.", "Audio link", "Icon!")
                failed := true
            }
        }
        if failed {
            if draft != ""
                GetMultilineInput(draft, true)
            return
        }
    }
}

Esc::ExitApp()

ExitFunc(reason, code) {
    global isInitialized
    if isInitialized {
        DllCall("minimodem_simple\minimodem_simple_cleanup", "CDecl")
        isInitialized := false
        LogMessage("SESSION", "Closed audio link")
    }
    UnloadMinimodemDll()
}
