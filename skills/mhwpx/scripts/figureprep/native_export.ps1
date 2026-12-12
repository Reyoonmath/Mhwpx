param([Parameter(Mandatory=$true)][string]$Request, [switch]$CleanupTimedOut)
$ErrorActionPreference = 'Stop'
$ownerFile = $Request + '.owner.json'
if ($CleanupTimedOut) {
    if (Test-Path -LiteralPath $ownerFile) {
        $identity = Get-Content -Raw -Encoding UTF8 -LiteralPath $ownerFile | ConvertFrom-Json
        $process = Get-Process -Id $identity.process -ErrorAction SilentlyContinue
        if ($process -and $process.ProcessName -eq 'Hwp' -and $process.StartTime.ToUniversalTime().Ticks.ToString() -eq $identity.started) {
            Stop-Process -InputObject $process
        }
    }
    return
}
. (Join-Path $PSScriptRoot 'hancom_desktop.ps1')
if (-not (Test-HancomWorkerDesktop)) {
    $run = Invoke-HancomDesktopWorker $PSCommandPath $PSBoundParameters
    if ($run.Output) { Write-Output $run.Output }
    if ($run.Code -eq 23) { exit 23 }
    if ($run.Code -ne 0) { throw "Hancom worker exited with $($run.Code). $($run.Error)" }
    return
}
$jobs = Get-Content -Raw -Encoding UTF8 -LiteralPath $Request | ConvertFrom-Json
. (Join-Path $PSScriptRoot 'hwp_file_access.ps1')
Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
public class FigureWindow {
    [DllImport("user32.dll")] public static extern uint GetWindowThreadProcessId(IntPtr handle, out uint pid);
}
'@
function Invoke-HwpAction([string]$Name, [hashtable]$Values) {
    $action = $hwp.CreateAction($Name)
    $params = $action.CreateSet()
    $action.GetDefault($params) | Out-Null
    foreach ($key in $Values.Keys) { $params.SetItem($key, $Values[$key]) | Out-Null }
    if (-not $action.Execute($params)) { throw "Hancom action failed: $Name" }
}
function Open-HwpxDocument([string]$Path) {
    if (-not $hwp.Open($Path, 'HWPX', 'versionwarning:false')) {
        throw "Hancom could not open HWPX: $Path"
    }
    Assert-HancomDocument $hwp $Path
}
$sessionGuard = Enter-HancomPdfSession
try {
$before = @(Get-Process -Name Hwp -ErrorAction SilentlyContinue | Select-Object -ExpandProperty Id)
$hwp = $null
$window = $null
$owned = $false
try {
    $hwp = New-Object -ComObject HWPFrame.HwpObject
    $window = $hwp.XHwpWindows.Item(0)
    [uint32]$nativePid = 0
    [FigureWindow]::GetWindowThreadProcessId([IntPtr]$window.WindowHandle, [ref]$nativePid) | Out-Null
    if ($nativePid -eq 0 -or $before -contains [int]$nativePid) { throw 'A new private Hancom session could not be obtained' }
    [HancomBackground.Desktop]::VerifyWindow($env:HANCOM_WORKER_DESKTOP,[IntPtr]$window.WindowHandle,$nativePid)
    $owned = $true
    [HancomBackground.Desktop]::BindProcess($env:HANCOM_WORKER_DESKTOP,$nativePid)
    $process = Get-Process -Id $nativePid
    $owner = @{process=$nativePid;started=$process.StartTime.ToUniversalTime().Ticks.ToString()}
    [IO.File]::WriteAllText($ownerFile, ($owner | ConvertTo-Json))
    $window.Visible = $false
    $moduleName = 'FilePathCheckerModuleExample'
    if ($env:FIGUREPREP_HWP_MODULE) { $moduleName = $env:FIGUREPREP_HWP_MODULE }
    try {
        $fileAccess = Initialize-HwpFileAccess $hwp $process.MainModule.FileName $moduleName
    } catch {
        [IO.File]::WriteAllText($Request + '.init-error.json',
            (@{module=$moduleName; reason=$_.Exception.Message} | ConvertTo-Json), [Text.UTF8Encoding]::new($false))
        exit 23
    }
    $version = [string]$hwp.Version
    $currentJob = -1
    foreach ($job in $jobs) {
        $currentJob++
        # A completed job has its own record. Write the index before touching this document.
        [IO.File]::WriteAllText($Request + '.started', $currentJob.ToString(), [Text.Encoding]::ASCII)
        try {
            Assert-HancomDocument $hwp ''
            if ($job.equation) {
                Invoke-HwpAction 'EquationCreate' @{String=[string]$job.equation.script; BaseUnit=[int]$job.equation.size; EqFontName=[string]$job.equation.font}
                $hwp.HAction.Run('MoveRight') | Out-Null
            } else {
                Open-HwpxDocument $job.input
            }
            if ($job.normalized) {
                Invoke-HwpAction 'FileSaveAs' @{FileName=$job.normalized; Format='HWPX'}
                $hwp.Clear(1) | Out-Null
                Open-HwpxDocument $job.normalized
            }
            $count = [int]$hwp.PageCount
            $timing = Save-HancomReviewPdf $job.pdf {
                Invoke-HwpAction 'FileSaveAsPdf' @{FileName=$job.pdf; Format='PDF'}
            }
            $record = @{engine='Hancom HwpObject'; version=$version; pages=$count; status='exported'
                        pdf_export=$timing; session_wait_ms=$sessionGuard.wait_ms}
        } catch {
            $record = @{engine='Hancom HwpObject'; version=$version; status='failed'; reason=$_.Exception.Message}
            if ($record.reason -like 'Hancom did not finish the native PDF:*') { $record.retryable = $true }
        }
        finally { $hwp.Clear(1) | Out-Null }
        $record.file_access_module = $fileAccess
        $record.process_id = $nativePid
        $record.worker_desktop = $env:HANCOM_WORKER_DESKTOP
        [IO.File]::WriteAllText($job.record, ($record | ConvertTo-Json), [Text.UTF8Encoding]::new($false))
    }
} finally {
    if ($owned -and $hwp) { $hwp.Quit() | Out-Null }
    foreach ($obj in @($window,$hwp)) {
        if ($obj -and [Runtime.InteropServices.Marshal]::IsComObject($obj)) {
            [Runtime.InteropServices.Marshal]::FinalReleaseComObject($obj) | Out-Null
        }
    }
}
} finally { Exit-HancomPdfSession $sessionGuard }
