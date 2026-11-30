#Requires AutoHotkey v2.0
#Include "include/config.ahk"
#Include "include/logging.ahk"
#Include "include/dll_manager.ahk"
#Include "include/gui.ahk"
#Include "include/protocol_v11.ahk"
#Include "include/minimodem_client.ahk"

OnExit(ExitFunc)
Main()

Main() {
    global selectedSpeakerIndex, selectedMicrophoneIndex, isInitialized, minimodemDll

    if !LoadMinimodemDll() {
        MsgBox("Failed to load minimodem_simple.dll from the frontend directory.", "Audio link", "Icon!")
        return
    }
    for symbol in ["init", "send", "receive"] {
        if !DllCall("GetProcAddress", "Ptr", minimodemDll,
            "AStr", "minimodem_simple_" symbol "_v11", "Ptr") {
            MsgBox("Rebuild or install minimodem_simple.dll for protocol v1.1.", "Audio link", "Icon!")
            return
        }
    }
    if !SelectAudioDevices()
        return

    result := DllCall("minimodem_simple\minimodem_simple_init_v11",
        "Int", selectedSpeakerIndex, "Int", selectedMicrophoneIndex, "CDecl Int")
    if result < 0 {
        MsgBox("Failed to initialize minimodem: " GetMinimodemError(), "Audio link", "Icon!")
        return
    }
    isInitialized := true
    InitializeLog()
    LogMessage("SESSION", "Started minimodem v1.1 at 1200 baud")

    Loop {
        input := GetMultilineInput()
        if input.cancelled
            return
        if input.text == "" {
            MsgBox("Please enter a draft.", "Audio link", "Icon!")
            continue
        }
        statusGui := Gui("+AlwaysOnTop", "minimodem")
        status := statusGui.AddText("w260", "Preparing draft")
        statusGui.Show("NoActivate")
        link := MM_Transport(status)
        response := false
        try {
            response := MM_Client(link).Run(MM_Id(), "report", input.text)
        } catch Error as problem {
            LogMessage("LINK_FAIL", problem.Message)
            MsgBox(problem.Message, "Audio link", "Icon!")
            if problem is MM_LinkError
                return
        } finally {
            statusGui.Destroy()
        }
        if response {
            if response["st"] == "S"
                MsgBox(response["ct"], "Report ready", "Iconi")
            else
                MsgBox(response["ct"], "Report failed", "Icon!")
            if response["linkFailed"] {
                MsgBox("Playback could not be stopped. Restart the audio link.", "Audio link", "Icon!")
                return
            }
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
