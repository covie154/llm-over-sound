; ==================== DLL Management ====================
; Loading, unloading, and error retrieval for minimodem_simple.dll.
#Requires AutoHotkey v2.0

global minimodemDllStage := ""

LoadMinimodemDll(version := "1.1") {
    global minimodemDll, minimodemDllStage

    ; Try to load from script directory first
    dllPath := A_ScriptDir . (version == "1.2" ? "\v12\minimodem_simple.dll" : "\minimodem_simple.dll")

    minimodemDll := DllCall("LoadLibrary", "Str", dllPath, "Ptr")

    if !minimodemDll && version == "1.1" {
        ; Try current directory.
        minimodemDll := DllCall("LoadLibrary", "Str", "minimodem_simple.dll", "Ptr")
    } else if !minimodemDll && A_LastError == 5 && SubStr(dllPath, 1, 2) == "\\" {
        ; A NAS can allow reading the bundled DLL but require it to run locally.
        stage := A_Temp "\minimodem-v12-" DllCall("GetCurrentProcessId", "UInt") "-" Random(100000000, 999999999)
        try {
            DirCreate(stage)
            minimodemDllStage := stage
            FileCopy(dllPath, stage "\minimodem_simple.dll")
            minimodemDll := DllCall("LoadLibrary", "Str", stage "\minimodem_simple.dll", "Ptr")
        } catch OSError {
            minimodemDll := 0
        }
        if !minimodemDll
            UnloadMinimodemDll()
    }

    return minimodemDll != 0
}

UnloadMinimodemDll() {
    global minimodemDll, minimodemDllStage

    if (minimodemDll) {
        DllCall("FreeLibrary", "Ptr", minimodemDll)
        minimodemDll := ""
    }
    if minimodemDllStage != "" {
        try FileDelete(minimodemDllStage "\minimodem_simple.dll")
        try DirDelete(minimodemDllStage)
        minimodemDllStage := ""
    }
}

GetMinimodemError() {
    errorPtr := DllCall("minimodem_simple\minimodem_simple_get_error", "Ptr")
    if (errorPtr) {
        return StrGet(errorPtr, "UTF-8")
    }
    return "Unknown error"
}
