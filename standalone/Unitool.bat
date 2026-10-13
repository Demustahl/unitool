@echo off
setlocal
set "UNITOOL_SCRIPT=%~f0"
"%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" -NoLogo -NoProfile -Command "$s=[IO.File]::ReadAllText($env:UNITOOL_SCRIPT,[Text.Encoding]::UTF8); & ([scriptblock]::Create(($s -split '(?m)^# BEGIN_UNITOOL_POWERSHELL\r?$',2)[1]))"
if errorlevel 1 pause
exit /b
# BEGIN_UNITOOL_POWERSHELL
param([string]$SelfTestRoot)
$ErrorActionPreference = 'Stop'

function Test-Link([string]$Path) {
    return ((Get-Item -LiteralPath $Path -Force).Attributes -band [IO.FileAttributes]::ReparsePoint) -ne 0
}

function Get-Root([string]$Path) {
    $item = Get-Item -LiteralPath $Path -Force
    if (-not $item.PSIsContainer) { throw "Не папка: $Path" }
    $current = $item
    while ($null -ne $current) {
        if (($current.Attributes -band [IO.FileAttributes]::ReparsePoint) -ne 0) {
            throw "Путь через ссылку или junction не поддерживается: $Path"
        }
        $current = $current.Parent
    }
    return $item.FullName.TrimEnd('\') + '\'
}

function Test-Roots([string]$Source, [string]$Target) {
    if ($Source.StartsWith($Target, [StringComparison]::OrdinalIgnoreCase) -or
        $Target.StartsWith($Source, [StringComparison]::OrdinalIgnoreCase)) {
        throw 'Источник и назначение должны быть разными и не вложенными друг в друга.'
    }
}

function Get-Numbers([string]$Text) {
    $seen = @{}
    foreach ($match in [regex]::Matches($Text, '[0-9]+')) {
        if (-not $seen.ContainsKey($match.Value)) {
            $seen[$match.Value] = $true
            $match.Value
        }
    }
}

function Get-Matches([string]$Source, [string]$Target, [string[]]$Numbers) {
    Test-Roots $Source $Target
    foreach ($item in (Get-ChildItem -LiteralPath $Source -Force | Sort-Object Name)) {
        if (($item.Attributes -band [IO.FileAttributes]::ReparsePoint) -ne 0) { continue }
        $hits = @($Numbers | Where-Object { $item.Name.Contains($_) })
        if ($hits.Count -gt 0) {
            [pscustomobject]@{
                Path = $item.FullName; Name = $item.Name; Directory = $item.PSIsContainer
                Hits = $hits; Conflict = Test-Path -LiteralPath (Join-Path $Target $item.Name)
                Stamp = $item.LastWriteTimeUtc.Ticks; Created = $item.CreationTimeUtc.Ticks
                Length = if ($item.PSIsContainer) { -1 } else { $item.Length }
            }
        }
    }
}

function Add-Manifest([string]$Path, [string]$Key, $Map) {
    $item = Get-Item -LiteralPath $Path -Force
    if (Test-Link $Path) { throw "Обнаружена ссылка или junction: $Path" }
    if ($item.PSIsContainer) {
        $Map[$Key] = 'DIRECTORY'
        foreach ($child in (Get-ChildItem -LiteralPath $Path -Force)) {
            Add-Manifest $child.FullName ($Key + '/' + $child.Name) $Map
        }
    } else {
        $stream = $null
        $sha = [Security.Cryptography.SHA256]::Create()
        try {
            $stream = [IO.File]::OpenRead($Path)
            $Map[$Key] = [BitConverter]::ToString($sha.ComputeHash($stream)).Replace('-', '')
        } finally {
            if ($null -ne $stream) { $stream.Dispose() }
            $sha.Dispose()
        }
    }
}

function Get-Manifest([string]$Path) {
    $map = [Collections.Generic.Dictionary[string,string]]::new([StringComparer]::Ordinal)
    Add-Manifest $Path '.' $map
    return ,$map
}

function Test-Manifest($First, $Second) {
    if ($First.Count -ne $Second.Count) { return $false }
    foreach ($key in $First.Keys) {
        if (-not $Second.ContainsKey($key) -or $First[$key] -cne $Second[$key]) { return $false }
    }
    return $true
}

function Copy-Exclusive([string]$Source, [string]$Target) {
    if (Test-Link $Source) { throw "Обнаружена ссылка: $Source" }
    $item = Get-Item -LiteralPath $Source -Force
    if ($item.PSIsContainer) {
        if (Test-Path -LiteralPath $Target) { throw "Имя уже занято: $Target" }
        # New-Item без -Force не объединяет существующие папки.
        New-Item -ItemType Directory -Path $Target -ErrorAction Stop | Out-Null
        foreach ($child in (Get-ChildItem -LiteralPath $Source -Force)) {
            Copy-Exclusive $child.FullName (Join-Path $Target $child.Name)
        }
    } else {
        $reader = $null; $writer = $null
        try {
            $reader = [IO.File]::Open($Source, [IO.FileMode]::Open, [IO.FileAccess]::Read, [IO.FileShare]::Read)
            $writer = [IO.File]::Open($Target, [IO.FileMode]::CreateNew, [IO.FileAccess]::Write, [IO.FileShare]::None)
            $reader.CopyTo($writer)
        } finally {
            if ($null -ne $writer) { $writer.Dispose() }
            if ($null -ne $reader) { $reader.Dispose() }
        }
    }
    if ($item.PSIsContainer) {
        [IO.Directory]::SetLastWriteTimeUtc($Target, $item.LastWriteTimeUtc)
    } else {
        [IO.File]::SetLastWriteTimeUtc($Target, $item.LastWriteTimeUtc)
    }
}

function Invoke-Transfer($Match, [string]$Source, [string]$Target, [bool]$Move) {
    $Source = Get-Root $Source
    $Target = Get-Root $Target
    Test-Roots $Source $Target
    $item = Get-Item -LiteralPath $Match.Path -Force
    $parent = [IO.Path]::GetDirectoryName($item.FullName).TrimEnd('\') + '\'
    if ($parent -ine $Source -or (Test-Link $item.FullName) -or
        $item.LastWriteTimeUtc.Ticks -ne $Match.Stamp -or $item.CreationTimeUtc.Ticks -ne $Match.Created -or
        $item.PSIsContainer -ne $Match.Directory -or (-not $item.PSIsContainer -and $item.Length -ne $Match.Length)) {
        throw 'Источник изменился после поиска. Повторите поиск.'
    }
    $destination = Join-Path $Target $item.Name
    if (Test-Path -LiteralPath $destination) { return 'SKIP' }
    $before = Get-Manifest $item.FullName
    try {
        Copy-Exclusive $item.FullName $destination
        if (-not (Test-Manifest $before (Get-Manifest $destination)) -or
            -not (Test-Manifest $before (Get-Manifest $item.FullName))) {
            throw 'Проверка SHA-256 не пройдена или исходник изменился.'
        }
    } catch {
        throw "Источник сохранён. Возможна неполная копия в $destination. $($_.Exception.Message)"
    }
    if ($Move) {
        try {
            # Только проверенный непосредственный дочерний объект исходной папки.
            Remove-Item -LiteralPath $item.FullName -Recurse -Force -ErrorAction Stop
        } catch {
            throw "Копия проверена, но источник удалён не полностью. $($_.Exception.Message)"
        }
    }
    return 'OK'
}

if ($SelfTestRoot) {
    $test = Join-Path ([IO.Path]::GetFullPath($SelfTestRoot)) ([Guid]::NewGuid().ToString('N'))
    $source = Join-Path $test 'source'; $target = Join-Path $test 'target'
    New-Item -ItemType Directory -Path $source,$target | Out-Null
    $folder = Join-Path $source 'Контейнер_00123.000'
    New-Item -ItemType Directory -Path (Join-Path $folder 'empty') | Out-Null
    [IO.File]::WriteAllBytes((Join-Path $folder 'primary.key'), [byte[]](0..255))
    [IO.File]::WriteAllText((Join-Path $source '456.cer'), 'FAKE CERTIFICATE')
    [IO.File]::WriteAllText((Join-Path $target '456.cer'), 'KEEP')
    $s = Get-Root $source; $t = Get-Root $target
    $numbers = @(Get-Numbers '| 00123 | 456 | 999 | 00123 |')
    if ($numbers.Count -ne 3 -or $numbers[0] -cne '00123') { throw 'Parse failed' }
    $matches = @(Get-Matches $s $t $numbers)
    if ($matches.Count -ne 2 -or @($matches | Where-Object Conflict).Count -ne 1) { throw 'Scan failed' }
    $pick = $matches | Where-Object Directory
    $expected = Get-Manifest $folder
    if ((Invoke-Transfer $pick $s $t $false) -ne 'OK') { throw 'Copy failed' }
    if (-not (Test-Path -LiteralPath $folder) -or -not (Test-Manifest $expected (Get-Manifest (Join-Path $target $pick.Name)))) { throw 'Copy mismatch' }
    if ((Invoke-Transfer $pick $s $t $true) -ne 'SKIP') { throw 'Conflict failed' }
    $moveTarget = Join-Path $test 'move'; New-Item -ItemType Directory -Path $moveTarget | Out-Null
    if ((Invoke-Transfer $pick $s (Get-Root $moveTarget) $true) -ne 'OK' -or (Test-Path -LiteralPath $folder)) { throw 'Move failed' }
    if (-not (Test-Manifest $expected (Get-Manifest (Join-Path $moveTarget $pick.Name)))) { throw 'Move mismatch' }
    if ([IO.File]::ReadAllText((Join-Path $target '456.cer')) -cne 'KEEP') { throw 'Overwrite detected' }
    $rejected = $false
    try { Test-Roots $s $s } catch { $rejected = $true }
    if (-not $rejected) { throw 'Nested roots accepted' }
    $single = $matches | Where-Object { -not $_.Directory }
    [IO.File]::WriteAllText($single.Path, 'CHANGED AFTER PREVIEW')
    $rejected = $false
    try { Invoke-Transfer $single $s (Get-Root $moveTarget) $true | Out-Null } catch { $rejected = $true }
    if (-not $rejected -or -not (Test-Path -LiteralPath $single.Path)) { throw 'Changed source was not protected' }
    $single = @(Get-Matches $s (Get-Root $moveTarget) @('456'))[0]
    $originalCopy = ${function:Copy-Exclusive}
    try {
        function Copy-Exclusive([string]$Source, [string]$Target) { [IO.File]::WriteAllText($Target, 'CORRUPT TEST COPY') }
        $rejected = $false
        try { Invoke-Transfer $single $s (Get-Root $moveTarget) $true | Out-Null } catch { $rejected = $true }
        if (-not $rejected -or -not (Test-Path -LiteralPath $single.Path)) { throw 'Corrupt copy was not protected' }
    } finally { ${function:Copy-Exclusive} = $originalCopy }
    Write-Output "PASS: parse, scan, copy, hashes, empty folders, conflict, move, root validation, changed source, corrupt copy. Test data: $test"
    return
}

try {
    [Console]::OutputEncoding = [Text.UTF8Encoding]::new()
    Write-Host 'UNITOOL — перенос по списку (один BAT, без Python и EXE)' -ForegroundColor Cyan
    Write-Host 'Поиск первого уровня. Папки целиком. Без перезаписи. Проверка SHA-256.'
    Write-Host 'Не изменяйте исходники во время операции. Ctrl+C прерывает работу; возможна неполная копия.'
    $source = Get-Root ((Read-Host 'Откуда (путь к папке)').Trim().Trim('"'))
    $target = Get-Root ((Read-Host 'Куда (путь к папке)').Trim().Trim('"'))
    Test-Roots $source $target
    Write-Host 'Вставьте числа (по одному или таблицу). Для завершения нажмите Enter на пустой строке.'
    $lines = [Collections.Generic.List[string]]::new()
    do { $line = Read-Host; if ($line.Trim()) { $lines.Add($line) } } while ($line.Trim())
    $numbers = @(Get-Numbers ($lines -join "`n"))
    if (-not $numbers.Count) { throw 'Список чисел пуст.' }
    $matches = @(Get-Matches $source $target $numbers)
    Write-Host "`nУникальных чисел: $($numbers.Count). Найдено объектов: $($matches.Count)."
    for ($i = 0; $i -lt $matches.Count; $i++) {
        $m = $matches[$i]
        $status = if ($m.Conflict) { 'КОНФЛИКТ — пропуск' } else { 'готово' }
        $kind = if ($m.Directory) { 'папка' } else { 'файл' }
        Write-Host "[$($i + 1)] $($m.Name) ($kind); числа: $($m.Hits -join ', '); $status"
    }
    $hits = @($matches | ForEach-Object { $_.Hits })
    $missing = @($numbers | Where-Object { $_ -notin $hits })
    Write-Host "Без совпадений: $($missing -join ', ')"
    $ready = @($matches | Where-Object { -not $_.Conflict })
    if ($ready.Count -gt 0) {
        $choice = Read-Host 'Объекты: Enter = все доступные; или номера строк через запятую; 0 = выход'
        if ($choice.Trim() -eq '0') { return }
        if ($choice.Trim()) {
            if ($choice -notmatch '^\s*\d+(\s*[,; ]\s*\d+)*\s*$') { throw 'Некорректные номера строк.' }
            $selected = @()
            foreach ($number in @(Get-Numbers $choice)) {
                $index = [int]$number - 1
                if ($index -lt 0 -or $index -ge $matches.Count) { throw 'Номер строки вне списка.' }
                if (-not $matches[$index].Conflict) { $selected += $matches[$index] }
            }
            $ready = @($selected | Sort-Object Path -Unique)
        }
        $mode = Read-Host '1 = копировать, 2 = переместить, Enter = выход'
        if ($mode -notin @('1','2')) { return }
        $move = $mode -eq '2'
        Write-Host "Выбрано: $($ready.Count). Из $source в $target"
        if ($move -and (Read-Host 'Исходники будут удалены после проверки. Введите MOVE для подтверждения') -cne 'MOVE') { return }
        $ok = 0; $skip = 0; $errors = 0
        foreach ($m in $ready) {
            Write-Host "Обработка: $($m.Name)"
            try {
                $result = Invoke-Transfer $m $source $target $move
                if ($result -eq 'OK') { $ok++; Write-Host '  Готово, SHA-256 проверен.' -ForegroundColor Green }
                else { $skip++; Write-Host '  Имя уже занято, пропущено.' }
            } catch { $errors++; Write-Host "  Ошибка: $($_.Exception.Message)" -ForegroundColor Red }
        }
        Write-Host "Завершено. Успешно: $ok; пропущено: $skip; ошибок: $errors."
    }
    Read-Host 'Нажмите Enter для закрытия' | Out-Null
} catch {
    Write-Host "Ошибка: $($_.Exception.Message)" -ForegroundColor Red
    Read-Host 'Нажмите Enter для закрытия' | Out-Null
    exit 1
}
