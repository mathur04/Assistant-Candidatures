# Installation de l'Assistant Candidatures sur Windows. Dans PowerShell :
#   irm https://raw.githubusercontent.com/<compte>/assistant-candidatures/main/install.ps1 | iex
# Relancer ce script sur une installation existante la met à jour (profil, CV et offres conservés).
$ErrorActionPreference = "Stop"

$Repo = "mathur04/Assistant-Candidatures"   # même valeur que DEPOT_GITHUB (src/candidatures/mise_a_jour.py)
$Dossier = Join-Path $HOME "assistant-candidatures"
$env:Path = "$HOME\.local\bin;$env:Path"

function Etape($texte) { Write-Host "`n==> $texte" -ForegroundColor Cyan }
function Verifier($message) { if ($LASTEXITCODE -ne 0) { throw $message } }

try {
    Etape "1/6 Outil uv (gère Python pour l'application)"
    if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
        Invoke-RestMethod https://astral.sh/uv/install.ps1 | Invoke-Expression
        $env:Path = "$HOME\.local\bin;$env:Path"
    }

    if (Test-Path (Join-Path $Dossier "pyproject.toml")) {
        Etape "Installation existante trouvée dans $Dossier : mise à jour"
        Set-Location $Dossier
        uv run candidatures mettre-a-jour; Verifier "mise à jour impossible"
        Write-Host "`nC'est à jour. Page web : http://localhost:8765" -ForegroundColor Green
        return
    }

    Etape "2/6 Téléchargement de l'application dans $Dossier"
    $Tmp = Join-Path ([System.IO.Path]::GetTempPath()) ("assistant-" + [guid]::NewGuid())
    New-Item -ItemType Directory -Path $Tmp | Out-Null
    $Zip = Join-Path $Tmp "app.zip"
    Invoke-WebRequest -Uri "https://github.com/$Repo/archive/refs/heads/main.zip" -OutFile $Zip -UseBasicParsing
    Expand-Archive -Path $Zip -DestinationPath (Join-Path $Tmp "app")
    $Racine = Get-ChildItem (Join-Path $Tmp "app") -Directory | Select-Object -First 1
    Move-Item $Racine.FullName $Dossier
    Remove-Item $Tmp -Recurse -Force
    Set-Location $Dossier

    Etape "3/6 Installation de Python et des dépendances (quelques minutes)"
    uv sync; Verifier "uv sync a échoué"
    uv run playwright install chromium; Verifier "installation du navigateur invisible (Chromium) impossible"

    Etape "4/6 Claude Code (utilise votre abonnement Claude)"
    if (-not (Get-Command claude -ErrorAction SilentlyContinue) -and -not (Test-Path "$HOME\.local\bin\claude.exe")) {
        try { Invoke-RestMethod https://claude.ai/install.ps1 | Invoke-Expression }
        catch { Write-Host "Claude Code non installé : voir le README." -ForegroundColor Yellow }
    }

    Etape "5/6 Votre profil"
    uv run candidatures configurer; Verifier "configuration interrompue : relancez « uv run candidatures configurer » dans $Dossier"

    Etape "6/6 Scans automatiques (8h, 13h, 18h) et page web"
    uv run candidatures installer; Verifier "installation des tâches automatiques impossible"

    Write-Host "`nC'est prêt ! Page web : http://localhost:8765" -ForegroundColor Green
    Write-Host "Si vous utilisez votre abonnement Claude : tapez « claude », puis /login, puis /exit."
    Write-Host "Premier scan maintenant : cd ~\assistant-candidatures ; uv run candidatures scan"
    Start-Process "http://localhost:8765"
}
catch {
    Write-Host "`nErreur : $_" -ForegroundColor Red
    Write-Host "Envoyez une capture de cette fenêtre à la personne qui vous a partagé l'application."
}
