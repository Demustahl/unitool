$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$file = Join-Path $root 'standalone\Unitool.bat'
$text = [IO.File]::ReadAllText($file, [Text.Encoding]::UTF8)
$body = ($text -split '(?m)^# BEGIN_UNITOOL_POWERSHELL\r?$', 2)[1]
if (-not $body) { throw 'Embedded PowerShell script not found.' }
& ([scriptblock]::Create($body)) -SelfTestRoot (Join-Path $root '.tmp\bat-tests')
