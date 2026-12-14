# Setup Nous Research Hermes Agent on Windows and link this repo's skills & Python CLI
$ErrorActionPreference = "Stop"
$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$HermesHome = if ($env:HERMES_HOME) { $env:HERMES_HOME } else { Join-Path $HOME ".hermes" }

Write-Host "1. Installing local research-agent CLI..."
python -m pip install -e $RepoRoot

Write-Host "2. Installing Nous Research Hermes Agent (if not installed)..."
if (-not (Get-Command hermes -ErrorAction SilentlyContinue)) {
    # Never iex a remote script blindly. Download, inspect, then run it yourself:
    Write-Host "   Download https://hermes-agent.nousresearch.com/install.ps1, review it, then run: .\install.ps1"
} else {
    Write-Host "   hermes already installed."
}

Write-Host "3. Linking repo skills into $HermesHome\skills..."
$TargetSkills = Join-Path $HermesHome "skills"
New-Item -ItemType Directory -Force -Path $TargetSkills | Out-Null
Get-ChildItem -Directory (Join-Path $RepoRoot "hermes\skills") | ForEach-Object {
    $Dest = Join-Path $TargetSkills $_.Name
    if (Test-Path $Dest) { Remove-Item -Recurse -Force $Dest }
    Copy-Item -Recurse -Force $_.FullName $Dest
}

$ConfigPath = Join-Path $HermesHome "config.yaml"
if (-not (Test-Path $ConfigPath)) {
    Copy-Item (Join-Path $RepoRoot "hermes\config.yaml.example") $ConfigPath
    Write-Host "4. Created starter Hermes config at $ConfigPath"
}

Write-Host "`nDone! Next steps:"
Write-Host "  - Run: hermes model            (select OpenRouter / Gemini / Groq)"
Write-Host "  - Run: hermes gateway setup    (connect Telegram bot for live 24/7 chat)"
Write-Host "  - Run: hermes gateway          (start Telegram listener)"
