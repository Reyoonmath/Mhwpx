# Shared by every native HWP batch. The registry view belongs to Hwp.exe, not the worker.
function Get-HwpImageMachine([string]$FilePath) {
    $reader = [IO.BinaryReader]::new([IO.File]::OpenRead($FilePath))
    try {
        if ($reader.ReadUInt16() -ne 0x5a4d) { throw "Invalid Windows image: $FilePath" }
        $reader.BaseStream.Position = 0x3c
        $reader.BaseStream.Position = $reader.ReadInt32()
        if ($reader.ReadUInt32() -ne 0x4550) { throw "Invalid PE header: $FilePath" }
        return $reader.ReadUInt16()
    } finally { $reader.Dispose() }
}

function Initialize-HwpFileAccess($HwpObject, [string]$HwpExe, [string]$ModuleName) {
    if ([string]::IsNullOrWhiteSpace($ModuleName)) { throw 'A nonempty Automation module value name is required.' }
    $serverMachine = Get-HwpImageMachine $HwpExe
    $view = switch ($serverMachine) {
        0x014c { 'Registry32' }
        0x8664 { 'Registry64' }
        0xaa64 { 'Registry64' }
        default { throw "Unsupported Hwp.exe PE machine $serverMachine ($HwpExe)" }
    }
    $subKey = 'Software\HNC\HwpAutomation\Modules'
    $lookup = "HKCU\$subKey [$view], value '$ModuleName'"
    $base = [Microsoft.Win32.RegistryKey]::OpenBaseKey('CurrentUser', $view)
    $key = $null
    $uses = $null
    try {
        $key = $base.OpenSubKey($subKey)
        if ($null -eq $key) { throw "Missing registry key: $lookup" }
        $dll = $key.GetValue($ModuleName)
        if ([string]::IsNullOrWhiteSpace($dll)) {
            throw "Missing Automation DLL path: $lookup. Registered names: $($key.GetValueNames() -join ', ')"
        }
        $uses = $key.OpenSubKey('Uses')
        if ($uses -and $null -ne $uses.GetValue($ModuleName) -and $uses.GetValue($ModuleName) -eq 0) {
            throw "Module is disabled in Modules\Uses: $lookup"
        }
    } finally {
        if ($uses) { $uses.Dispose() }
        if ($key) { $key.Dispose() }
        $base.Dispose()
    }
    if (-not [IO.Path]::IsPathRooted($dll) -or -not [IO.File]::Exists($dll)) {
        throw "Registered DLL does not exist at an absolute path: $lookup -> $dll"
    }
    $dllMachine = Get-HwpImageMachine $dll
    if ($dllMachine -ne $serverMachine) {
        throw "Architecture mismatch: Hwp.exe PE=$serverMachine, DLL PE=$dllMachine. $lookup -> $dll"
    }
    try { $registered = $HwpObject.RegisterModule('FilePathCheckDLL', $ModuleName) }
    catch { throw "RegisterModule threw for $lookup -> $dll. $($_.Exception.Message)" }
    if ($registered -isnot [bool] -or -not $registered) {
        throw "RegisterModule did not return True (result='$registered'): $lookup -> $dll. Check DLL load dependencies and the IsAccessiblePath export."
    }
    return @{name=$ModuleName; path=$dll; registry_view=$view; registered=$registered}
}
