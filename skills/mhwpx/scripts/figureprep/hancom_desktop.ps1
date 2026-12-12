# The COM server can activate a startup window before New-Object returns.
# Launch its client on a private Win32 desktop. Never switch the input desktop.
if (-not ('HancomBackground.Desktop' -as [type])) {
    Add-Type -TypeDefinition @'
using System;
using System.ComponentModel;
using System.Runtime.InteropServices;
using System.Text;

namespace HancomBackground {
    public static class Desktop {
        [StructLayout(LayoutKind.Sequential, CharSet = CharSet.Unicode)]
        struct StartupInfo {
            public int size; public string reserved, desktop, title;
            public int x, y, width, height, charsX, charsY, fill, flags;
            public short show, reservedLength;
            public IntPtr reservedData, stdin, stdout, stderr;
        }
        [StructLayout(LayoutKind.Sequential)]
        struct ProcessInfo { public IntPtr process, thread; public uint pid, tid; }
        [StructLayout(LayoutKind.Sequential)]
        struct BasicLimits {
            public long processTime, jobTime; public uint flags;
            public UIntPtr minWorkingSet, maxWorkingSet; public uint activeProcesses;
            public UIntPtr affinity; public uint priority, scheduling;
        }
        [StructLayout(LayoutKind.Sequential)]
        struct ExtendedLimits {
            public BasicLimits basic;
            public ulong readOps, writeOps, otherOps, readBytes, writeBytes, otherBytes;
            public UIntPtr processMemory, jobMemory, peakProcess, peakJob;
        }
        [DllImport("user32", CharSet=CharSet.Unicode, SetLastError=true)]
        static extern IntPtr CreateDesktopW(string name, IntPtr device, IntPtr mode, uint flags, uint access, IntPtr security);
        [DllImport("user32")] static extern bool CloseDesktop(IntPtr handle);
        [DllImport("user32", SetLastError=true)] static extern IntPtr GetThreadDesktop(uint thread);
        [DllImport("user32", CharSet=CharSet.Unicode, SetLastError=true)]
        static extern bool GetUserObjectInformationW(IntPtr handle, int index, StringBuilder value, int length, out int needed);
        [DllImport("user32")] static extern uint GetWindowThreadProcessId(IntPtr window, out uint pid);
        [DllImport("kernel32")] static extern uint GetCurrentThreadId();
        [DllImport("kernel32", CharSet=CharSet.Unicode, SetLastError=true)]
        static extern bool CreateProcessW(string app, StringBuilder command, IntPtr processSecurity, IntPtr threadSecurity,
            bool inheritHandles, uint flags, IntPtr environment, string cwd, ref StartupInfo startup, out ProcessInfo result);
        [DllImport("kernel32", CharSet=CharSet.Unicode, SetLastError=true)]
        static extern IntPtr CreateJobObjectW(IntPtr security, string name);
        [DllImport("kernel32", CharSet=CharSet.Unicode, SetLastError=true)]
        static extern IntPtr OpenJobObjectW(uint access, bool inherit, string name);
        [DllImport("kernel32", SetLastError=true)] static extern bool SetInformationJobObject(IntPtr job, int kind, ref ExtendedLimits info, int size);
        [DllImport("kernel32", SetLastError=true)] static extern bool AssignProcessToJobObject(IntPtr job, IntPtr process);
        [DllImport("kernel32", SetLastError=true)] static extern bool IsProcessInJob(IntPtr process, IntPtr job, out bool result);
        [DllImport("kernel32", SetLastError=true)] static extern IntPtr OpenProcess(uint access, bool inherit, uint pid);
        [DllImport("kernel32", SetLastError=true)] static extern uint ResumeThread(IntPtr thread);
        [DllImport("kernel32", SetLastError=true)] static extern uint WaitForSingleObject(IntPtr handle, uint timeout);
        [DllImport("kernel32", SetLastError=true)] static extern bool GetExitCodeProcess(IntPtr process, out int code);
        [DllImport("kernel32")] static extern bool TerminateProcess(IntPtr process, uint code);
        [DllImport("kernel32")] static extern bool CloseHandle(IntPtr handle);

        static void Check(bool ok, string api) {
            if (!ok) throw new Win32Exception(Marshal.GetLastWin32Error(), api + " failed");
        }
        static string Name(uint thread) {
            var buffer = new StringBuilder(256); int used;
            Check(GetUserObjectInformationW(GetThreadDesktop(thread), 2, buffer, buffer.Capacity * 2, out used), "Get desktop name");
            return buffer.ToString();
        }
        public static string CurrentName() { return Name(GetCurrentThreadId()); }

        public static void VerifyWindow(string name, IntPtr hwnd, uint expectedPid) {
            uint pid;
            uint thread = GetWindowThreadProcessId(hwnd, out pid);
            if (thread == 0 || pid != expectedPid || Name(thread) != name || CurrentName() != name)
                throw new InvalidOperationException("Hancom window does not belong to the private worker desktop and PID.");
        }
        // Only bind the newly created, verified server. A timeout or caller
        // exit then cleans up this batch even while COM is blocked.
        public static void BindProcess(string name, uint pid) {
            IntPtr job = OpenJobObjectW(5, false, @"Local\" + name); // ASSIGN_PROCESS | QUERY
            Check(job != IntPtr.Zero, "Open worker job");
            try {
                IntPtr process = OpenProcess(0x1101, false, pid); // QUERY_LIMITED_INFORMATION | SET_QUOTA | TERMINATE
                Check(process != IntPtr.Zero, "Open owned Hancom process");
                try {
                    bool included;
                    Check(IsProcessInJob(process, job, out included), "Check worker job");
                    if (!included) Check(AssignProcessToJobObject(job, process), "Bind owned Hancom process");
                } finally { CloseHandle(process); }
            } finally { CloseHandle(job); }
        }
        public static int Run(string name, string shell, string encoded, string cwd) {
            IntPtr desktop = CreateDesktopW(name, IntPtr.Zero, IntPtr.Zero, 0, 0x10000000, IntPtr.Zero);
            Check(desktop != IntPtr.Zero, "Create worker desktop");
            try {
                IntPtr job = CreateJobObjectW(IntPtr.Zero, @"Local\" + name);
                Check(job != IntPtr.Zero, "Create worker job");
                try {
                    var limits = new ExtendedLimits();
                    limits.basic.flags = 0x2000; // JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
                    Check(SetInformationJobObject(job, 9, ref limits, Marshal.SizeOf(limits)), "Set worker lifetime");
                    var startup = new StartupInfo { size = Marshal.SizeOf(typeof(StartupInfo)), desktop = name };
                    var command = new StringBuilder("\"" + shell + "\" -NoLogo -NoProfile -NonInteractive -ExecutionPolicy Bypass -EncodedCommand " + encoded);
                    ProcessInfo child;
                    Check(CreateProcessW(shell, command, IntPtr.Zero, IntPtr.Zero, false,
                          0x08000004, IntPtr.Zero, cwd, ref startup, out child), "Create private worker"); // NO_WINDOW | SUSPENDED
                    try {
                        if (!AssignProcessToJobObject(job, child.process)) {
                            var error = new Win32Exception(Marshal.GetLastWin32Error(), "Bind suspended worker");
                            TerminateProcess(child.process, 1);
                            throw error;
                        }
                        Check(ResumeThread(child.thread) != uint.MaxValue, "Start private worker");
                        Check(WaitForSingleObject(child.process, uint.MaxValue) == 0, "Wait for private worker");
                        int code; Check(GetExitCodeProcess(child.process, out code), "Get private worker exit code");
                        return code;
                    } finally { CloseHandle(child.thread); CloseHandle(child.process); }
                } finally { CloseHandle(job); }
            } finally { CloseDesktop(desktop); }
        }
    }
}
'@
}

function Test-HancomWorkerDesktop {
    if (-not $env:HANCOM_WORKER_DESKTOP) { return $false }
    if ($env:HANCOM_WORKER_DESKTOP -notmatch '^HancomWorker-[0-9a-f]{32}$' -or
        [HancomBackground.Desktop]::CurrentName() -cne $env:HANCOM_WORKER_DESKTOP) {
        throw 'Worker is not on its assigned Hancom desktop.'
    }
    return $true
}

function Invoke-HancomDesktopWorker([string]$ScriptPath, [Collections.IDictionary]$Arguments) {
    $name = 'HancomWorker-' + [Guid]::NewGuid().ToString('N')
    $folder = [IO.Directory]::CreateDirectory((Join-Path ([IO.Path]::GetTempPath()) $name)).FullName
    $request = Join-Path $folder 'request.xml'
    $stdout = Join-Path $folder 'stdout.txt'
    $stderr = Join-Path $folder 'stderr.txt'
    try {
        $values = @{}
        foreach ($key in $Arguments.Keys) {
            $value = $Arguments[$key]
            if ($value -is [Management.Automation.SwitchParameter]) { $value = $value.IsPresent }
            $values[$key] = $value
        }
        @{script=$ScriptPath; arguments=$values; cwd=$PWD.ProviderPath; desktop=$name;
          stdout=$stdout; stderr=$stderr} | Export-Clixml -LiteralPath $request -Depth 5
        $bootstrap = @'
$ErrorActionPreference = 'Stop'
$ctx = Import-Clixml -LiteralPath '__REQUEST__'
try {
    $env:HANCOM_WORKER_DESKTOP = $ctx.desktop
    Set-Location -LiteralPath $ctx.cwd
    $values = $ctx.arguments
    $global:LASTEXITCODE = 0
    & $ctx.script @values | Out-File -LiteralPath $ctx.stdout -Encoding UTF8
    exit $LASTEXITCODE
} catch {
    [IO.File]::WriteAllText($ctx.stderr, ($_ | Out-String))
    exit 1
}
'@
        $bootstrap = $bootstrap.Replace('__REQUEST__', $request.Replace("'", "''"))
        $encoded = [Convert]::ToBase64String([Text.Encoding]::Unicode.GetBytes($bootstrap))
        $exe = if ($PSVersionTable.PSEdition -eq 'Core') { 'pwsh.exe' } else { 'powershell.exe' }
        $code = [HancomBackground.Desktop]::Run($name, (Join-Path $PSHOME $exe), $encoded, [Environment]::CurrentDirectory)
        $output = if ([IO.File]::Exists($stdout)) { [IO.File]::ReadAllText($stdout).TrimEnd() }
        $errorText = if ([IO.File]::Exists($stderr)) { [IO.File]::ReadAllText($stderr).TrimEnd() }
        return [pscustomobject]@{ Code=$code; Output=$output; Error=$errorText }
    } finally {
        foreach ($file in @($request,$stdout,$stderr)) { [IO.File]::Delete($file) }
        [IO.Directory]::Delete($folder)
    }
}

function Enter-HancomPdfSession {
    # Overlapping HwpObject lifetimes have lost PDF output on this installation
    # even with serialized FileSaveAsPdf calls. Queue only the COM lifetime.
    $mutex = [Threading.Mutex]::new($false, 'Local\MogoHancomPdfExport-v1')
    $timer = [Diagnostics.Stopwatch]::StartNew()
    try {
        try { $owned = $mutex.WaitOne(120000) }
        catch [Threading.AbandonedMutexException] { $owned = $true }
        if (-not $owned) { throw 'Timed out waiting for another Hancom PDF session' }
        return @{mutex=$mutex; wait_ms=$timer.ElapsedMilliseconds}
    } catch {
        $mutex.Dispose()
        throw
    }
}

function Exit-HancomPdfSession($Session) {
    try { $Session.mutex.ReleaseMutex() } finally { $Session.mutex.Dispose() }
}

function Save-HancomReviewPdf([string]$Path, [scriptblock]$Export) {
        if ([IO.File]::Exists($Path)) { throw "PDF already exists: $Path" }
        $timer = [Diagnostics.Stopwatch]::StartNew()
        & $Export | Out-Null
        $actionDone = $timer.ElapsedMilliseconds
        do {
            $stream = $null
            try {
                $stream = [IO.File]::Open($Path, 'Open', 'Read', 'Read')
                if ($stream.Length -gt 8) {
                    $length = [int][Math]::Min([long]1024, $stream.Length)
                    $buffer = [byte[]]::new($length)
                    $stream.Position = $stream.Length - $length
                    if ($stream.Read($buffer, 0, $length) -eq $length -and
                        [Text.Encoding]::ASCII.GetString($buffer) -match '%%EOF\s*$') {
                        return @{action_ms=$actionDone; ready_ms=$timer.ElapsedMilliseconds-$actionDone}
                    }
                }
            } catch [IO.IOException] {
                # The converter can still be creating or writing the file.
            } finally {
                if ($null -ne $stream) { $stream.Dispose() }
            }
            Start-Sleep -Milliseconds 80
        } while ($timer.ElapsedMilliseconds - $actionDone -lt 15000)
        throw "Hancom did not finish the native PDF: $Path"
}

function Assert-HancomDocument($Hwp, [string]$ExpectedPath) {
    if ($Hwp.XHwpWindows.Count -ne 1 -or $Hwp.XHwpDocuments.Count -ne 1 -or $Hwp.XHwpWindows.Item(0).Visible) {
        throw 'Expected one hidden window with one document in the owned Hancom instance.'
    }
    $actual = [string]$Hwp.XHwpDocuments.Active_XHwpDocument.FullName
    if ($ExpectedPath) { $ExpectedPath = [IO.Path]::GetFullPath($ExpectedPath) }
    if (-not [string]::Equals($actual, $ExpectedPath, [StringComparison]::OrdinalIgnoreCase)) {
        throw "Unexpected Hancom document. Expected '$ExpectedPath', got '$actual'."
    }
}
