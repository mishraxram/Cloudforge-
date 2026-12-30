# CloudForge installer for Windows 10/11 (PowerShell 5.1+).
#
#   Local checkout:  .\install.ps1 [options] [COMMAND...]
#   One-liner:       irm https://raw.githubusercontent.com/mishraxram/Cloudforge-/main/install.ps1 | iex
#
# In one-liner mode this downloads the repository zip, then hands off to
# scripts\bootstrap.py (the single cross-platform implementation). Override
# the source with $env:CLOUDFORGE_REPO (owner/name), $env:CLOUDFORGE_REF
# (branch, tag, or commit), or $env:CLOUDFORGE_ARCHIVE_URL (mirror/testing).

$ErrorActionPreference = "Stop"
# Probe commands intentionally return non-zero; handle exit codes explicitly
# even if the caller enabled PowerShell 7.4's native-command error preference.
if (Get-Variable -Name PSNativeCommandUseErrorActionPreference -ErrorAction SilentlyContinue) {
    $PSNativeCommandUseErrorActionPreference = $false
}
$Repo = if ($env:CLOUDFORGE_REPO) { $env:CLOUDFORGE_REPO } else { "mishraxram/Cloudforge-" }
$Ref = if ($env:CLOUDFORGE_REF) { $env:CLOUDFORGE_REF } else { "main" }
$InstallArgs = @($args)
$ScriptPath = $MyInvocation.MyCommand.Path

function Find-CloudForgePython {
    $probe = "import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)"
    if (Get-Command py -ErrorAction SilentlyContinue) {
        & py -3 -c $probe 2>$null
        if ($LASTEXITCODE -eq 0) {
            return @{ Exe = "py"; Prefix = @("-3") }
        }
    }
    foreach ($name in @("python", "python3")) {
        $cmd = Get-Command $name -ErrorAction SilentlyContinue
        if ($cmd) {
            & $cmd.Source -c $probe 2>$null
            if ($LASTEXITCODE -eq 0) {
                return @{ Exe = $cmd.Source; Prefix = @() }
            }
        }
    }
    return $null
}

$python = Find-CloudForgePython
if (-not $python) {
    throw ("CloudForge needs Python 3.10 or newer. Install it with:`n" +
           "  winget install Python.Python.3.13`n" +
           "or download it from https://www.python.org/downloads/ (tick 'Add python.exe to PATH'), then re-run.")
}

$source = $null
$tempDir = $null
if ($ScriptPath) {
    $scriptDir = Split-Path -Parent $ScriptPath
    if (Test-Path (Join-Path $scriptDir "scripts\bootstrap.py")) {
        $source = $scriptDir
    }
}
if (-not $source) {
    $tempDir = Join-Path ([System.IO.Path]::GetTempPath()) ("cloudforge-" + [Guid]::NewGuid().ToString("N"))
    New-Item -ItemType Directory -Force -Path $tempDir | Out-Null
    $zip = Join-Path $tempDir "cloudforge.zip"
    $url = if ($env:CLOUDFORGE_ARCHIVE_URL) { $env:CLOUDFORGE_ARCHIVE_URL } else { "https://github.com/$Repo/archive/$Ref.zip" }
    Write-Host "Downloading CloudForge ($Repo @ $Ref) ..."
    try {
        [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
        Invoke-WebRequest -UseBasicParsing -Uri $url -OutFile $zip
        Expand-Archive -LiteralPath $zip -DestinationPath $tempDir -Force
        $candidate = Get-ChildItem -LiteralPath $tempDir -Directory |
            Where-Object { Test-Path (Join-Path $_.FullName "scripts\bootstrap.py") } |
            Select-Object -First 1
        if (-not $candidate) {
            throw "Downloaded archive did not contain scripts\bootstrap.py. Check CLOUDFORGE_REPO/CLOUDFORGE_REF."
        }
        $source = $candidate.FullName
    } catch {
        Remove-Item -Recurse -Force $tempDir -ErrorAction SilentlyContinue
        throw
    }
}

$exitCode = 0
try {
    $bootstrap = Join-Path $source "scripts\bootstrap.py"
    $prefix = @($python.Prefix)
    & $python.Exe @prefix $bootstrap @InstallArgs
    $exitCode = $LASTEXITCODE
} finally {
    if ($tempDir) {
        Remove-Item -Recurse -Force $tempDir -ErrorAction SilentlyContinue
    }
}

# Under `irm | iex` an `exit` would close the user's PowerShell host, so only
# set the exit code there. When run as a .ps1 file, exit with the real code.
if ($ScriptPath) {
    exit $exitCode
} else {
    $global:LASTEXITCODE = $exitCode
}
