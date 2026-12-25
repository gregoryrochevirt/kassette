# Essai de bout en bout de kassette avec Veeam Backup & Replication 13 (Community Edition) sur la VM Windows de test :
# serveur de bandes local, inventaire de la bibliothèque kassette vue en iSCSI, pool de médias, sauvegarde de fichiers
# sur bande (file to tape), restauration dans un autre dossier, comparaison des empreintes SHA-256.
# Module Veeam 13 : PowerShell 7 (pwsh.exe). Lancé par WinRM :
#   tools/win/winrm-run.py <ip> -c "& 'C:\Program Files\PowerShell\7\pwsh.exe' -NoProfile -File C:\kassette-veeam\veeam-tape-test.ps1"
# Journal et résultat : C:\kassette-veeam\tape\.
param(
  [string]$LibraryMatch = 'IBM 03584L32',
  [string]$Source = 'C:\kassette-veeam\tape\source',
  [string]$Restore = 'C:\kassette-veeam\tape\restore',
  [int]$SourceMB = 256
)
$ErrorActionPreference = 'Stop'
$w = 'C:\kassette-veeam\tape'; New-Item -ItemType Directory -Force $w, $Source, $Restore | Out-Null
Start-Transcript -Path "$w\veeam-tape-test.log" -Append | Out-Null
Import-Module Veeam.Backup.PowerShell -WarningAction SilentlyContinue

function Wait-Session($label, [scriptblock]$done, [int]$max = 1800) {
  $t0 = Get-Date
  while (-not (& $done)) {
    if (((Get-Date) - $t0).TotalSeconds -gt $max) { throw "$label : délai dépassé" }
    Start-Sleep -Seconds 10
  }
}

# 1. données de test : fichiers aléatoires + copie d'un dossier système (fichiers réels), empreintes
if (-not (Get-ChildItem $Source -File -Recurse)) {
  $rng = [System.Security.Cryptography.RandomNumberGenerator]::Create()
  $buf = New-Object byte[] (1MB)
  for ($i = 1; $i -le $SourceMB / 4; $i++) {
    $f = [System.IO.File]::OpenWrite("$Source\random-$i.bin")
    for ($j = 0; $j -lt 3; $j++) { $rng.GetBytes($buf); $f.Write($buf, 0, $buf.Length) }
    $f.Close()
  }
  Copy-Item C:\Windows\System32\drivers\etc, C:\Windows\INF -Destination $Source -Recurse -ErrorAction SilentlyContinue
}
$src = Get-ChildItem $Source -File -Recurse
$srcHash = @{}; foreach ($f in $src) { $srcHash[$f.FullName.Substring($Source.Length)] = (Get-FileHash $f.FullName).Hash }
"source : $($src.Count) fichiers, $([math]::Round(($src | Measure-Object Length -Sum).Sum / 1MB, 1)) Mo"

# 2. serveur de bandes (le serveur de sauvegarde lui-même) et bibliothèque
# serveur de sauvegarde : déclaré sous le nom de la machine (type Windows)
$local = Get-VBRServer | Where-Object { $_.Name -eq $env:COMPUTERNAME -or $_.Name -like "$env:COMPUTERNAME.*" } | Select-Object -First 1
if (-not $local) { throw 'serveur de sauvegarde introuvable dans Get-VBRServer' }
if (-not (Get-VBRTapeServer)) { Add-VBRTapeServer -Server $local -Description 'kassette' | Out-Null }
Wait-Session 'bibliothèque' { Get-VBRTapeLibrary | Where-Object { $_.Name -like "*$LibraryMatch*" -or $_.Model -like "*03584*" } } 600
$lib = Get-VBRTapeLibrary | Select-Object -First 1
"bibliothèque : $($lib.Name) / état $($lib.State) / lecteurs $(@(Get-VBRTapeDrive -Library $lib).Count)"
Get-VBRTapeDrive -Library $lib | Format-Table -AutoSize Name, Model, State, Enabled | Out-String

# 3. inventaire (lecture des codes-barres et des bandes) puis médias libres
$inv = Start-VBRTapeInventory -Library $lib -Wait
"inventaire : $($inv.Result)"
$media = @(Get-VBRTapeMedium -Library $lib | Where-Object { $_.Barcode -notlike 'CLN*' })
$media | Format-Table -AutoSize Barcode, @{n='Pool'; e={$_.MediaPool.Name}}, Capacity, Free, IsFull, Location | Out-String

# 4. pool de médias kassette et tâche file to tape
$pool = Get-VBRTapeMediaPool -Name 'kassette' -ErrorAction SilentlyContinue
if (-not $pool) { $pool = Add-VBRTapeMediaPool -Name 'kassette' -Library $lib -Medium $media }
# serveur de fichiers (le serveur Windows lui-même) déclaré pour les sauvegardes de fichiers, cache sur le dépôt par défaut
$fs = Get-VBRUnstructuredServer | Where-Object { $_.Name -eq $local.Name } | Select-Object -First 1
if (-not $fs) {
  Add-VBRNASFileServer -Server $local -CacheRepository (Get-VBRBackupRepository | Select-Object -First 1) | Out-Null
  $fs = Get-VBRUnstructuredServer | Where-Object { $_.Name -eq $local.Name } | Select-Object -First 1
}
$job = Get-VBRTapeJob -Name 'kassette-f2t' -ErrorAction SilentlyContinue
if (-not $job) {
  $obj = New-VBRFileToTapeObject -NASServer $fs -Path $Source
  $job = Add-VBRFileToTapeJob -Name 'kassette-f2t' -FullBackupMediaPool $pool -Object $obj
}
$t0 = Get-Date
Start-VBRJob -Job $job | Out-Null
$job = Get-VBRTapeJob -Name 'kassette-f2t'
"sauvegarde : $($job.LastResult) en $([math]::Round(((Get-Date) - $t0).TotalSeconds)) s"
Get-VBRTapeMedium -Library $lib | Where-Object { $_.MediaPool.Name -eq 'kassette' -and $_.Free -lt $_.Capacity } |
  Format-Table -AutoSize Barcode, Capacity, Free, Location | Out-String
if ($job.LastResult -ne 'Success') { throw "sauvegarde sur bande : $($job.LastResult)" }

# 5. restauration de tous les fichiers dans un autre dossier, depuis le catalogue des bandes : descente dans le
#    catalogue (serveur → dossiers) jusqu'au dossier source, puis restauration de ses fichiers avec l'arborescence
Remove-Item "$Restore\*" -Recurse -Force -ErrorAction SilentlyContinue
$script:files = @()
function Walk($items) {
  foreach ($i in $items) {
    if ($i.IsDirectory) { Walk @(Find-VBRTapeCatalogItem -CatalogItem $i) } else { $script:files += $i }
  }
}
$top = @(Find-VBRTapeCatalogItem -Server $local)
"catalogue (premier niveau) : $(($top | ForEach-Object { $_.Name }) -join ', ')"
Walk $top
$items = $script:files   # la tâche ne sauvegarde que le dossier source
"catalogue : $($items.Count) fichiers"
$t0 = Get-Date
$rs = Start-VBRTapeFileRestore -CatalogItem $items -Server $local -Path $Restore -PreserveFolderHierarchy
"restauration : $($rs.Result) en $([math]::Round(((Get-Date) - $t0).TotalSeconds)) s"

# 6. empreintes : chaque fichier source retrouvé sous le dossier de restauration (arborescence d'origine recréée)
$rest = Get-ChildItem $Restore -File -Recurse
$ok = 0; $ko = @()
foreach ($k in $srcHash.Keys) {
  $hit = $rest | Where-Object { $_.FullName.EndsWith($k) } | Select-Object -First 1
  if ($hit -and (Get-FileHash $hit.FullName).Hash -eq $srcHash[$k]) { $ok++ } else { $ko += $k }
}
"empreintes : $ok / $($srcHash.Count) identiques" + $(if ($ko) { " ; différentes ou absentes : $($ko[0..4] -join ', ')" })
"RESULTAT=" + $(if (-not $ko) { 'EMPREINTES_IDENTIQUES' } else { 'ECART' }) | Tee-Object "$w\result.txt"
Stop-Transcript | Out-Null
