# Builds the Inkscape-extension release zip from the current tree.
#
#   powershell -ExecutionPolicy Bypass -File tools\make_release.ps1
#   powershell -ExecutionPolicy Bypass -File tools\make_release.ps1 -Release   # tag + gh release
#
# Output: dist\inkcutter-<version>-inkscape-extension.zip with the layout
# Inkscape's "Install from file" expects:
#   cricut_cut.inx, cricut_cut.py, cricut_cut_job.py, cricut_link/**

param([switch]$Release)

$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent $PSScriptRoot

# single source of truth for the version
$initPy = Get-Content (Join-Path $repo 'cricut_link\__init__.py') -Raw
$version = [regex]::Match($initPy, '__version__\s*=\s*"([^"]+)"').Groups[1].Value
if (-not $version) { throw 'cannot read __version__ from cricut_link/__init__.py' }

$dist = Join-Path $repo 'dist'
$zip = Join-Path $dist ("inkcutter-$version-inkscape-extension.zip")
New-Item -ItemType Directory -Path $dist -Force | Out-Null
if (Test-Path $zip) { Remove-Item $zip -Force }

$staging = Join-Path ([System.IO.Path]::GetTempPath()) ("inkcutter-" + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $staging | Out-Null
try {
    Copy-Item (Join-Path $repo 'inkscape\cricut_cut.inx') $staging
    Copy-Item (Join-Path $repo 'inkscape\cricut_cut.py') $staging
    Copy-Item (Join-Path $repo 'inkscape\cricut_cut_job.py') $staging
    $pkg = Join-Path $staging 'cricut_link'
    Copy-Item (Join-Path $repo 'cricut_link') $pkg -Recurse
    Get-ChildItem $pkg -Recurse -Directory -Filter '__pycache__' |
        Remove-Item -Recurse -Force

    Compress-Archive -Path (Join-Path $staging '*') -DestinationPath $zip -Force
}
finally {
    Remove-Item $staging -Recurse -Force
}

# verify the layout
Add-Type -AssemblyName System.IO.Compression.FileSystem
$zipFile = [System.IO.Compression.ZipFile]::OpenRead($zip)
try {
    $entries = $zipFile.Entries | ForEach-Object { $_.FullName -replace '/', '\' }
}
finally {
    $zipFile.Dispose()
}

foreach ($required in @('cricut_cut.inx', 'cricut_cut.py', 'cricut_cut_job.py',
                        'cricut_link\__init__.py', 'cricut_link\wire.py',
                        'cricut_link\drivers\serial.py',
                        'cricut_link\printers\explore_air2.py',
                        'cricut_link\presets\explore_air2.json')) {
    if ($entries -notcontains $required) { throw "zip is missing $required" }
}

$size = [math]::Round((Get-Item $zip).Length / 1KB, 1)
Write-Host "built $zip ($size KB, version $version, $($entries.Count) files)"

if ($Release) {
    git -C $repo tag "v$version" 2>$null
    git -C $repo push origin "v$version"
    gh release create "v$version" $zip `
        --title "InkCutter $version" `
        --notes "Inkscape extension zip. Install via Extensions > Manage > Install from file, or unpack into %APPDATA%\inkscape\extensions\."
    Write-Host "release v$version published"
}
