# stop_all.ps1 - stop everything running from this Prometheus folder, then
# eject the drive it's on (run by "Stop and eject.bat" at the top folder).
#
# Owner, 2026-12-09: "a .bat to kill every process using that app, so to
# remove the usb". kill_ollama.bat only stopped Ollama; the app's Python,
# Piper, a background import or map download could still hold files open,
# and Windows then refuses to eject.
#
# Step 1: Prometheus itself is asked to close (not forced), so it saves
#         chats and memory like any close. Up to 20 s.
# Step 2: anything still running FROM this folder is force-stopped with its
#         children: its program is in the folder, or its command line names
#         it (Ollama, its model runners, Piper, Python, imports, downloads).
#         Programs elsewhere are never touched, and neither is this script.
# Step 3: File Explorer windows showing the drive are closed.
# Step 4: if the folder is on a removable drive, it's ejected.

param([string]$Top, [switch]$NoEject)

$ErrorActionPreference = "SilentlyContinue"
$top = (Resolve-Path $Top).Path.TrimEnd('\')
$app = Join-Path $top "app"
$drive = (Split-Path $top -Qualifier)          # "D:"
Write-Host "Stopping everything running from $top"

# This script and the window it runs in must not stop themselves
$mine = @($PID)
$me = Get-CimInstance Win32_Process -Filter "ProcessId = $PID"
if ($me) { $mine += $me.ParentProcessId }

function From-Here($p) {
    if ($mine -contains $p.ProcessId) { return $false }
    $exe = [string]$p.ExecutablePath
    $cmd = [string]$p.CommandLine
    return ($exe -and $exe.StartsWith($top, [StringComparison]::OrdinalIgnoreCase)) -or
           ($cmd -and $cmd.IndexOf($top, [StringComparison]::OrdinalIgnoreCase) -ge 0)
}

# Step 1
$pidFile = Join-Path $app "logs\running.pid"
$appPids = @()
if (Test-Path $pidFile) {
    $n = 0
    if ([int]::TryParse((Get-Content $pidFile -Raw).Trim(), [ref]$n)) { $appPids += $n }
}
$appPids += @(Get-CimInstance Win32_Process | Where-Object {
    (From-Here $_) -and $_.Name -match '^python' -and [string]$_.CommandLine -match 'main\.py'
} | ForEach-Object { $_.ProcessId })
$appPids = @($appPids | Where-Object { $_ -and (Get-Process -Id $_) } | Select-Object -Unique)
if ($appPids) {
    Write-Host "Closing Prometheus (it saves first)..."
    foreach ($id in $appPids) { & taskkill.exe /PID $id 2>&1 | Out-Null }
    $deadline = (Get-Date).AddSeconds(20)
    while ((Get-Date) -lt $deadline -and ($appPids | Where-Object { Get-Process -Id $_ })) {
        Start-Sleep -Milliseconds 500
    }
}

# Step 2 (twice: a runner can start while its server is being stopped)
$stopped = @()
foreach ($round in 1, 2) {
    # @(...) keeps these lists even with one item: += on a single process fails
    $left = @(Get-CimInstance Win32_Process | Where-Object { From-Here $_ })
    $left += @(Get-CimInstance Win32_Process | Where-Object {
        $appPids -contains $_.ProcessId -and $mine -notcontains $_.ProcessId })
    foreach ($p in $left) {
        & taskkill.exe /F /T /PID $p.ProcessId 2>&1 | Out-Null
        $stopped += $p.Name
    }
    if (-not $left) { break }
    Start-Sleep -Milliseconds 800
}
if ($stopped) {
    Write-Host ("Stopped: " + (($stopped | Sort-Object -Unique) -join ", "))
} else {
    Write-Host "Nothing else was running from here."
}

# Step 3
$shell = New-Object -ComObject Shell.Application
$prefix = "file:///" + $drive.Replace('\', '/')
foreach ($w in @($shell.Windows())) {
    if ([string]$w.LocationURL -like "$prefix*") { $w.Quit() }
}

# Anything still there?
$still = @(Get-CimInstance Win32_Process | Where-Object { From-Here $_ })
if ($still) {
    Write-Host "[!] Still running (try running this as administrator):"
    $still | ForEach-Object { Write-Host ("    " + $_.Name + "  (" + $_.ProcessId + ")") }
    exit 1
}

# Step 4
if ($NoEject) { Write-Host "[OK] Nothing from Prometheus is running."; exit 0 }
$disk = Get-CimInstance Win32_LogicalDisk -Filter "DeviceID = '$drive'"
if (-not $disk -or $disk.DriveType -ne 2) {
    Write-Host "[OK] Nothing from Prometheus is running. ($drive isn't a removable drive, so it wasn't ejected.)"
    exit 0
}
Start-Sleep -Seconds 1
$shell.Namespace(17).ParseName("$drive\").InvokeVerb("Eject")
Start-Sleep -Seconds 2
if (Test-Path "$drive\") {
    Write-Host "[!] Windows didn't eject $drive yet - another program may have a file open there."
    Write-Host "    Close it, or use 'Safely Remove Hardware' in the taskbar."
    exit 1
}
Write-Host "[OK] $drive is safe to remove."
exit 0
