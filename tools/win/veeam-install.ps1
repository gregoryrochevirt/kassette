# Installation silencieuse de Veeam Backup & Replication 13 en Community Edition (VBR_LICENSE_FILE = 0) sur la VM
# Windows de test, depuis l'ISO Veeam montée en lecteur CD. Lancée par une tâche planifiée sous Administrator
# (l'installateur refuse LocalSystem et l'ouverture de session réseau de WinRM). Journal : C:\kassette-veeam\.
$ErrorActionPreference = 'Stop'
$w = 'C:\kassette-veeam'; New-Item -ItemType Directory -Force $w | Out-Null
$iso = (Get-PSDrive -PSProvider FileSystem | Where-Object { Test-Path "$($_.Root)Setup\Silent\Veeam.Silent.Install.exe" } |
        Select-Object -First 1).Root
if (-not $iso) { throw 'ISO Veeam introuvable' }
[xml]$x = Get-Content "${iso}Setup\Silent\AnswerFiles\VBR\VbrAnswerFile_install.xml"
$set = @{ ACCEPT_EULA = '1'; ACCEPT_LICENSING_POLICY = '1'; ACCEPT_THIRDPARTY_LICENSES = '1'; ACCEPT_REQUIRED_SOFTWARE = '1';
          VBR_LICENSE_FILE = '0'; VBR_LICENSE_AUTOUPDATE = '1'; VBR_SQLSERVER_INSTALL = '1'; VBR_SQLSERVER_ENGINE = '1';
          VBR_AUTO_UPGRADE = '1'; VBR_CHECK_UPDATES = '0' }
foreach ($p in @($x.SelectNodes('//property'))) {
  if ($set.ContainsKey($p.name)) { $p.value = $set[$p.name] }
}
# paramètres facultatifs non renseignés : retirés (la documentation demande de les supprimer)
foreach ($p in @($x.SelectNodes('//property'))) {
  if (-not $set.ContainsKey($p.name) -and [string]::IsNullOrEmpty($p.value)) { [void]$p.ParentNode.RemoveChild($p) }
}
$x.Save("$w\answer.xml")
$p = Start-Process -FilePath "${iso}Setup\Silent\Veeam.Silent.Install.exe" -ArgumentList "/AnswerFile `"$w\answer.xml`" /LogFolder `"$w\logs`"" -Wait -PassThru
"exit=$($p.ExitCode)" | Out-File "$w\result.txt"
