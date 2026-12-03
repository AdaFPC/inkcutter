# Registers (or removes) Explorer context-menu entries for .svg files:
#   Cricut: preview cut   (dry run, machine off is fine)
#   Cricut: cut now       (spawns the job console; ritual + lock apply)
#
# Keys go under HKCU\Software\Classes\SystemFileAssociations\.svg\shell so
# they appear regardless of which ProgID owns .svg. No admin required.
#
#   powershell -ExecutionPolicy Bypass -File tools\install_context_menu.ps1
#   powershell -ExecutionPolicy Bypass -File tools\install_context_menu.ps1 -Remove
#
# Prereq: tools\install_extension.ps1 has been run (the shell entry point is
# part of the installed extension folder).

param([switch]$Remove)

$ErrorActionPreference = 'Stop'

$inkscapePy = 'C:\Program Files\Inkscape\bin\python.exe'
if (-not (Test-Path $inkscapePy)) { $inkscapePy = 'C:\Program Files\Inkscape\bin\pythonw.exe' }
if (-not (Test-Path $inkscapePy)) { throw 'Inkscape Python not found; install Inkscape 1.2+' }

$extDir = Join-Path $env:APPDATA 'inkscape\extensions\cricut_cut'
$shellPy = Join-Path $extDir 'cricut_link\shell.py'
if (-not (Test-Path $shellPy)) { throw "shell entry point not found at $shellPy - run tools\install_extension.ps1 first" }

$base = 'HKCU:\Software\Classes\SystemFileAssociations\.svg\shell'

$entries = @(
  @{ Key = 'CricutPreview'; Label = 'Cricut: preview cut'; Mode = 'preview'; Exe = $inkscapePy },
  @{ Key = 'CricutCut';     Label = 'Cricut: cut now';     Mode = 'cut';     Exe = ($inkscapePy -replace 'pythonw?\.exe$', 'python.exe') }
)

if ($Remove) {
  foreach ($e in $entries) {
    $p = Join-Path $base $e.Key
    if (Test-Path $p) { Remove-Item $p -Recurse -Force; Write-Host "removed $p" }
  }
  exit 0
}

foreach ($e in $entries) {
  $key = Join-Path $base $e.Key
  New-Item -Path $key -Force | Out-Null
  Set-ItemProperty -Path $key -Name 'MUIVerb' -Value $e.Label
  Set-ItemProperty -Path $key -Name 'Icon' -Value $inkscapePy
  $cmd = Join-Path $key 'command'
  New-Item -Path $cmd -Force | Out-Null
  $value = '"{0}" "{1}" {2} "%1"' -f $e.Exe, $shellPy, $e.Mode
  Set-ItemProperty -Path $cmd -Name '(Default)' -Value $value
  Write-Host "registered $($e.Label)"
  Write-Host "  $value"
}

Write-Host ''
Write-Host 'Right-click any .svg in Explorer to use it.'
Write-Host 'Cut pressure defaults to 157; set CRICUT_DEFAULT_PRESSURE to override.'
