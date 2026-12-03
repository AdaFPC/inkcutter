# Installs the Cricut Cut extension into the current user's Inkscape profile.
#
#   powershell -ExecutionPolicy Bypass -File tools\install_extension.ps1
#
# Re-run after changing the extension. Restart Inkscape afterwards.

$ErrorActionPreference = 'Stop'

$repo = Split-Path -Parent $PSScriptRoot
$dest = Join-Path $env:APPDATA 'inkscape\extensions\cricut_cut'

if (Test-Path $dest) {
    Remove-Item $dest -Recurse -Force
}
New-Item -ItemType Directory -Path $dest | Out-Null

Copy-Item (Join-Path $repo 'inkscape\cricut_cut.inx') $dest
Copy-Item (Join-Path $repo 'inkscape\cricut_cut.py') $dest
Copy-Item (Join-Path $repo 'inkscape\cricut_cut_job.py') $dest

$pkg = Join-Path $dest 'cricut_link'
New-Item -ItemType Directory -Path $pkg | Out-Null
# the package has subpackages (drivers/, printers/) - copy the tree
Copy-Item (Join-Path $repo 'cricut_link\*') $pkg -Recurse -Force
Get-ChildItem $pkg -Recurse -Directory -Filter '__pycache__' |
    Remove-Item -Recurse -Force

Write-Host "Installed to $dest"
Write-Host "Restart Inkscape, then use Extensions > Cricut > Cricut Cut."
