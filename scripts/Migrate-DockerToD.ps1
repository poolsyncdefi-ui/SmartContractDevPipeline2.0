#Requires -RunAsAdministrator
<#
.SYNOPSIS
    Migration de Docker Desktop de C: vers D:

.DESCRIPTION
    Script tout-en-un pour migrer Docker Desktop (application + données WSL)
    du disque C: vers le disque D:. Propose 3 stratégies :
      1. Réinstallation propre sur D: (recommandée)
      2. Migration des données WSL uniquement
      3. Lien symbolique rapide

.PARAMETER Strategy
    Stratégie de migration : Reinstall | WSLMove | Symlink | Auto (défaut: Auto)

.PARAMETER TargetDir
    Répertoire cible sur D: (défaut: D:\Docker)

.PARAMETER BackupDir
    Répertoire pour les sauvegardes (défaut: D:\Docker\backup)

.EXAMPLE
    .\Migrate-DockerToD.ps1
    .\Migrate-DockerToD.ps1 -Strategy WSLMove -TargetDir "D:\DockerData"
    .\Migrate-DockerToD.ps1 -Strategy Auto

.NOTES
    Nécessite PowerShell 7+ et droits administrateur.
    Auteur : Assistant pour SmartContractDevPipeline2.0
    Date   : 2026-09-10
#>

[CmdletBinding()]
param(
    [ValidateSet("Auto", "Reinstall", "WSLMove", "Symlink")]
    [string]$Strategy = "Auto",

    [string]$TargetDir = "D:\Docker",

    [string]$BackupDir = "D:\Docker\backup"
)

# ==============================================================================
# CONFIGURATION
# ==============================================================================
$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"

# Chemins connus
$DOCKER_EXE_CANDIDATES = @(
    "D:\Program Files (x86)\Docker\Docker Desktop.exe",
    "C:\Program Files\Docker\Docker\Docker Desktop.exe",
    "D:\Docker\Docker Desktop.exe",
    "$env:LOCALAPPDATA\Programs\DockerDesktop\Docker Desktop.exe"
)

$LOG_FILE = Join-Path $PSScriptRoot "docker-migration-$(Get-Date -Format 'yyyyMMdd-HHmmss').log"

# ==============================================================================
# FONCTIONS UTILITAIRES
# ==============================================================================
function Write-Log {
    param(
        [string]$Message,
        [ValidateSet("INFO", "OK", "WARN", "ERROR", "STEP")]
        [string]$Level = "INFO"
    )

    $timestamp = Get-Date -Format "yyyy-MM-dd HH:mm:ss"
    $line = "[$timestamp][$Level] $Message"

    # Console avec couleurs
    switch ($Level) {
        "OK"    { Write-Host $line -ForegroundColor Green }
        "WARN"  { Write-Host $line -ForegroundColor Yellow }
        "ERROR" { Write-Host $line -ForegroundColor Red }
        "STEP"  { Write-Host "`n$line" -ForegroundColor Cyan }
        default { Write-Host $line }
    }

    # Fichier log
    Add-Content -Path $LOG_FILE -Value $line -ErrorAction SilentlyContinue
}

function Write-Banner {
    param([string]$Text)
    $line = "=" * 70
    Write-Host "`n$line" -ForegroundColor Cyan
    Write-Host " $Text" -ForegroundColor Cyan
    Write-Host "$line" -ForegroundColor Cyan
}

function Test-AdminRights {
    $current = [Security.Principal.WindowsPrincipal]::new(
        [Security.Principal.WindowsIdentity]::GetCurrent()
    )
    return $current.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
}

function Get-DockerExePath {
    foreach ($path in $DOCKER_EXE_CANDIDATES) {
        if (Test-Path $path) { return $path }
    }
    return $null
}

function Get-FolderSize {
    param([string]$Path)
    if (-not (Test-Path $Path)) { return 0 }
    $size = (Get-ChildItem $Path -Recurse -File -ErrorAction SilentlyContinue |
             Measure-Object -Property Length -Sum).Sum
    return [math]::Round($size / 1GB, 2)
}

function Test-DockerRunning {
    try {
        $null = docker info 2>$null
        return $LASTEXITCODE -eq 0
    } catch {
        return $false
    }
}

function Stop-DockerCompletely {
    Write-Log "Arrêt de Docker Desktop..." "STEP"

    # Arrêter les processus
    Get-Process "Docker Desktop", "com.docker.backend", "com.docker.build" `
        -ErrorAction SilentlyContinue | Stop-Process -Force
    Start-Sleep -Seconds 3

    # Arrêter WSL
    wsl --shutdown 2>$null
    Start-Sleep -Seconds 2

    # Vérifier
    $remaining = Get-Process | Where-Object { $_.ProcessName -like "*docker*" }
    if ($remaining) {
        Write-Log "Processus Docker résiduels : $($remaining.ProcessName -join ', ')" "WARN"
        $remaining | Stop-Process -Force -ErrorAction SilentlyContinue
        Start-Sleep -Seconds 2
    }

    Write-Log "Docker arrêté" "OK"
}

function Start-DockerAndWait {
    param(
        [string]$DockerExe,
        [int]$TimeoutSeconds = 120
    )

    Write-Log "Démarrage de Docker Desktop..." "STEP"
    Start-Process $DockerExe

    $waited = 0
    while ($waited -lt $TimeoutSeconds) {
        Start-Sleep -Seconds 3
        $waited += 3
        if (Test-DockerRunning) {
            Write-Log "Docker prêt après ${waited}s" "OK"
            return $true
        }
        Write-Host "  ... attente ($waited/$TimeoutSeconds s)" -ForegroundColor Gray
    }

    Write-Log "Timeout : Docker n'a pas démarré en ${TimeoutSeconds}s" "ERROR"
    return $false
}

# ==============================================================================
# DIAGNOSTIC INITIAL
# ==============================================================================
function Invoke-Diagnostic {
    Write-Banner "DIAGNOSTIC INITIAL"

    # --- Vérification admin
    if (-not (Test-AdminRights)) {
        Write-Log "Ce script nécessite des droits administrateur" "ERROR"
        throw "Droits admin requis"
    }
    Write-Log "Droits administrateur OK" "OK"

    # --- Version PowerShell
    Write-Log "PowerShell : $($PSVersionTable.PSVersion)" "INFO"

    # --- Docker Desktop installé ?
    $dockerExe = Get-DockerExePath
    if (-not $dockerExe) {
        Write-Log "Docker Desktop introuvable" "ERROR"
        throw "Docker Desktop doit être installé"
    }
    Write-Log "Docker Desktop : $dockerExe" "OK"

    # --- Emplacement des données actuelles
    Write-Banner "EMPLACEMENT DES DONNÉES ACTUELLES"

    $locations = @{
        "WSL Data (images/conteneurs)"    = "$env:LOCALAPPDATA\Docker\wsl"
        "Docker Desktop Data"             = "$env:LOCALAPPDATA\Docker"
        "ProgramData Docker"              = "C:\ProgramData\DockerDesktop"
        "ProgramData Docker (config)"     = "C:\ProgramData\Docker"
        "WSL Docker Desktop (distro)"     = "$env:LOCALAPPDATA\Docker\wsl\distro"
    }

    $totalSize = 0
    foreach ($name in $locations.Keys) {
        $path = $locations[$name]
        if (Test-Path $path) {
            $size = Get-FolderSize $path
            $totalSize += $size
            Write-Log "  $name : $path ($size GB)" "INFO"
        } else {
            Write-Log "  $name : absent" "INFO"
        }
    }

    Write-Log "`nTotal données Docker : $totalSize GB" "INFO"

    # --- Espace disque
    Write-Banner "ESPACE DISQUE"
    Get-PSDrive -PSProvider FileSystem |
        Where-Object { $_.Name -in @("C", "D") } |
        ForEach-Object {
            $used = [math]::Round($_.Used / 1GB, 2)
            $free = [math]::Round($_.Free / 1GB, 2)
            Write-Log "  $($_.Name): : $used GB utilisés, $free GB libres" "INFO"
        }

    # --- Images/conteneurs existants
    if (Test-DockerRunning) {
        Write-Banner "IMAGES ET CONTENEURS EXISTANTS"
        $images = docker images --format "{{.Repository}}:{{.Tag}}" 2>$null
        $containers = docker ps -a --format "{{.Names}}" 2>$null
        $volumes = docker volume ls --format "{{.Name}}" 2>$null

        Write-Log "  Images     : $($images.Count)" "INFO"
        Write-Log "  Conteneurs : $($containers.Count)" "INFO"
        Write-Log "  Volumes    : $($volumes.Count)" "INFO"
    }

    return @{
        DockerExe   = $dockerExe
        TotalSize   = $totalSize
    }
}

# ==============================================================================
# STRATÉGIE 1 : RÉINSTALLATION PROPRE
# ==============================================================================
function Invoke-StrategyReinstall {
    Write-Banner "STRATÉGIE 1 : RÉINSTALLATION PROPRE SUR D:"

    Write-Log "Cette stratégie va :" "INFO"
    Write-Log "  1. Sauvegarder les images Docker (docker save)" "INFO"
    Write-Log "  2. Désinstaller Docker Desktop de C:" "INFO"
    Write-Log "  3. Réinstaller avec --installation-dir=$TargetDir" "INFO"
    Write-Log "  4. Restaurer les images" "INFO"
    Write-Log "`nDurée estimée : 20-40 minutes" "INFO"

    $confirm = Read-Host "`nContinuer ? (o/N)"
    if ($confirm -notmatch "^[oOyY]") {
        Write-Log "Annulé par l'utilisateur" "WARN"
        return
    }

    # --- Étape 1 : Sauvegarder les images
    Write-Log "`n[1/4] Sauvegarde des images Docker..." "STEP"

    if (-not (Test-Path $BackupDir)) {
        New-Item -ItemType Directory -Path $BackupDir -Force | Out-Null
    }

    if (Test-DockerRunning) {
        $images = docker images --format "{{.Repository}}:{{.Tag}}" 2>$null |
                  Where-Object { $_ -notmatch "<none>" }

        if ($images.Count -gt 0) {
            Write-Log "  $($images.Count) image(s) à sauvegarder" "INFO"

            $imageListFile = Join-Path $BackupDir "docker-images.txt"
            $images | Set-Content $imageListFile

            # Sauvegarder toutes les images dans un seul tar (plus efficace)
            $tarFile = Join-Path $BackupDir "docker-images-backup.tar"
            Write-Log "  Export vers $tarFile..." "INFO"

            $imageArgs = $images -join " "
            docker save -o $tarFile $images
            if ($LASTEXITCODE -eq 0) {
                Write-Log "  Export réussi ($(Get-FolderSize $BackupDir) GB)" "OK"
            } else {
                Write-Log "  Échec de l'export des images" "ERROR"
                return
            }
        } else {
            Write-Log "  Aucune image à sauvegarder" "INFO"
        }
    }

    # --- Étape 2 : Désinstaller Docker Desktop
    Write-Log "`n[2/4] Désinstallation de Docker Desktop..." "STEP"

    $uninstallKeys = @(
        "HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\*",
        "HKCU:\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\*"
    )

    $dockerUninstall = Get-ItemProperty $uninstallKeys -ErrorAction SilentlyContinue |
        Where-Object { $_.DisplayName -like "*Docker Desktop*" } |
        Select-Object -First 1

    if ($dockerUninstall) {
        $uninstallCmd = $dockerUninstall.UninstallString
        Write-Log "  UninstallString : $uninstallCmd" "INFO"

        # Extraire le chemin de l'exe
        if ($uninstallCmd -match '^"([^"]+)"\s*(.*)$') {
            $exe = $Matches[1]
            $args = $Matches[2]
            Write-Log "  Lancement : $exe $args" "INFO"

            if ($args -match "installer") {
                # C'est l'installer, utiliser --quiet
                & $exe uninstall --quiet
            } else {
                Start-Process $exe -ArgumentList $args -Wait
            }
        } else {
            Write-Log "  Format UninstallString inattendu, désinstallation manuelle requise" "WARN"
            Write-Host "`nDésinstallez Docker Desktop manuellement via Paramètres Windows." -ForegroundColor Yellow
            Read-Host "Appuyez sur Entrée une fois la désinstallation terminée"
        }

        Write-Log "  Désinstallation terminée" "OK"
    } else {
        Write-Log "  Docker Desktop non trouvé dans le registre" "WARN"
    }

    # --- Étape 3 : Réinstaller sur D:
    Write-Log "`n[3/4] Réinstallation sur $TargetDir..." "STEP"

    $installerPath = Read-Host "Chemin vers Docker Desktop Installer.exe (ex: D:\Downloads\DockerDesktopInstaller.exe)"
    if (-not (Test-Path $installerPath)) {
        Write-Log "Installeur introuvable : $installerPath" "ERROR"
        Write-Log "Téléchargez-le depuis https://www.docker.com/products/docker-desktop/" "INFO"
        return
    }

    $wslDataRoot = Join-Path $TargetDir "data"
    Write-Log "  Installation dans : $TargetDir" "INFO"
    Write-Log "  Données WSL dans : $wslDataRoot" "INFO"

    # Utiliser cmd.exe car Docker Installer exige des args spécifiques
    $cmd = "start /w `"`" `"$installerPath`" install -accept-license --installation-dir=`"$TargetDir`" --wsl-default-data-root=`"$wslDataRoot`""
    Write-Log "  Commande : $cmd" "INFO"

    cmd.exe /c $cmd

    if ($LASTEXITCODE -ne 0) {
        Write-Log "  Échec de l'installation (code: $LASTEXITCODE)" "ERROR"
        return
    }

    Write-Log "  Installation terminée" "OK"

    # --- Étape 4 : Redémarrer et restaurer
    Write-Log "`n[4/4] Redémarrage et restauration..." "STEP"

    $newExe = Join-Path $TargetDir "Docker Desktop.exe"
    if (-not (Test-Path $newExe)) {
        $newExe = Get-DockerExePath
    }

    if (-not (Start-DockerAndWait -DockerExe $newExe)) {
        Write-Log "Docker n'a pas démarré" "ERROR"
        return
    }

    # Restaurer les images
    $tarFile = Join-Path $BackupDir "docker-images-backup.tar"
    if (Test-Path $tarFile) {
        Write-Log "Restauration des images depuis $tarFile..." "INFO"
        docker load -i $tarFile
        if ($LASTEXITCODE -eq 0) {
            Write-Log "Images restaurées" "OK"
        } else {
            Write-Log "Échec de la restauration" "ERROR"
        }
    }

    Write-Log "`nRéinstallation terminée avec succès" "OK"
}

# ==============================================================================
# STRATÉGIE 2 : MIGRATION WSL
# ==============================================================================
function Invoke-StrategyWSLMove {
    Write-Banner "STRATÉGIE 2 : MIGRATION DES DONNÉES WSL"

    Write-Log "Cette stratégie va :" "INFO"
    Write-Log "  1. Arrêter Docker et WSL" "INFO"
    Write-Log "  2. Exporter les distributions WSL Docker" "INFO"
    Write-Log "  3. Les réimporter dans $TargetDir" "INFO"
    Write-Log "  4. Redémarrer Docker" "INFO"
    Write-Log "`nDurée estimée : 10-30 minutes (selon la taille)" "INFO"

    $confirm = Read-Host "`nContinuer ? (o/N)"
    if ($confirm -notmatch "^[oOyY]") {
        Write-Log "Annulé par l'utilisateur" "WARN"
        return
    }

    # --- Étape 1 : Arrêter Docker
    Write-Log "`n[1/5] Arrêt de Docker et WSL..." "STEP"
    Stop-DockerCompletely

    # --- Étape 2 : Préparer les dossiers
    Write-Log "`n[2/5] Préparation des dossiers..." "STEP"
    $wslTargetDir = Join-Path $TargetDir "wsl"
    $exportDir = Join-Path $BackupDir "wsl-export"

    New-Item -ItemType Directory -Path $wslTargetDir -Force | Out-Null
    New-Item -ItemType Directory -Path $exportDir -Force | Out-Null

    Write-Log "  Cible : $wslTargetDir" "INFO"
    Write-Log "  Export: $exportDir" "INFO"

    # --- Étape 3 : Exporter les distributions
    Write-Log "`n[3/5] Export des distributions WSL Docker..." "STEP"

    $distributions = @("docker-desktop", "docker-desktop-data")
    $exported = @()

    foreach ($distro in $distributions) {
        $exists = wsl --list --quiet 2>$null | Where-Object { $_ -match $distro }
        if (-not $exists) {
            Write-Log "  Distribution $distro non trouvée, skip" "WARN"
            continue
        }

        $tarFile = Join-Path $exportDir "$distro.tar"
        Write-Log "  Export de $distro vers $tarFile..." "INFO"

        wsl --export $distro $tarFile
        if ($LASTEXITCODE -eq 0) {
            $size = [math]::Round((Get-Item $tarFile).Length / 1GB, 2)
            Write-Log "  Export réussi ($size GB)" "OK"
            $exported += @{ Name = $distro; Tar = $tarFile }
        } else {
            Write-Log "  Échec de l'export de $distro" "ERROR"
            return
        }
    }

    # --- Étape 4 : Désenregistrer et réimporter
    Write-Log "`n[4/5] Désenregistrement et réimportation..." "STEP"

    foreach ($item in $exported) {
        $distro = $item.Name
        $tarFile = $item.Tar

        # Désenregistrer
        Write-Log "  Désenregistrement de $distro..." "INFO"
        wsl --unregister $distro
        if ($LASTEXITCODE -ne 0) {
            Write-Log "  Échec du désenregistrement de $distro" "ERROR"
            return
        }

        # Réimporter
        $newPath = Join-Path $wslTargetDir $distro
        Write-Log "  Réimportation vers $newPath..." "INFO"
        wsl --import $distro $newPath $tarFile --version 2
        if ($LASTEXITCODE -eq 0) {
            Write-Log "  Réimportation réussie" "OK"
        } else {
            Write-Log "  Échec de la réimportation" "ERROR"
            return
        }
    }

    # --- Étape 5 : Redémarrer Docker
    Write-Log "`n[5/5] Redémarrage de Docker..." "STEP"
    $dockerExe = Get-DockerExePath
    if (-not (Start-DockerAndWait -DockerExe $dockerExe)) {
        Write-Log "Docker n'a pas démarré" "ERROR"
        return
    }

    Write-Log "`nMigration WSL terminée avec succès" "OK"
    Write-Log "Vous pouvez supprimer les exports dans $exportDir" "INFO"
}

# ==============================================================================
# STRATÉGIE 3 : LIEN SYMBOLIQUE
# ==============================================================================
function Invoke-StrategySymlink {
    Write-Banner "STRATÉGIE 3 : LIEN SYMBOLIQUE"

    Write-Log "Cette stratégie va :" "INFO"
    Write-Log "  1. Arrêter Docker" "INFO"
    Write-Log "  2. Déplacer les données vers $TargetDir" "INFO"
    Write-Log "  3. Créer un lien symbolique C: → D:" "INFO"
    Write-Log "  4. Redémarrer Docker" "INFO"
    Write-Log "`nDurée estimée : 5-15 minutes" "INFO"
    Write-Log "`n⚠️  Attention : cette méthode casse si Windows Update ou Docker" "WARN"
    Write-Log "   réinitialise les permissions NTFS." "WARN"

    $confirm = Read-Host "`nContinuer ? (o/N)"
    if ($confirm -notmatch "^[oOyY]") {
        Write-Log "Annulé par l'utilisateur" "WARN"
        return
    }

    # --- Étape 1 : Arrêter Docker
    Write-Log "`n[1/5] Arrêt de Docker..." "STEP"
    Stop-DockerCompletely

    # --- Étape 2 : Déterminer le dossier source
    Write-Log "`n[2/5] Détermination du dossier source..." "STEP"

    $sourceDir = "$env:LOCALAPPDATA\Docker"
    if (-not (Test-Path $sourceDir)) {
        Write-Log "Dossier source introuvable : $sourceDir" "ERROR"
        return
    }

    $sourceSize = Get-FolderSize $sourceDir
    Write-Log "  Source : $sourceDir ($sourceSize GB)" "INFO"

    # --- Étape 3 : Déplacer les données
    Write-Log "`n[3/5] Déplacement des données vers $TargetDir..." "STEP"

    if (-not (Test-Path $TargetDir)) {
        New-Item -ItemType Directory -Path $TargetDir -Force | Out-Null
    }

    $targetDataDir = Join-Path $TargetDir "data"

    if (Test-Path $targetDataDir) {
        Write-Log "  Cible existe déjà : $targetDataDir" "WARN"
        $confirm = Read-Host "  Écraser ? (o/N)"
        if ($confirm -notmatch "^[oOyY]") {
            Write-Log "Annulé" "WARN"
            return
        }
        Remove-Item -Recurse -Force $targetDataDir
    }

    Write-Log "  Copie en cours (peut prendre du temps)..." "INFO"
    robocopy $sourceDir $targetDataDir /E /MOVE /R:1 /W:1 /NFL /NDL /NJH /NJS | Out-Null

    if ($LASTEXITCODE -ge 8) {
        Write-Log "  Échec du déplacement (code robocopy: $LASTEXITCODE)" "ERROR"
        return
    }

    Write-Log "  Déplacement terminé" "OK"

    # --- Étape 4 : Créer le lien symbolique
    Write-Log "`n[4/5] Création du lien symbolique..." "STEP"

    # Le dossier source doit ne plus exister
    if (Test-Path $sourceDir) {
        Write-Log "  Suppression du dossier source résiduel..." "INFO"
        Remove-Item -Recurse -Force $sourceDir
    }

    # Créer un lien de type Jonction (plus fiable pour les dossiers locaux)
    $result = cmd.exe /c "mklink /J `"$sourceDir`" `"$targetDataDir`"" 2>&1

    if ($LASTEXITCODE -eq 0) {
        Write-Log "  Lien créé : $sourceDir → $targetDataDir" "OK"
    } else {
        Write-Log "  Échec de la création du lien : $result" "ERROR"
        return
    }

    # --- Étape 5 : Redémarrer Docker
    Write-Log "`n[5/5] Redémarrage de Docker..." "STEP"
    $dockerExe = Get-DockerExePath
    if (-not (Start-DockerAndWait -DockerExe $dockerExe)) {
        Write-Log "Docker n'a pas démarré" "ERROR"
        return
    }

    Write-Log "`nLien symbolique créé avec succès" "OK"
}

# ==============================================================================
# RECOMMANDATION AUTO
# ==============================================================================
function Get-RecommendedStrategy {
    param([hashtable]$Diag)

    # Si Docker Desktop est déjà sur D:, privilégier WSLMove
    if ($Diag.DockerExe -like "D:*") {
        Write-Log "Docker Desktop déjà sur D: → WSLMove recommandé" "INFO"
        return "WSLMove"
    }

    # Si les données font plus de 5 GB, privilégier WSLMove
    if ($Diag.TotalSize -gt 5) {
        Write-Log "Données > 5 GB → WSLMove recommandé" "INFO"
        return "WSLMove"
    }

    # Sinon, réinstallation propre
    Write-Log "Réinstallation propre recommandée" "INFO"
    return "Reinstall"
}

# ==============================================================================
# RAPPORT FINAL
# ==============================================================================
function Show-FinalReport {
    Write-Banner "RAPPORT FINAL"

    Write-Log "Log complet : $LOG_FILE" "INFO"

    # Vérifier l'emplacement des données
    $sourceDir = "$env:LOCALAPPDATA\Docker"
    if (Test-Path $sourceDir) {
        $item = Get-Item $sourceDir
        if ($item.LinkType) {
            Write-Log "  $sourceDir → $($item.Target) (lien $($item.LinkType))" "OK"
        } else {
            $size = Get-FolderSize $sourceDir
            Write-Log "  $sourceDir : $size GB (dossier physique)" "INFO"
        }
    }

    # État Docker
    if (Test-DockerRunning) {
        Write-Log "Docker Desktop : en cours d'exécution" "OK"
        $version = docker version --format "{{.Server.Version}}" 2>$null
        Write-Log "  Version serveur : $version" "INFO"
    } else {
        Write-Log "Docker Desktop : arrêté" "WARN"
    }

    # Espace disque
    Write-Log "`nEspace disque :" "INFO"
    Get-PSDrive -PSProvider FileSystem |
        Where-Object { $_.Name -in @("C", "D") } |
        ForEach-Object {
            $free = [math]::Round($_.Free / 1GB, 2)
            Write-Log "  $($_.Name): : $free GB libres" "INFO"
        }
}

# ==============================================================================
# MAIN
# ==============================================================================
function Main {
    Write-Banner "MIGRATION DOCKER DESKTOP : C: → D:"
    Write-Log "Log : $LOG_FILE" "INFO"
    Write-Log "Stratégie : $Strategy" "INFO"
    Write-Log "Cible : $TargetDir" "INFO"
    Write-Log "Backup : $BackupDir" "INFO"

    # Créer le dossier backup
    if (-not (Test-Path $BackupDir)) {
        New-Item -ItemType Directory -Path $BackupDir -Force | Out-Null
    }

    try {
        # --- Diagnostic
        $diag = Invoke-Diagnostic

        # --- Choix de la stratégie
        if ($Strategy -eq "Auto") {
            $recommended = Get-RecommendedStrategy -Diag $diag
            Write-Banner "STRATÉGIE RECOMMANDÉE : $recommended"
            Write-Log "Souhaitez-vous utiliser la stratégie recommandée ?" "INFO"
            Write-Host "`nOptions :" -ForegroundColor White
            Write-Host "  1. Reinstall  (désinstaller + réinstaller sur D:)" -ForegroundColor Gray
            Write-Host "  2. WSLMove    (migrer les données WSL)" -ForegroundColor Gray
            Write-Host "  3. Symlink    (lien symbolique, rapide mais fragile)" -ForegroundColor Gray
            Write-Host "  Entrée      : utiliser la stratégie recommandée ($recommended)" -ForegroundColor Gray
            Write-Host "  q           : quitter" -ForegroundColor Gray

            $choice = Read-Host "`nVotre choix"
            switch ($choice) {
                "1" { $Strategy = "Reinstall" }
                "2" { $Strategy = "WSLMove" }
                "3" { $Strategy = "Symlink" }
                "q" { Write-Log "Quitté par l'utilisateur" "WARN"; return }
                default { $Strategy = $recommended }
            }
        }

        Write-Log "`nStratégie sélectionnée : $Strategy" "INFO"

        # --- Exécution
        switch ($Strategy) {
            "Reinstall" { Invoke-StrategyReinstall }
            "WSLMove"   { Invoke-StrategyWSLMove }
            "Symlink"   { Invoke-StrategySymlink }
        }

        # --- Rapport final
        Show-FinalReport

    } catch {
        Write-Log "ERREUR FATALE : $_" "ERROR"
        Write-Log "Stack : $($_.ScriptStackTrace)" "ERROR"
        Write-Log "Consultez le log : $LOG_FILE" "INFO"
        exit 1
    }
}

# ==============================================================================
# POINT D'ENTRÉE
# ==============================================================================
Main