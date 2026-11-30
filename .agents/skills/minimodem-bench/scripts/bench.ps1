#Requires -Version 7.0
[CmdletBinding()]
param(
    [Parameter(Mandatory, Position = 0)][ValidateSet('smoke', 'audio')][string] $Mode,
    [ValidatePattern('^[A-Za-z0-9_][A-Za-z0-9_.-]*@[A-Za-z0-9][A-Za-z0-9.-]*$')]
    [string] $Target = 'covie@oboe.local',
    [ValidatePattern('^/[A-Za-z0-9._/-]+$')]
    [string] $PiRepo = '/home/covie/Git/llm-over-sound',
    [ValidateRange(0, 255)][int] $PiInput = 0,
    [ValidateRange(0, 255)][int] $PiOutput = 0,
    [ValidateNotNullOrEmpty()][string] $PlaybackName = 'USB Audio CODEC',
    [ValidateNotNullOrEmpty()][string] $CaptureName = 'USB Audio CODEC',
    [string] $Python = 'python'
)

$ErrorActionPreference = 'Stop'
if (!$IsWindows) { throw 'Run the bench from the Windows endpoint.' }
if ($Mode -eq 'audio') {
    & $Python -B (Join-Path $PSScriptRoot 'audio.py') $Target $PiInput $PiOutput $PlaybackName $CaptureName
    exit $LASTEXITCODE
}

function Start-BenchProcess([string] $FilePath, [string[]] $Arguments, [switch] $ControlInput) {
    $info = [System.Diagnostics.ProcessStartInfo]::new($FilePath)
    $info.UseShellExecute = $false
    $info.CreateNoWindow = $true
    $info.RedirectStandardOutput = $true
    $info.RedirectStandardError = $true
    $info.RedirectStandardInput = [bool] $ControlInput
    foreach ($argument in $Arguments) { $info.ArgumentList.Add($argument) }
    return [System.Diagnostics.Process]::Start($info)
}

$repo = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..\..\..\..')).ProviderPath
$ahk = Join-Path $repo 'AHK\ahk_v2.exe'
$script = Join-Path $PSScriptRoot 'smoke.ahk'
if (!(Test-Path -LiteralPath $ahk)) { throw 'Missing the bundled AutoHotkey runtime.' }
$remote = @'
set -eu
cd "$1"
echo "Pi commit $(git rev-parse --short HEAD)"
pipeline=python-backend/llm-reporting-pipeline
if [ "$(git -C "$pipeline" rev-parse HEAD)" != "$(git rev-parse "HEAD:$pipeline")" ]; then
    echo "Pi preflight failed: initialize the pinned reporting-pipeline submodule." >&2
    exit 1
fi
for pcm in "/proc/asound/card$2/pcm0c/sub0/status" "/proc/asound/card$3/pcm0p/sub0/status"; do
    if [ ! -r "$pcm" ]; then
        echo "Pi preflight failed: cannot find $pcm. Check ALSA card indices." >&2
        exit 1
    fi
    if [ "$(cat "$pcm")" != closed ]; then
        echo "Pi preflight failed: audio device busy ($pcm)." >&2
        exit 1
    fi
done
cd python-backend
.venv/bin/python -B -c 'from backend import build_pipeline; from lib import minimodem; minimodem._bind_v11(minimodem.load()); print("Pi library: " + minimodem.load()._name)'
timeout -s TERM -k 3s 85s env PIPELINE_MODE=test PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -u backend.py --baud 1200 -i "$2" -o "$3" 2>&1 &
backend=$!
stop_backend() {
    kill -TERM "$backend" 2>/dev/null || true
    wait "$backend" 2>/dev/null || true
}
trap stop_backend EXIT
trap 'exit 1' HUP INT TERM
read -r -t 85 _ || true
'@
$encoded = [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($remote.Replace("`r`n", "`n")))
$command = 'bash -c "$(printf %s {0} | base64 -d)" -- {1} {2} {3}' -f $encoded, $PiRepo, $PiInput, $PiOutput
$ssh = (Get-Command ssh.exe).Source
$receiver = Start-BenchProcess $ssh @('-T', '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=8',
    '-o', 'ServerAliveInterval=5', '-o', 'ServerAliveCountMax=2', $Target, $command) -ControlInput
$receiverErrors = $receiver.StandardError.ReadToEndAsync()
$receiverLog = $null
$testExit = 1
try {
    $startup = [System.Diagnostics.Stopwatch]::StartNew()
    while ($true) {
        $line = $receiver.StandardOutput.ReadLineAsync()
        $remaining = [Math]::Max(0, 18000 - [int] $startup.ElapsedMilliseconds)
        if (!$line.Wait($remaining) -or $null -eq $line.Result) {
            throw 'Pi backend did not become ready. See the Pi diagnostics.'
        }
        Write-Host $line.Result
        if ($line.Result -match 'Baud: 1200') { break }
    }
    $receiverLog = $receiver.StandardOutput.ReadToEndAsync()
    $sender = Start-BenchProcess $ahk @('/ErrorStdOut', $script, $PlaybackName, $CaptureName)
    try {
        $sent = $sender.StandardOutput.ReadToEndAsync()
        $sendErrors = $sender.StandardError.ReadToEndAsync()
        if (!$sender.WaitForExit(65000)) {
            $sender.Kill()
            $sender.WaitForExit()
            throw 'AutoHotkey smoke test timed out.'
        }
        if ($sent.Result) { Write-Host $sent.Result.TrimEnd() }
        if ($sendErrors.Result) { Write-Host $sendErrors.Result.TrimEnd() }
        $testExit = $sender.ExitCode
    } finally {
        if (!$sender.HasExited) { $sender.Kill() }
        $sender.Dispose()
    }
} finally {
    if (!$receiver.HasExited) {
        try { $receiver.StandardInput.WriteLine("stop") } catch [System.IO.IOException] {}
        $receiver.StandardInput.Close()
        if (!$receiver.WaitForExit(6000)) {
            $receiver.Kill()
            $receiver.WaitForExit()
        }
    }
    if ($null -ne $receiverLog -and $receiverLog.Result) { Write-Host $receiverLog.Result.TrimEnd() }
    if ($receiverErrors.Result) { Write-Host $receiverErrors.Result.TrimEnd() }
    $receiver.Dispose()
}
exit $testExit
