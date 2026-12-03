# Builds the Windows app and its installer (Fahrerkartei-Setup-<version>.exe).
#
#   powershell -ExecutionPolicy Bypass -File windows\build_windows.ps1
#
# Ollama is downloaded by desktop/fetch_ollama.py (pinned version, checksum).
# Needs: Python 3.12 (python.org or "py" launcher) and Inno Setup 6
# (winget install JRSoftware.InnoSetup / choco install innosetup).
$ErrorActionPreference = "Stop"
$Here = $PSScriptRoot
$Root = Split-Path $Here
$Build = Join-Path $Here "build"
$Dist = Join-Path $Here "dist"
$Version = (Get-Content (Join-Path $Root "VERSION") -Raw).Trim()
New-Item -ItemType Directory -Force $Build | Out-Null

function Download { param([string]$Url, [string]$OutFile)
    # GitHub answers 503 now and then - retry before failing the build
    for ($i = 1; ; $i++) {
        try { Invoke-WebRequest $Url -OutFile $OutFile -UseBasicParsing; return }
        catch { if ($i -ge 5) { throw }; Write-Host "Download fehlgeschlagen ($i/5), neuer Versuch: $Url"; Start-Sleep -Seconds (10 * $i) }
    }
}
function Run { param([string]$Exe, [string[]]$ArgList)
    & $Exe @ArgList
    if ($LASTEXITCODE -ne 0) { throw "$Exe $($ArgList -join ' ') fehlgeschlagen ($LASTEXITCODE)" }
}

# --- Python environment
$Venv = Join-Path $Build "venv"
$Py = Join-Path $Venv "Scripts\python.exe"
if (-not (Test-Path $Py)) {
    if (Get-Command py -ErrorAction SilentlyContinue) { Run "py" @("-3.12", "-m", "venv", $Venv) }
    else { Run "python" @("-m", "venv", $Venv) }
}
Run $Py @("-m", "pip", "install", "--quiet", "--upgrade", "pip")
Run $Py @("-m", "pip", "install", "--quiet", "-r", "$Root\requirements.txt", "pyinstaller", "pystray")

# --- Ollama (name recognition; CPU, Vulkan, Nvidia CUDA 12) - the model is loaded from the app
Run $Py @("$Root\desktop\fetch_ollama.py", "windows", $Build)

# --- icons, version resource, licenses
Run $Py @("$Root\desktop\make_icons.py", $Build)
$v = ($Version.Split(".") + @("0", "0", "0"))[0..3] -join ", "
@"
VSVersionInfo(
  ffi=FixedFileInfo(filevers=($v), prodvers=($v)),
  kids=[StringFileInfo([StringTable('040704B0', [
    StringStruct('CompanyName', 'Robin Valley'),
    StringStruct('FileDescription', 'Fahrerkartei'),
    StringStruct('FileVersion', '$Version'),
    StringStruct('LegalCopyright', 'Copyright (c) Robin Valley. Alle Rechte vorbehalten.'),
    StringStruct('ProductName', 'Fahrerkartei'),
    StringStruct('ProductVersion', '$Version')])]),
    VarFileInfo([VarStruct('Translation', [0x0407, 1200])])]
)
"@ | Set-Content -Encoding UTF8 "$Build\version_info.txt"
Run $Py @("$Root\desktop\collect_licenses.py", "$Build\THIRD_PARTY_LICENSES.txt",
          "Ollama (MIT) und mitgelieferte Bibliotheken=$Build\ollama-licenses")

# Inno Setup reads .txt files as UTF-8 only with a BOM
foreach ($f in @(@("$Root\LICENSE", "$Build\LICENSE.txt"), @("$Here\INSTALLATION.txt", "$Build\INSTALLATION.txt"))) {
    Get-Content -Encoding UTF8 $f[0] | Set-Content -Encoding UTF8 $f[1]
}

# --- app
if (Test-Path $Dist) { Remove-Item -Recurse -Force $Dist }
Run $Py @("-m", "PyInstaller", "--noconfirm", "--clean", "--log-level", "WARN",
          "--distpath", $Dist, "--workpath", "$Build\pyinstaller", "$Here\Fahrerkartei.spec")
# Ollama as shipped, next to the exe (not through PyInstaller)
Copy-Item -Recurse "$Build\ollama" "$Dist\Fahrerkartei\ollama"
Remove-Item "$Dist\Fahrerkartei\ollama\.version" -ErrorAction SilentlyContinue

# --- installer
$Iscc = @("${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe",
          "$env:ProgramFiles\Inno Setup 6\ISCC.exe", "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe") |
        Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $Iscc) { $Iscc = (Get-Command iscc -ErrorAction SilentlyContinue).Source }
if (-not $Iscc) { throw "Inno Setup 6 nicht gefunden (choco install innosetup)" }
Run $Iscc @("/Q", "/DAppVersion=$Version", "/DRoot=$Root", "/O$Dist", "$Here\Fahrerkartei.iss")
Get-ChildItem $Dist -Filter *.exe | ForEach-Object { "Fertig: $($_.FullName) ($([math]::Round($_.Length / 1MB)) MB)" }
