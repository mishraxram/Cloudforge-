# CloudAI Launcher installer for Windows (PowerShell).
#   powershell -ExecutionPolicy Bypass -File .\install.ps1
#   powershell -ExecutionPolicy Bypass -File .\install.ps1 doctor
# Locates Python (py launcher preferred) and hands off to the cross-platform
# Python bootstrap. No business logic in PowerShell -- by design.
$ErrorActionPreference = "Stop"
Set-Location -LiteralPath $PSScriptRoot

$py = $null
if (Get-Command py -ErrorAction SilentlyContinue) { $py = "py" }
elseif (Get-Command python -ErrorAction SilentlyContinue) { $py = "python" }
if (-not $py) {
    throw "Python >= 3.10 not found. Install from https://www.python.org (or: winget install Python.Python.3.13) and re-run."
}

if ($py -eq "py") {
    & py -3 scripts/bootstrap.py @args
} else {
    & python scripts/bootstrap.py @args
}
exit $LASTEXITCODE
