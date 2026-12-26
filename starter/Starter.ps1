# Holt die neueste Fassung von The Clubconnector von GitHub und startet sie. Laeuft mit Windows PowerShell 5.1.
#
# Einmal einrichten: Befehl aus der README in PowerShell einfuegen. Danach die Verknuepfung auf dem Desktop benutzen.
# Einstellungen, Schlaege und Videos bleiben: Den Tausch macht das Programm selbst (src/updater.py), auch das Zurueck bei Fehlern.
# Nur ASCII in dieser Datei: PowerShell 5.1 liest Dateien ohne BOM in der alten Windows-Kodierung.
param([string]$Ordner = '', [switch]$NurHolen)

& {
    $ErrorActionPreference = 'Stop'
    $ProgressPreference = 'SilentlyContinue'
    [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12
    $repo = 'Monaco85/Golfsimulator-Connector'
    $quelle = "https://raw.githubusercontent.com/$repo/handy-schlagaufnahme/starter/Starter.ps1"
    $exeName = 'TheClubconnector.exe'
    $ue = [string][char]0xFC; $ae = [string][char]0xE4; $punkte = "..."
    $system = Join-Path $env:SystemRoot 'System32'

    function Get-Build([string]$wo) {
        $zahl = 0
        $datei = Join-Path $wo 'build.txt'
        if (Test-Path -LiteralPath $datei) { [void][int]::TryParse((Get-Content -LiteralPath $datei -Raw).Trim(), [ref]$zahl) }
        return $zahl
    }

    function Find-Neueste {
        $antwort = Invoke-RestMethod -Uri "https://api.github.com/repos/$repo/releases?per_page=100" -TimeoutSec 15 -Headers @{ 'User-Agent' = 'TheClubconnector' }
        $beste = $null
        foreach ($release in $antwort) {
            if ($release.draft -or $release.tag_name -notmatch '^clubconnector-build-(\d+)$') { continue }
            $build = [int]$Matches[1]
            foreach ($datei in $release.assets) {
                if ($datei.name -eq "TheClubconnector-Windows-$build.zip" -and "$($datei.digest)" -match '^sha256:([0-9a-f]{64})$' -and
                    $datei.browser_download_url.StartsWith("https://github.com/$repo/releases/download/") -and (-not $beste -or $build -gt $beste.Build)) {
                    $beste = [pscustomobject]@{ Build = $build; Url = $datei.browser_download_url; Summe = "$($datei.digest)".Substring(7); Groesse = $datei.size }
                }
            }
        }
        return $beste
    }

    # Laedt und prueft die ZIP in _update und gibt den Ordner mit der neuen Fassung zurueck
    function Get-Fassung($fassung, [string]$ziel) {
        $ablage = Join-Path $ziel '_update'
        if (Test-Path -LiteralPath $ablage) { Remove-Item -LiteralPath $ablage -Recurse -Force }
        [void](New-Item -ItemType Directory -Path $ablage -Force)
        $zip = Join-Path $ablage 'neu.zip'
        Write-Host ("Lade Build {0} ({1:N0} MB) {2}" -f $fassung.Build, ($fassung.Groesse / 1MB), $punkte)
        & (Join-Path $system 'curl.exe') --location --fail --retry 3 --progress-bar --output $zip $fassung.Url | Out-Host
        if ($LASTEXITCODE -ne 0) { throw 'Der Download ist abgebrochen.' }
        if ((Get-FileHash -LiteralPath $zip -Algorithm SHA256).Hash -ne $fassung.Summe) { throw "Die geladene Datei ist unvollst${ae}ndig oder ver${ae}ndert." }
        Write-Host "Entpacke $punkte"
        & (Join-Path $system 'tar.exe') -xf $zip -C $ablage | Out-Host
        if ($LASTEXITCODE -ne 0) { throw 'Das Entpacken hat nicht geklappt.' }
        Remove-Item -LiteralPath $zip -Force
        $neu = Join-Path $ablage 'TheClubconnector'
        if (-not (Test-Path -LiteralPath (Join-Path $neu $exeName)) -or (Get-Build $neu) -ne $fassung.Build) { throw 'In der geladenen Datei fehlt das Programm.' }
        return $neu
    }

    # Vorhandenes Programm, damit Einstellungen und gelernte Schlaege weiterbenutzt werden
    function Find-Programm {
        $laeuft = Get-Process -Name 'TheClubconnector' -ErrorAction SilentlyContinue | Where-Object { $_.Path } | Select-Object -First 1
        if ($laeuft) { return Split-Path $laeuft.Path }
        $orte = @([Environment]::GetFolderPath('Desktop'), [Environment]::GetFolderPath('MyDocuments'), (Join-Path $env:USERPROFILE 'Downloads'), $env:USERPROFILE) |
            Where-Object { $_ -and (Test-Path -LiteralPath $_) }
        $funde = foreach ($ort in $orte) {
            $tiefe = if ($ort -eq $env:USERPROFILE) { 1 } else { 3 }
            Get-ChildItem -LiteralPath $ort -Filter $exeName -File -Recurse -Depth $tiefe -ErrorAction SilentlyContinue | Where-Object { $_.FullName -notmatch '\\_update\\' }
        }
        # Der zuletzt benutzte Ordner gewinnt
        $funde | Sort-Object -Property @{ Expression = {
            $werte = Join-Path $_.DirectoryName 'appdata\settings.json'
            if (Test-Path -LiteralPath $werte) { (Get-Item -LiteralPath $werte).LastWriteTime } else { [datetime]::MinValue } } } |
            Select-Object -Last 1 | ForEach-Object { $_.DirectoryName }
    }

    function Set-Verknuepfung([string]$wo) {
        $starter = Join-Path $wo 'Starter.ps1'
        $shell = New-Object -ComObject WScript.Shell
        $link = $shell.CreateShortcut((Join-Path ([Environment]::GetFolderPath('Desktop')) 'The Clubconnector.lnk'))
        $link.TargetPath = Join-Path $system 'WindowsPowerShell\v1.0\powershell.exe'
        $link.Arguments = "-NoProfile -ExecutionPolicy Bypass -File `"$starter`""
        $link.WorkingDirectory = $wo
        $link.IconLocation = (Join-Path $wo $exeName) + ',0'
        $link.Description = 'Neueste Fassung holen und starten'
        $link.Save()
    }

    $einrichten = -not $PSCommandPath
    if (-not $Ordner) {
        if (-not $einrichten) { $Ordner = Split-Path $PSCommandPath }
        else {
            Write-Host "Suche ein vorhandenes Programm $punkte"
            $Ordner = Find-Programm
            if (-not $Ordner) { $Ordner = Join-Path $env:USERPROFILE 'TheClubconnector' }
        }
    }
    $exe = Join-Path $Ordner $exeName
    Write-Host "The Clubconnector in $Ordner"

    try {
        [void](New-Item -ItemType Directory -Path $Ordner -Force)
        if ($einrichten) {
            Invoke-WebRequest -Uri $quelle -OutFile (Join-Path $Ordner 'Starter.ps1') -UseBasicParsing
            Set-Verknuepfung $Ordner
            Write-Host "Auf dem Desktop liegt jetzt die Verkn${ue}pfung `"The Clubconnector`"."
        }
        $laeuft = Get-Process -Name 'TheClubconnector' -ErrorAction SilentlyContinue | Where-Object { $_.Path -and $_.Path -eq $exe }
        if ($laeuft) {
            Write-Host "Das Programm l${ae}uft schon. Zum Aktualisieren erst schlie${([char]0xDF)}en, dann noch einmal starten."
            Start-Sleep -Seconds 4
            return
        }
        $fassung = Find-Neueste
        $build = Get-Build $Ordner
        if ($fassung -and $fassung.Build -gt $build) {
            $neu = Get-Fassung $fassung $Ordner
            if ($NurHolen) { Write-Host "Build $($fassung.Build) liegt bereit in $neu"; return }
            if (Test-Path -LiteralPath $exe) {
                # Das neue Programm tauscht die Dateien selbst aus und startet sich danach. 0: es gibt keinen alten Prozess mehr
                Write-Host "Installiere Build $($fassung.Build) $punkte"
                Start-Process -FilePath (Join-Path $neu $exeName) -ArgumentList '--update-einspielen', "`"$Ordner`"", '0' -WorkingDirectory $neu
                return
            }
            Get-ChildItem -LiteralPath $neu -Force | Where-Object { $_.Name -ne 'Starter.ps1' -or -not (Test-Path -LiteralPath (Join-Path $Ordner 'Starter.ps1')) } |
                Move-Item -Destination $Ordner
            Remove-Item -LiteralPath (Join-Path $Ordner '_update') -Recurse -Force
        }
        else { Write-Host "Build $build ist die neueste Fassung." }
    }
    catch {
        Write-Host "Kein Update m$([char]0xF6)glich: $($_.Exception.Message)" -ForegroundColor Yellow
        if (-not (Test-Path -LiteralPath $exe)) { [void](Read-Host "Pr${ue}fe die Internetverbindung und versuche es noch einmal. Enter schlie${([char]0xDF)}t das Fenster"); return }
        Write-Host "Starte die vorhandene Fassung $punkte"
        Start-Sleep -Seconds 2
    }
    if (-not $NurHolen) { Start-Process -FilePath $exe -WorkingDirectory $Ordner }
}
