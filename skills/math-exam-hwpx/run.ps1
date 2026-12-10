$ErrorActionPreference = 'Stop'
$command, $remaining = $args
$envRoot = if ($env:MATH_EXAM_ENV) { $env:MATH_EXAM_ENV } else {
    Join-Path $env:LOCALAPPDATA 'CodexSkills\math-exam-hwpx\venv'
}
$runtime = Join-Path $envRoot 'Scripts\python.exe'
if ($command -eq 'setup') {
    if (-not (Test-Path -LiteralPath $runtime)) {
        $bundled = Join-Path $env:USERPROFILE '.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe'
        $options = if ($env:MATH_EXAM_PYTHON) { @($env:MATH_EXAM_PYTHON) } else { @('python.exe', 'py.exe', $bundled) }
        $base = $null
        foreach ($option in $options) {
            try {
                $found = (Get-Command $option -CommandType Application -ErrorAction Stop | Select-Object -First 1).Source
                $actual = & $found -c 'import sys; print(sys.executable); sys.exit(sys.version_info < (3,11))' 2>$null
                if ($LASTEXITCODE -eq 0 -and $actual -and (Test-Path -LiteralPath $actual)) { $base = $actual; break }
            } catch { continue }
        }
        if (-not $base) { throw 'Install 64-bit Python 3.11+ or set MATH_EXAM_PYTHON to its executable.' }
        & $base -m venv $envRoot
        if ($LASTEXITCODE -ne 0) { throw 'Could not create an isolated Python environment.' }
    }
    & $runtime -m pip install -r (Join-Path $PSScriptRoot 'requirements.txt')
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    & $runtime -m pip check
    exit $LASTEXITCODE
}
if (-not (Test-Path -LiteralPath $runtime)) { throw 'Run setup first, or set MATH_EXAM_ENV to the prepared virtual environment.' }
if ($command -eq 'doctor') {
    & $runtime -B -X utf8 (Join-Path $PSScriptRoot 'scripts\doctor.py')
} else {
    & $runtime -B -X utf8 (Join-Path $PSScriptRoot 'scripts\exam.py') $command @remaining
}
exit $LASTEXITCODE
