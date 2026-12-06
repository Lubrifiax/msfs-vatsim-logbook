# Carnet de vol : préparation et lancement du pont ou de l'écoute ATC sur le PC de jeu.
# Flight logbook: prepares and starts the bridge or the ATC listener on the gaming PC.
#
# Ce script est lisible : il vérifie Python, installe pour ton compte Windows les bibliothèques Python
# nécessaires (pip, depuis pypi.org) puis lance le programme Python du même dossier. Il ne demande pas les
# droits administrateur, sauf si Flight Simulator tourne lui-même en administrateur (SimConnect l'impose).
# This script is readable: it checks Python, installs the needed Python libraries for your Windows account
# (pip, from pypi.org), then starts the Python program from this folder. It does not ask for administrator
# rights, unless Flight Simulator itself runs as administrator (required by SimConnect).
param(
    [string]$Mode = "pont",
    [string]$Url = "",
    [string]$Version = "",
    [string]$Lang = "fr",
    [switch]$RunOnly,
    [Parameter(ValueFromRemainingArguments = $true)][string[]]$Rest
)

# « Continue » : pip et Python écrivent des avertissements sur stderr, ce ne sont pas des erreurs
$ErrorActionPreference = "Continue"
$Here = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $Here
try { [Console]::OutputEncoding = [Text.Encoding]::UTF8 } catch {}
$ProgressPreference = "SilentlyContinue"

$EN = ($Lang -eq "en")
function T([string]$fr, [string]$en) { if ($EN) { return $en } else { return $fr } }
$CarnetHost = ($Url -replace '^https?://', '').TrimEnd('/')
$Modes = @{
    "pont" = @{
        Title = (T "Pont Flight Simulator" "Flight Simulator bridge"); Script = "msfs_bridge.py"; Total = 5
        About = @((T "Lit la position et les instruments de ton avion dans Flight Simulator (SimConnect)" "Reads your aircraft's position and instruments in Flight Simulator (SimConnect)"),
                  (T "et les envoie à ton Carnet de vol, sur ton réseau." "and sends them to your Flight logbook, on your network."))
        Hosts = (T "ton carnet ($CarnetHost), et pypi.org pour installer les bibliothèques" "your logbook ($CarnetHost), and pypi.org to install the libraries")
        Packages = @(@{ Name = "SimConnect"; Why = (T "liaison avec Flight Simulator" "link with Flight Simulator") })
        Import = "import SimConnect"
    }
    "pont-demo" = @{
        Title = (T "Pont Flight Simulator · démonstration" "Flight Simulator bridge · demo"); Script = "msfs_bridge.py"; Total = 4
        About = @((T "Envoie à ton Carnet de vol un vol d'exemple Paris → Nice, sans le simulateur." "Sends a sample Paris → Nice flight to your Flight logbook, without the simulator."))
        Hosts = (T "ton carnet ($CarnetHost)" "your logbook ($CarnetHost)")
        Packages = @(); Import = "import json"
    }
    "ecoute" = @{
        Title = (T "Écoute ATC" "ATC listener"); Script = "ecouter_atc.py"; Total = 6
        About = @((T "Écoute le son de vPilot, et seulement lui, et le transcrit en texte sur ce PC avec Whisper," "Listens to vPilot's sound, and only vPilot, and turns it into text on this PC with Whisper,"),
                  (T "puis envoie le texte à ton Carnet de vol. Rien n'est émis sur VATSIM." "then sends the text to your Flight logbook. Nothing is transmitted on VATSIM."))
        Hosts = (T "ton carnet ($CarnetHost), pypi.org et huggingface.co pour les téléchargements" "your logbook ($CarnetHost), pypi.org and huggingface.co for downloads")
        Packages = @(@{ Name = "faster-whisper"; Why = (T "reconnaissance vocale, sur ce PC" "speech recognition, on this PC") },
                     @{ Name = "soundcard"; Why = (T "capture du son du casque" "headset sound capture") },
                     @{ Name = "numpy"; Why = (T "calculs sur le son" "sound calculations") },
                     @{ Name = "proc-tap"; Why = (T "écoute du son de vPilot seul" "captures vPilot's sound only"); Optional = $true })
        Import = "import faster_whisper, soundcard, numpy"
    }
    "ecoute-demo" = @{
        Title = (T "Écoute ATC · démonstration" "ATC listener · demo"); Script = "ecouter_atc.py"; Total = 4
        About = @((T "Envoie à ton Carnet de vol des messages de contrôleurs d'exemple, sans écouter le son." "Sends sample controller messages to your Flight logbook, without listening to any sound."))
        Hosts = (T "ton carnet ($CarnetHost)" "your logbook ($CarnetHost)")
        Packages = @(); Import = "import json"
    }
}
$Cfg = $Modes[$Mode]
if (-not $Cfg) { Write-Host (T "Mode inconnu : $Mode" "Unknown mode: $Mode") -ForegroundColor Red; exit 1 }
$Names = @($Cfg.Packages | ForEach-Object { $_.Name })
$Marker = Join-Path $Here ".installe-$($Mode -replace '-demo','')"
$Wanted = "$Version|" + ($Names -join ",")
$LogName = (T "journal-installation.txt" "install-log.txt")
$LogFile = Join-Path $Here $LogName

# ------------------------------------------------------------------ affichage
# Une ligne de progression générale reste en bas de la fenêtre ; les détails s'écrivent au-dessus.
function ConWidth { try { return [Math]::Max(60, [Math]::Min(110, [Console]::WindowWidth - 1)) } catch { return 79 } }
$script:Live = ""
$script:Done = 0
$script:Label = ""
$script:Total = $Cfg.Total

function Bar([double]$frac, [int]$width = 28) {
    $frac = [Math]::Max(0, [Math]::Min(1, $frac))
    $full = [int][Math]::Round($frac * $width)
    return ("█" * $full) + ("░" * ($width - $full))
}
function Live-Clear { if ($script:Live) { Write-Host ("`r" + (" " * (ConWidth)) + "`r") -NoNewline } }
function Live-Draw {
    if (-not $script:Live) { return }
    $t = $script:Live
    if ($t.Length -gt (ConWidth)) { $t = $t.Substring(0, (ConWidth) - 1) + "…" }
    Write-Host ("`r" + $t) -NoNewline -ForegroundColor Cyan
}
function Set-Live([string]$extra = "") {
    $frac = $script:Done / $script:Total
    $pct = "{0,3} %" -f [int]($frac * 100)
    $script:Live = "  " + (Bar $frac) + "  $pct  " + $script:Label + $(if ($extra) { "  · $extra" } else { "" })
    Live-Clear; Live-Draw
}
# Écrit une ligne faite de morceaux colorés : Say @("texte", "Couleur"), @("suite", "Couleur")
function Say {
    Live-Clear
    foreach ($part in $args) { Write-Host $part[0] -ForegroundColor $part[1] -NoNewline }
    Write-Host ""
    Live-Draw
}
function Ok([string]$m)   { Say @("        √  ", "Green") @($m, "Gray") }
function Warn([string]$m) { Say @("        !  ", "Yellow") @($m, "Gray") }
function Fail([string]$m) { Say @("        ×  ", "Red") @($m, "White") }
function Info([string]$m) { Say @("           $m", "DarkGray") }
function Blank { Say @("", "Gray") }
function Step([int]$i, [string]$label) {
    $script:Done = $i - 1; $script:Label = $label
    Blank
    Say @("  $i/$($script:Total)  ", "Cyan") @($label, "White")
    Set-Live
}
function Header([string]$sub = "") {
    $w = 68
    $left = "  $(T 'CARNET DE VOL' 'FLIGHT LOGBOOK')  ·  $($Cfg.Title)"
    $right = $(if ($Version) { "v$Version  " } else { "" })
    $pad = [Math]::Max(1, $w - $left.Length - $right.Length)
    Write-Host ""
    Write-Host ("  ┌" + ("─" * $w) + "┐") -ForegroundColor DarkCyan
    Write-Host "  │" -ForegroundColor DarkCyan -NoNewline
    Write-Host $left -ForegroundColor White -NoNewline
    Write-Host (" " * $pad + $right) -ForegroundColor DarkGray -NoNewline
    Write-Host "│" -ForegroundColor DarkCyan
    Write-Host ("  └" + ("─" * $w) + "┘") -ForegroundColor DarkCyan
    if ($sub) { Write-Host "   $sub" -ForegroundColor Yellow }
}
function About {
    foreach ($l in $Cfg.About) { Write-Host "   $l" -ForegroundColor Gray }
    Write-Host ""
    Write-Host (T "   Contacte uniquement : " "   Only contacts      : ") -ForegroundColor DarkGray -NoNewline; Write-Host $Cfg.Hosts -ForegroundColor Gray
    Write-Host (T "   Droits              : " "   Rights             : ") -ForegroundColor DarkGray -NoNewline; Write-Host (T "ton compte Windows, sans droits administrateur" "your Windows account, no administrator rights") -ForegroundColor Gray
    Write-Host (T "   Code lisible        : " "   Readable code      : ") -ForegroundColor DarkGray -NoNewline; Write-Host (T "fichiers .py et .ps1 de ce dossier ($Here)" ".py and .ps1 files in this folder ($Here)") -ForegroundColor Gray
    Write-Host (T "   Pour arrêter        : " "   To stop            : ") -ForegroundColor DarkGray -NoNewline; Write-Host (T "Ctrl+C, ou ferme cette fenêtre" "Ctrl+C, or close this window") -ForegroundColor Gray
}
function Pause-End {
    Live-Clear; $script:Live = ""
    Write-Host ""; Write-Host (T "   Appuie sur une touche pour fermer cette fenêtre…" "   Press any key to close this window…") -ForegroundColor DarkGray
    try { [void][Console]::ReadKey($true) } catch { Start-Sleep 30 }
}
function Test-Admin {
    $id = [Security.Principal.WindowsIdentity]::GetCurrent()
    return (New-Object Security.Principal.WindowsPrincipal($id)).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
}

# ------------------------------------------------------------------ Python
function Find-Python {
    $cands = @(
        [pscustomobject]@{ Exe = "py"; Pre = @("-3") },
        [pscustomobject]@{ Exe = "python"; Pre = @() },
        [pscustomobject]@{ Exe = "python3"; Pre = @() }
    )
    foreach ($e in @("$env:LOCALAPPDATA\Programs\Python\Launcher\py.exe", "$env:WINDIR\py.exe")) {
        if (Test-Path $e) { $cands += [pscustomobject]@{ Exe = $e; Pre = @("-3") } }
    }
    foreach ($c in $cands) {
        try {
            if (-not (Get-Command $c.Exe -ErrorAction SilentlyContinue)) { continue }
            $pre = @($c.Pre)
            $out = & $c.Exe @pre -c "import sys,struct; print('%d.%d %d' % (sys.version_info[0], sys.version_info[1], struct.calcsize('P')*8))" 2>$null
            if ($LASTEXITCODE -eq 0 -and "$out" -match '(\d+)\.(\d+) (\d+)') {
                return @{ Exe = $c.Exe; Pre = $pre; Major = [int]$Matches[1]; Minor = [int]$Matches[2]; Bits = [int]$Matches[3] }
            }
        } catch {}
    }
    return $null
}

function Install-Python {
    if (-not (Get-Command winget -ErrorAction SilentlyContinue)) {
        Fail (T "Python est introuvable et l'installation automatique (winget) n'est pas disponible sur ce PC." "Python was not found and automatic installation (winget) is not available on this PC.")
        Info (T "Installe Python 3 (64 bits) depuis https://www.python.org/downloads/" "Install Python 3 (64-bit) from https://www.python.org/downloads/")
        Info (T "en cochant « Add python.exe to PATH », puis relance ce fichier." "ticking “Add python.exe to PATH”, then run this file again.")
        Start-Process "https://www.python.org/downloads/"
        Pause-End; exit 1
    }
    Info (T "Python est introuvable : installation de Python 3.12 pour ton compte, avec winget (Microsoft)." "Python not found: installing Python 3.12 for your account, with winget (Microsoft).")
    Info (T "Source : le dépôt officiel winget de Microsoft (paquet Python.Python.3.12)." "Source: Microsoft's official winget repository (package Python.Python.3.12).")
    $p = Start-Process winget -ArgumentList "install -e --id Python.Python.3.12 --scope user --silent --accept-package-agreements --accept-source-agreements" -NoNewWindow -PassThru `
        -RedirectStandardOutput "$env:TEMP\cdv-winget.txt" -RedirectStandardError "$env:TEMP\cdv-winget-err.txt"
    $null = $p.Handle
    [void](Wait-Proc $p (T "installation de Python 3.12" "installing Python 3.12"))
    $env:Path = [Environment]::GetEnvironmentVariable("Path", "User") + ";" + [Environment]::GetEnvironmentVariable("Path", "Machine")
}

# Attend la fin d'un processus en animant la ligne de progression (temps écoulé et action en cours).
function Wait-Proc($p, [string]$what, [string]$outFile = "") {
    $frames = "|/-\"; $k = 0; $t0 = Get-Date
    while (-not $p.HasExited) {
        $now = ""
        if ($outFile -and (Test-Path $outFile)) {
            try {
                $fs = [IO.File]::Open($outFile, 'Open', 'Read', 'ReadWrite'); $sr = New-Object IO.StreamReader($fs)
                $lines = $sr.ReadToEnd() -split "`r?`n" | Where-Object { $_.Trim() }; $sr.Close()
                if ($lines) { $now = Describe-Pip ($lines[-1]) }
            } catch {}
        }
        $sec = [int]((Get-Date) - $t0).TotalSeconds
        Set-Live ("{0} {1}{2} · {3} s" -f $frames[$k % 4], $what, $(if ($now) { " · $now" } else { "" }), $sec)
        $k++; Start-Sleep -Milliseconds 200
    }
    $p.WaitForExit()
    Set-Live
    return $p.ExitCode
}
function Describe-Pip([string]$l) {
    if ($l -match '^\s*Collecting (\S+)') { return (T "recherche de $($Matches[1])" "looking up $($Matches[1])") }
    if ($l -match '^\s*Downloading (\S+?)-\d.*\(([^)]+)\)') { return (T "téléchargement de $($Matches[1]) ($($Matches[2]))" "downloading $($Matches[1]) ($($Matches[2]))") }
    if ($l -match '^\s*Downloading') { return (T "téléchargement" "downloading") }
    if ($l -match '^\s*Installing collected packages') { return (T "installation des fichiers" "installing files") }
    if ($l -match '^\s*(Requirement already satisfied|Using cached)') { return (T "vérification" "checking") }
    if ($l -match '^\s*Building') { return (T "préparation" "preparing") }
    return ""
}

function Test-Deps($py) {
    if ($Names.Count -eq 0) { return $true }
    & $py.Exe @($py.Pre) -c $Cfg.Import 2>$null | Out-Null
    return ($LASTEXITCODE -eq 0)
}

# pip travaille en silence : son texte complet va dans le journal d'installation, l'écran garde l'essentiel.
function Run-Pip($py, [string[]]$pipArgs, [string]$what) {
    $all = @($py.Pre) + @("-m", "pip") + $pipArgs + @("--disable-pip-version-check", "--no-warn-script-location", "--progress-bar", "off")
    $argStr = ($all | ForEach-Object { if ($_ -match '\s') { "`"$_`"" } else { $_ } }) -join " "
    $out = Join-Path $env:TEMP "cdv-pip-out.txt"; $err = Join-Path $env:TEMP "cdv-pip-err.txt"
    Remove-Item $out, $err -ErrorAction SilentlyContinue
    $p = Start-Process -FilePath $py.Exe -ArgumentList $argStr -NoNewWindow -PassThru -RedirectStandardOutput $out -RedirectStandardError $err
    $null = $p.Handle
    $code = Wait-Proc $p $what $out
    Add-Content -Path $LogFile -Value ("`r`n===== {0} · pip {1}" -f (Get-Date -Format "yyyy-MM-dd HH:mm:ss"), $argStr) -Encoding UTF8
    foreach ($f in @($out, $err)) { if (Test-Path $f) { Get-Content $f | Add-Content -Path $LogFile -Encoding UTF8 } }
    return $code
}

function Install-Deps($py) {
    $n = $Cfg.Packages.Count
    $User = -not (Test-Admin)   # sans droits administrateur : installation dans le dossier de ton compte Windows
    Info (T "Origine : pypi.org, le dépôt officiel des bibliothèques Python · installées pour ton compte Windows." "Source: pypi.org, the official Python library repository · installed for your Windows account.")
    $pipUp = @("install", "--upgrade", "pip"); if ($User) { $pipUp += "--user" }
    [void](Run-Pip $py $pipUp (T "mise à jour de pip" "updating pip"))
    $i = 0
    foreach ($pk in $Cfg.Packages) {
        $i++
        $a = @("install", "--upgrade"); if ($User) { $a += "--user" }; $a += $pk.Name
        $code = Run-Pip $py $a ("{0} ({1}/{2})" -f $pk.Name, $i, $n)
        if ($code -ne 0) {
            if ($pk.Optional) { Warn ((T "{0,-15} non installé : l'écoute prendra tout le son du PC (voir {1})" "{0,-15} not installed: the listener will take all the PC's sound (see {1})") -f $pk.Name, $LogName); continue }
            throw ((T "échec de l'installation de {0} (détails dans {1})" "installation of {0} failed (details in {1})") -f $pk.Name, $LogName)
        }
        Ok ("{0,-15} {1}" -f $pk.Name, $pk.Why)
    }
    Set-Content -Path $Marker -Value $Wanted -Encoding UTF8
}

function Show-LogTail {
    if (Test-Path $LogFile) {
        Info ((T "Dernières lignes de {0} :" "Last lines of {0}:") -f $LogName)
        Get-Content $LogFile -Tail 8 | ForEach-Object { Info "  $_" }
    }
}

# ------------------------------------------------------------------ lancement seul (fenêtre administrateur)
if ($RunOnly) {
    $Host.UI.RawUI.WindowTitle = "$(T 'Carnet de vol' 'Flight logbook') · $($Cfg.Title) ($(T 'administrateur' 'administrator'))"
    Header (T "Fenêtre administrateur, car Flight Simulator tourne lui-même en administrateur." "Administrator window, because Flight Simulator itself runs as administrator.")
    About
    $py = Find-Python
    $pass = @($Rest | Where-Object { $_ -and $_ -ne "--admin" })
    if ($Mode -like "*-demo") { $pass = @("--demo") + $pass }
    $env:CDV_UI_OFFSET = "2"; $env:CDV_UI_TOTAL = "$($Cfg.Total)"; $env:CDV_UI_HEADER = "0"; $env:CDV_LANG = $Lang
    & $py.Exe @($py.Pre) -X utf8 (Join-Path $Here $Cfg.Script) $Url @pass
    Pause-End
    exit 0
}

# ------------------------------------------------------------------ déroulé normal
$Host.UI.RawUI.WindowTitle = "$(T 'Carnet de vol' 'Flight logbook') · $($Cfg.Title)"
Header
About
$ForceAdmin = $false
$PassArgs = @()
foreach ($a in $Rest) { if ($a -eq "--admin") { $ForceAdmin = $true } elseif ($a) { $PassArgs += $a } }
if ($Mode -like "*-demo") { $PassArgs = @("--demo") + $PassArgs }

# 1. Python
Step 1 (T "Python 3 (64 bits)" "Python 3 (64-bit)")
$py = Find-Python
if (-not $py) { Install-Python; $py = Find-Python }
if (-not $py) { Fail (T "Python reste introuvable. Ouvre une nouvelle session Windows puis relance ce fichier." "Python still not found. Open a new Windows session, then run this file again."); Pause-End; exit 1 }
if ($py.Major -lt 3 -or ($py.Major -eq 3 -and $py.Minor -lt 9)) { Fail (T "Python $($py.Major).$($py.Minor) est trop ancien : installe Python 3.10 ou plus récent." "Python $($py.Major).$($py.Minor) is too old: install Python 3.10 or newer."); Pause-End; exit 1 }
if ($py.Bits -ne 64) { Fail (T "Python $($py.Major).$($py.Minor) est en 32 bits : il faut la version 64 bits." "Python $($py.Major).$($py.Minor) is 32-bit: the 64-bit version is required."); Info (T "Sur python.org, choisis « Windows installer (64-bit) »." "On python.org, choose “Windows installer (64-bit)”."); Pause-End; exit 1 }
Ok (T "Python $($py.Major).$($py.Minor), 64 bits" "Python $($py.Major).$($py.Minor), 64-bit")

# 2. Bibliothèques
Step 2 (T "Bibliothèques Python" "Python libraries")
$have = Test-Deps $py
$upToDate = (Test-Path $Marker) -and ((Get-Content $Marker -Raw -ErrorAction SilentlyContinue).Trim() -eq $Wanted)
if ($Names.Count -eq 0) {
    Ok (T "Aucune bibliothèque nécessaire pour la démonstration." "No library needed for the demo.")
} elseif ($have -and $upToDate) {
    foreach ($pk in $Cfg.Packages) { Ok ("{0,-15} {1}" -f $pk.Name, $pk.Why) }
} else {
    Info $(if ($have) { T "Mise à jour pour cette version du carnet." "Update for this version of the logbook." } else { T "Première installation : quelques minutes (Whisper est le plus long)." "First installation: a few minutes (Whisper takes the longest)." })
    try { Install-Deps $py } catch { Fail $_.Exception.Message }
    if (-not (Test-Deps $py)) {
        Fail (T "Les bibliothèques ne sont pas installées." "The libraries are not installed.")
        Show-LogTail
        Info ((T "Le journal complet est dans {0} (dans ce dossier) si tu veux de l'aide." "The full log is in {0} (in this folder) if you need help.") -f $LogName)
        Pause-End; exit 1
    }
}

# 3. Le programme Python prend la suite (étapes 3 et suivantes), dans cette même fenêtre.
$script:Done = 2; Live-Clear; $script:Live = ""
$elevate = $ForceAdmin
if ($Mode -eq "pont" -and -not (Test-Admin)) {
    # SimConnect ne relie que deux programmes de même niveau : si le simulateur tourne en administrateur, le pont aussi.
    $sim = Get-Process -Name "FlightSimulator", "FlightSimulator2024" -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($sim -and -not $sim.Path) {
        Blank
        Warn (T "Flight Simulator tourne en administrateur : le pont doit l'être aussi pour s'y connecter." "Flight Simulator runs as administrator: the bridge must too, to connect to it.")
        Info (T "C'est une règle de SimConnect. Lance Flight Simulator normalement pour éviter cette demande." "This is a SimConnect rule. Start Flight Simulator normally to avoid this request.")
        $elevate = $true
    }
}
$pyArgs = @($py.Pre) + @("-X", "utf8", (Join-Path $Here $Cfg.Script), $Url) + $PassArgs
if ($elevate -and -not (Test-Admin)) {
    Info (T "Le programme continue dans une fenêtre administrateur (Windows va demander l'autorisation)." "The program continues in an administrator window (Windows will ask for permission).")
    $extra = ($PassArgs | Where-Object { $_ -ne "--demo" } | ForEach-Object { if ($_ -match '\s') { "`"$_`"" } else { $_ } }) -join " "
    $argsElev = "-NoProfile -ExecutionPolicy Bypass -File `"$PSCommandPath`" -Mode $Mode -Url $Url -Version `"$Version`" -Lang $Lang -RunOnly $extra"
    try {
        Start-Process powershell.exe -Verb RunAs -ArgumentList $argsElev -WorkingDirectory $Here -ErrorAction Stop
        Info (T "Cette fenêtre-ci peut être fermée." "You can close this window.")
        Start-Sleep 3
        exit 0
    } catch {
        Warn (T "Autorisation refusée : lancement sans les droits administrateur." "Permission refused: starting without administrator rights.")
    }
}
$env:CDV_UI_OFFSET = "2"; $env:CDV_UI_TOTAL = "$($Cfg.Total)"; $env:CDV_UI_HEADER = "0"; $env:CDV_LANG = $Lang
& $py.Exe @pyArgs
Pause-End
