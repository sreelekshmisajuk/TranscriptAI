param([int]$Port = 8001)
$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
if (-not (Test-Path -LiteralPath '.venv/Scripts/python.exe')) {
    throw 'Create the virtual environment and install requirements first. See README.md.'
}
$pythonExecutable = Join-Path $PSScriptRoot '.venv/Scripts/python.exe'
$venvConfig = Get-Content -LiteralPath (Join-Path $PSScriptRoot '.venv/pyvenv.cfg')
$baseExecutable = ($venvConfig | Where-Object { $_ -like 'executable = *' }) -replace '^executable = ', ''
if ($baseExecutable -and -not (Test-Path -LiteralPath $baseExecutable)) {
    $bundledPython = Join-Path $env:USERPROFILE '.cache/codex-runtimes/codex-primary-runtime/dependencies/python/python.exe'
    if (-not (Test-Path -LiteralPath $bundledPython)) {
        throw 'The Python installation used by .venv is missing. Recreate the environment with Python 3.12 and install requirements.txt.'
    }
    # This installed environment and the bundled runtime both use Python 3.12.
    $runtimeVersion = & $bundledPython -c "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}')"
    if ($runtimeVersion -ne '3.12') { throw 'Recreate .venv with the available Python interpreter; the installed packages require Python 3.12.' }
    $pythonExecutable = $bundledPython
    $env:PYTHONPATH = (Join-Path $PSScriptRoot '.venv/Lib/site-packages') + [IO.Path]::PathSeparator + $env:PYTHONPATH
}
& $pythonExecutable -m uvicorn app:app --host 127.0.0.1 --port $Port
