# Install the standalone Holix binary for the current Windows user and
# optionally run first-time setup.
#
#   irm https://raw.githubusercontent.com/javded-itres/Holix/main/scripts/install-binary.ps1 | iex
#
# Skip setup:  $env:HOLIX_SKIP_SETUP = "1"
# Pin a tag:   $env:HOLIX_BIN_TAG = "holix-bin-v1.1.23"
$ErrorActionPreference = "Stop"

$Repo = if ($env:HOLIX_REPO) { $env:HOLIX_REPO } else { "javded-itres/Holix" }
$Tag = $env:HOLIX_BIN_TAG
$SkipSetup = $env:HOLIX_SKIP_SETUP
$Root = if ($env:HOLIX_INSTALL_DIR) { $env:HOLIX_INSTALL_DIR } else { Join-Path $env:LOCALAPPDATA "Holix" }
$BinDir = if ($env:HOLIX_BIN_DIR) { $env:HOLIX_BIN_DIR } else { Join-Path $Root "bin" }

function Say([string]$Key) {
    $ru = ($env:HOLIX_BOOTSTRAP_LANG -eq "ru") -or ((Get-Culture).TwoLetterISOLanguageName -eq "ru")
    $text = @{
        title    = @("Installing the Holix binary", "Установка Holix из бинарника")
        lookup   = @("Looking up the GitHub release…", "Ищу релиз на GitHub…")
        missing  = @("No Holix Windows binary release was found.", "Релиз с бинарником Holix для Windows не найден.")
        download = @("Downloading", "Скачиваю")
        installed = @("Holix is installed", "Holix установлен")
        setup    = @("Setting up the model and Telegram (holix bootstrap)…", "Настройка модели и Telegram (holix bootstrap)…")
        skip     = @("Setup skipped. Run: holix bootstrap", "Настройка пропущена. Запустите: holix bootstrap")
        next     = @("Next: holix doctor; holix gateway start", "Дальше: holix doctor; holix gateway start")
        path     = @("Open a new terminal so PATH includes Holix.", "Откройте новое окно терминала, чтобы PATH увидел Holix.")
    }
    $pair = $text[$Key]
    if ($ru) { $pair[1] } else { $pair[0] }
}

Write-Host "ℹ $(Say title)"
Write-Host "ℹ $(Say lookup)"
$headers = @{ Accept = "application/vnd.github+json"; "User-Agent" = "holix-install" }
$releases = Invoke-RestMethod -Headers $headers -Uri "https://api.github.com/repos/$Repo/releases?per_page=30"
$asset = $null
foreach ($rel in $releases) {
    if ($rel.tag_name -notlike "holix-bin-v*") { continue }
    if ($Tag -and $rel.tag_name -ne $Tag) { continue }
    foreach ($item in $rel.assets) {
        if ($item.name -like "*-windows-x64.zip") { $asset = $item; break }
    }
    if ($asset) { break }
}
if (-not $asset) {
    Write-Error (Say missing)
}

Write-Host "ℹ $(Say download) $($asset.browser_download_url)"
$tmp = Join-Path ([System.IO.Path]::GetTempPath()) ("holix-install-" + [guid]::NewGuid().ToString("n"))
New-Item -ItemType Directory -Path $tmp | Out-Null
try {
    $zip = Join-Path $tmp "holix.zip"
    Invoke-WebRequest -Uri $asset.browser_download_url -OutFile $zip
    Expand-Archive -Path $zip -DestinationPath $tmp -Force
    $unpacked = Join-Path $tmp "holix"
    if (-not (Test-Path (Join-Path $unpacked "holix.exe"))) {
        throw "Archive does not contain holix\holix.exe"
    }
    $ver = "current"
    if ($asset.name -match "^holix-(.+)-windows-x64\.zip$") { $ver = $Matches[1] }
    $dest = Join-Path $Root $ver
    if (Test-Path $dest) { Remove-Item -Recurse -Force $dest }
    New-Item -ItemType Directory -Path $Root -Force | Out-Null
    Move-Item $unpacked $dest
    $current = Join-Path $Root "current"
    if (Test-Path $current) { cmd.exe /c "rmdir `"$current`"" }
    New-Item -ItemType Junction -Path $current -Target $dest | Out-Null
    New-Item -ItemType Directory -Path $BinDir -Force | Out-Null
    $shim = Join-Path $BinDir "holix.cmd"
    $exe = Join-Path $current "holix.exe"
    "@echo off`r`n`"$exe`" %*`r`n" | Set-Content -Path $shim -Encoding ASCII
    $userPath = [Environment]::GetEnvironmentVariable("Path", "User")
    if (-not $userPath) { $userPath = "" }
    if ($userPath -notlike "*$BinDir*") {
        $joined = if ($userPath) { "$BinDir;$userPath" } else { $BinDir }
        [Environment]::SetEnvironmentVariable("Path", $joined, "User")
        Write-Host "ℹ $(Say path)"
    }
    $env:Path = "$BinDir;$env:Path"
    Write-Host "✓ $(Say installed): $shim"
    & (Join-Path $dest "holix.exe") version
    # irm | iex redirects stdin, but an interactive console can still answer prompts.
    if ($SkipSetup -eq "1" -or -not [Environment]::UserInteractive) {
        Write-Host "⚠ $(Say skip)"
    }
    else {
        Write-Host "ℹ $(Say setup)"
        & (Join-Path $dest "holix.exe") bootstrap
        if ($LASTEXITCODE -ne 0) { Write-Host "⚠ $(Say skip)" }
    }
    Write-Host "✓ $(Say next)"
}
finally {
    if (Test-Path $tmp) { Remove-Item -Recurse -Force $tmp }
}
