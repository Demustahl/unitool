$ErrorActionPreference = 'Stop'
$buildEnvironment = @{}
foreach ($name in @('PATH', 'TEMP', 'TMP', 'PYINSTALLER_CONFIG_DIR')) {
    $buildEnvironment[$name] = [Environment]::GetEnvironmentVariable($name, 'Process')
}
Push-Location -LiteralPath $PSScriptRoot
try {
$python = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $python)) {
    throw 'Create .venv and install requirements-build.txt first.'
}
# Keep installer/builder temporary files and caches inside the project.
$env:TEMP = Join-Path $PSScriptRoot '.tmp'
$env:TMP = $env:TEMP
$env:PYINSTALLER_CONFIG_DIR = Join-Path $PSScriptRoot '.tmp\pyinstaller-cache'
New-Item -ItemType Directory -Force $env:TEMP | Out-Null
# Do not collect unrelated DLLs from developer tools injected into PATH.
$env:PATH = (Join-Path $PSScriptRoot '.venv\Scripts') + ';' +
    (Join-Path $PSScriptRoot '.venv\Lib\site-packages\PySide6') + ';' +
    (Join-Path $env:SystemRoot 'System32') + ';' + $env:SystemRoot

& $python -m PyInstaller --noconfirm --clean --onedir --windowed --noupx `
    --name Unitool --paths $PSScriptRoot --distpath dist --workpath build `
    --specpath build packaging\launcher.py
if ($LASTEXITCODE -ne 0) { throw 'PyInstaller build failed.' }

Copy-Item -LiteralPath packaging\README-portable.txt -Destination dist\Unitool\README.txt
# Record dependency versions used to produce this artifact.
& $python -m pip freeze | Set-Content -LiteralPath dist\Unitool\build-dependencies.txt -Encoding utf8
if ($LASTEXITCODE -ne 0) { throw 'Unable to record dependencies.' }
$archive = Join-Path $PSScriptRoot 'dist\Unitool-windows-x64-portable.zip'
Compress-Archive -Path dist\Unitool -DestinationPath $archive -Force
$hash = (Get-FileHash -LiteralPath $archive -Algorithm SHA256).Hash
"$hash  Unitool-windows-x64-portable.zip" | Set-Content -LiteralPath "$archive.sha256" -Encoding ascii
Write-Host "Portable archive: $archive"
Write-Host "SHA256: $hash"
} finally {
    foreach ($name in $buildEnvironment.Keys) {
        [Environment]::SetEnvironmentVariable($name, $buildEnvironment[$name], 'Process')
    }
    Pop-Location
}
