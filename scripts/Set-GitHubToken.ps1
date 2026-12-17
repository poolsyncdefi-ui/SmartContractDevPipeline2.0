#Requires -Version 5.1
<#
.SYNOPSIS
    Met a jour de facon securisee le GITHUB_TOKEN du projet.

.DESCRIPTION
    Ce script :
      - demande le token en saisie MASQUEE (jamais affiche, jamais dans l'historique PowerShell) ;
      - valide le format (ghp_... classic ou github_pat_... fine-grained) ;
      - sauvegarde .env avec un horodatage avant toute modification ;
      - remplace UNIQUEMENT la ligne GITHUB_TOKEN, en preservant l'encodage
        (UTF-8 sans BOM) et les fins de ligne (LF) du fichier ;
      - verifie le resultat en affichant une version masquee ;
      - teste le token contre l'API GitHub ;
      - peut retirer un token en clair de l'URL du remote git (-FixGitRemote).

.PARAMETER Token
    Token fourni directement. DECONSEILLE : il reste dans l'historique PowerShell.
    Si omis, une saisie masquee est demandee.

.PARAMETER TestOnly
    Ne modifie rien : teste simplement le token deja present dans .env.

.PARAMETER FixGitRemote
    Retire les identifiants en clair de l'URL du remote origin, puis affiche le resultat.

.PARAMETER NoNetworkTest
    N'effectue pas l'appel a l'API GitHub (utile hors ligne).

.EXAMPLE
    .\scripts\Set-GitHubToken.ps1

.EXAMPLE
    .\scripts\Set-GitHubToken.ps1 -FixGitRemote

.EXAMPLE
    .\scripts\Set-GitHubToken.ps1 -TestOnly
#>
[CmdletBinding()]
param(
    [string]$Token,
    [string]$EnvPath,
    [switch]$TestOnly,
    [switch]$FixGitRemote,
    [switch]$SetUserEnv,
    [switch]$ClearUserEnv,
    [switch]$NoNetworkTest
)

$ErrorActionPreference = 'Stop'

# --- Localisation du projet (le script vit dans <racine>\scripts) --------------
$repoRoot = Split-Path -Parent $PSScriptRoot
if (-not $repoRoot) { $repoRoot = (Get-Location).Path }

# -EnvPath permet de cibler un autre fichier (tests), par defaut <racine>\.env
if ($EnvPath) {
    $envPath = if ([System.IO.Path]::IsPathRooted($EnvPath)) { $EnvPath }
               else { Join-Path (Get-Location).Path $EnvPath }
} else {
    $envPath = Join-Path $repoRoot '.env'
}

function Write-Step  { param($m) Write-Host "`n==> $m" -ForegroundColor Cyan }
function Write-Ok    { param($m) Write-Host "    [OK]   $m" -ForegroundColor Green }
function Write-Warn2 { param($m) Write-Host "    [WARN] $m" -ForegroundColor Yellow }
function Write-Err   { param($m) Write-Host "    [FAIL] $m" -ForegroundColor Red }

function Format-Masked {
    param([string]$Value)
    if ([string]::IsNullOrEmpty($Value)) { return '(vide)' }
    if ($Value.Length -le 12) { return ('*' * $Value.Length) + " (longueur $($Value.Length))" }
    return $Value.Substring(0, 8) + '****' + $Value.Substring($Value.Length - 4) + " (longueur $($Value.Length))"
}

function Test-TokenFormat {
    param([string]$Value)
    if ([string]::IsNullOrWhiteSpace($Value)) { return $false }
    return (($Value -match '^ghp_[A-Za-z0-9]{36}$') -or ($Value -match '^github_pat_[A-Za-z0-9_]{22,}$'))
}

function Get-EnvToken {
    param([string]$Path)
    if (-not (Test-Path -LiteralPath $Path)) { return $null }
    $line = [System.IO.File]::ReadAllLines($Path) |
            Where-Object { $_ -match '^[ \t]*GITHUB_TOKEN[ \t]*=' } |
            Select-Object -First 1
    if (-not $line) { return $null }
    $raw = ($line -split '=', 2)[1]
    return $raw.Trim().Trim('"').Trim("'")
}

function Test-SelfReference {
    <# Detecte la forme piege GITHUB_TOKEN="${GITHUB_TOKEN}" (s'evalue a vide). #>
    param([string]$Value)
    if ([string]::IsNullOrEmpty($Value)) { return $false }
    return ($Value -match '^\$\{?\s*GITHUB_TOKEN\s*\}?$')
}

function Get-UserEnvToken {
    <# Variable d'environnement Windows (scope User) : elle est PRIORITAIRE sur .env. #>
    return [Environment]::GetEnvironmentVariable('GITHUB_TOKEN', 'User')
}

function Set-EnvToken {
    <# Remplace la ligne GITHUB_TOKEN en preservant BOM / fins de ligne. #>
    param([string]$Path, [string]$NewToken)

    $bytes  = [System.IO.File]::ReadAllBytes($Path)
    $hasBom = ($bytes.Length -ge 3 -and $bytes[0] -eq 0xEF -and $bytes[1] -eq 0xBB -and $bytes[2] -eq 0xBF)
    $text   = [System.Text.Encoding]::UTF8.GetString($bytes)
    if ($text.Length -gt 0 -and $text[0] -eq [char]0xFEFF) { $text = $text.Substring(1) }

    $nl = if ($text.Contains("`r`n")) { "`r`n" } else { "`n" }
    $lines  = $text -split "\r?\n"
    $found  = $false

    for ($i = 0; $i -lt $lines.Count; $i++) {
        if ($lines[$i] -match '^[ \t]*GITHUB_TOKEN[ \t]*=') {
            $lines[$i] = 'GITHUB_TOKEN=' + $NewToken
            $found = $true
        }
    }

    if (-not $found) {
        $lines = @($lines) + @('GITHUB_TOKEN=' + $NewToken, '')
    }

    $output = ($lines -join $nl)
    [System.IO.File]::WriteAllText($Path, $output, (New-Object System.Text.UTF8Encoding($hasBom)))
    return $(if ($found) { 'remplacee' } else { 'ajoutee' })
}

function Test-GitHubAccess {
    param([string]$Value)
    try { [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12 } catch { }

    $headers = @{
        Authorization  = "token $Value"
        Accept         = 'application/vnd.github+json'
        'User-Agent'   = 'SmartContractDevPipeline/2.0'
    }
    try {
        $user = Invoke-RestMethod -Uri 'https://api.github.com/user' -Headers $headers -TimeoutSec 25 -ErrorAction Stop
        Write-Ok "Token valide - connecte en tant que : $($user.login)"
        if ($user.name) { Write-Host "           nom : $($user.name)" -ForegroundColor Gray }
        return $true
    }
    catch {
        $status = $null
        try { $status = $_.Exception.Response.StatusCode.value__ } catch { }
        switch ($status) {
            401 { Write-Err "HTTP 401 - token invalide, revoque ou expire." }
            403 { Write-Err "HTTP 403 - token valide mais scopes insuffisants (cocher 'repo' + 'workflow')." }
            404 { Write-Err "HTTP 404 - endpoint inaccessible avec ce token." }
            default {
                if ($status) { Write-Err "HTTP $status - $($_.Exception.Message)" }
                else { Write-Err "Echec reseau : $($_.Exception.Message)" }
            }
        }
        return $false
    }
}

function Repair-GitRemote {
    <# Retire un identifiant en clair de l'URL du remote origin. #>
    $url = (git -C $repoRoot remote get-url origin 2>$null)
    if (-not $url) { Write-Warn2 "Aucun remote 'origin' - rien a faire."; return }

    $clean = $url -replace '//[^/@]+@', '//'
    if ($clean -eq $url) {
        Write-Ok "URL du remote deja propre : $clean"
        return
    }
    git -C $repoRoot remote set-url origin $clean
    Write-Ok "Token retire de l'URL du remote."
    Write-Host "           avant : $($url -replace '(gh[op]_|github_pat_)[A-Za-z0-9_]+', '$1****MASQUE****')" -ForegroundColor Gray
    Write-Host "           apres : $clean" -ForegroundColor Gray
    Write-Warn2 "Verifier aussi %USERPROFILE%\.git-credentials (helper 'store')."
}

# ==============================================================================
# Execution
# ==============================================================================

Write-Host "`n=============================================================" -ForegroundColor Cyan
Write-Host " Mise a jour du GITHUB_TOKEN - $repoRoot" -ForegroundColor Cyan
Write-Host "=============================================================" -ForegroundColor Cyan

if (-not (Test-Path -LiteralPath $envPath)) {
    Write-Err ".env introuvable : $envPath"
    Write-Host "        Creer d'abord le fichier : Copy-Item .env.example .env" -ForegroundColor Yellow
    exit 1
}

# --- [0] Rappel securite sur le .gitignore ------------------------------------
Write-Step "[0/5] Verification du .gitignore"
$ignored = $null
try { $ignored = git -C $repoRoot check-ignore -v .env 2>$null } catch { }
if ($ignored) { Write-Ok ".env est bien ignore par git ($ignored)" }
else { Write-Warn2 ".env ne semble PAS ignore par git - ajouter '.env' au .gitignore." }

# --- [1] Etat actuel ----------------------------------------------------------
Write-Step "[1/5] Valeur actuelle"
$currentToken = Get-EnvToken -Path $envPath
if ($null -eq $currentToken) {
    Write-Warn2 "Aucune ligne GITHUB_TOKEN dans .env (elle sera ajoutee)."
} elseif (Test-SelfReference $currentToken) {
    Write-Err "Le .env contient une AUTO-REFERENCE : GITHUB_TOKEN=`"`${GITHUB_TOKEN}`""
    Write-Host "        Cette forme s'evalue a VIDE (python-dotenv ne la resout pas dans le fichier)." -ForegroundColor Yellow
    Write-Host "        Il faut y mettre la vraie valeur du token." -ForegroundColor Yellow
} else {
    Write-Host "    .env  GITHUB_TOKEN = $(Format-Masked $currentToken)" -ForegroundColor Gray
    if (-not (Test-TokenFormat $currentToken)) {
        Write-Warn2 "Format non conforme (placeholder, troncature ou caracteres parasites)."
    }
}

# --- [1bis] Variable Windows : elle MASQUE le .env ----------------------------
$userToken = Get-UserEnvToken
if ($userToken) {
    Write-Host "    User  GITHUB_TOKEN = $(Format-Masked $userToken)  <- prioritaire sur .env" -ForegroundColor Yellow
    Write-Warn2 "Cette variable Windows ecrase la valeur du .env pour python-dotenv et pydantic."
    if ($currentToken -and -not (Test-SelfReference $currentToken) -and ($userToken -ne $currentToken)) {
        Write-Warn2 "La variable Windows et le .env DIFFERENT : c'est la variable Windows qui gagne."
    }
} else {
    Write-Host "    User  GITHUB_TOKEN = (non definie)" -ForegroundColor DarkGray
}

# --- Mode nettoyage de la variable Windows ------------------------------------
if ($ClearUserEnv) {
    Write-Step "Suppression de la variable d'environnement Windows"
    [Environment]::SetEnvironmentVariable('GITHUB_TOKEN', $null, 'User')
    Write-Ok "Variable User supprimee. Fermer/rouvrir le terminal pour la voir disparaitre."
    exit 0
}

# --- [2] Mode test seul -------------------------------------------------------
if ($TestOnly) {
    # Le token EFFECTIF est la variable Windows si elle existe, sinon la ligne .env.
    $effective = if ($userToken) { $userToken } else { $currentToken }
    Write-Host "    Token effectivement utilise : $(if ($userToken) { 'variable Windows (User)' } else { '.env' })" -ForegroundColor Gray
    if (-not $effective) { Write-Err "Rien a tester (variable absente et .env vide)."; exit 1 }
    if (-not (Test-TokenFormat $effective)) {
        Write-Err "Token effectif non conforme : $(Format-Masked $effective)"
        if ($currentToken -and (Test-SelfReference $currentToken)) {
            Write-Host "        Cause : .env contient l'auto-reference \${GITHUB_TOKEN}." -ForegroundColor Yellow
        }
        exit 1
    }
    Write-Step "[2/2] Test de l'API GitHub"
    if (Test-GitHubAccess -Value $effective) { exit 0 } else { exit 1 }
}

# --- Mode nettoyage de la remote uniquement -----------------------------------
if ($FixGitRemote -and -not $Token -and -not $TestOnly) {
    Write-Step "Nettoyage du remote git"
    Repair-GitRemote
    exit 0
}

# --- [3] Recuperation du nouveau token ---------------------------------------
Write-Step "[2/5] Saisie du nouveau token"
$newToken = $Token

if (-not $newToken) {
    Write-Host "    Colle ton token GitHub puis Entree (la saisie est masquee)." -ForegroundColor Gray
    Write-Host "    Creation : https://github.com/settings/tokens  ->  Generate new token (classic)" -ForegroundColor Gray
    Write-Host "    Scopes recommandes : repo, workflow" -ForegroundColor Gray
    Write-Host ""
    $secure = Read-Host "    Token GitHub" -AsSecureString
    $bstr   = [System.Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure)
    try   { $newToken = [System.Runtime.InteropServices.Marshal]::PtrToStringBSTR($bstr) }
    finally { [System.Runtime.InteropServices.Marshal]::ZeroFreeBSTR($bstr) }
}

$newToken = $newToken.Trim().Trim('"').Trim("'")

if (-not (Test-TokenFormat $newToken)) {
    Write-Err "Format invalide : $(Format-Masked $newToken)"
    Write-Host "        Attendu : ghp_ suivi de 36 caracteres alphanumeriques." -ForegroundColor Yellow
    Write-Host "        Un placeholder comme 'ghp_ton_nouveau_token_ici' n'est PAS un token." -ForegroundColor Yellow
    exit 1
}
Write-Ok "Format valide : $(Format-Masked $newToken)"

# --- [4] Sauvegarde + ecriture ------------------------------------------------
Write-Step "[3/5] Sauvegarde et mise a jour de .env"
$backup = $envPath + '.bak-' + (Get-Date -Format 'yyyyMMdd-HHmmss')
Copy-Item -LiteralPath $envPath -Destination $backup -Force
Write-Ok "Sauvegarde : $(Split-Path -Leaf $backup)"

$action = Set-EnvToken -Path $envPath -NewToken $newToken
Write-Ok "Ligne GITHUB_TOKEN $action."

$check = Get-EnvToken -Path $envPath
Write-Host "    Verification : GITHUB_TOKEN = $(Format-Masked $check)" -ForegroundColor Gray
if ($check -ne $newToken) {
    Write-Err "Le fichier ne contient pas la valeur attendue. Restauration..."
    Copy-Item -LiteralPath $backup -Destination $envPath -Force
    exit 1
}

# --- [5] Test reseau ----------------------------------------------------------
if (-not $NoNetworkTest) {
    Write-Step "[4/5] Test de l'API GitHub"
    $ok = Test-GitHubAccess -Value $newToken
} else {
    $ok = $true
    Write-Warn2 "Test reseau ignore (-NoNetworkTest)."
}

# --- [6] Remote git -----------------------------------------------------------
if ($FixGitRemote) {
    Write-Step "[5/5] Nettoyage du remote git"
    Repair-GitRemote
}

# --- [7] Variable Windows (option) --------------------------------------------
if ($SetUserEnv) {
    Write-Step "Mise a jour de la variable d'environnement Windows (User)"
    [Environment]::SetEnvironmentVariable('GITHUB_TOKEN', $newToken, 'User')
    Write-Ok "Variable User mise a jour. Fermer/rouvrir le terminal pour qu'elle prenne effet."
}

# --- Nettoyage memoire --------------------------------------------------------
$newToken = $null
$currentToken = $null
[System.GC]::Collect()

Write-Host "`n=============================================================" -ForegroundColor Cyan
if ($ok) {
    Write-Host " Termine." -ForegroundColor Green
    Write-Host " Rappel : .env ne doit JAMAIS etre commite ni publie." -ForegroundColor Gray
    exit 0
} else {
    Write-Host " Le token a ete ecrit dans .env mais GitHub le refuse." -ForegroundColor Yellow
    Write-Host " Revoque-le et generes-en un nouveau : https://github.com/settings/tokens" -ForegroundColor Yellow
    exit 1
}