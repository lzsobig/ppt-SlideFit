[CmdletBinding()]
param(
    [string]$Destination,
    [switch]$ListFiles
)

$ErrorActionPreference = 'Stop'
$source = [IO.Path]::GetFullPath((Split-Path -Parent $PSScriptRoot))
if ([string]::IsNullOrWhiteSpace($Destination)) {
    $codexHome = if ($env:CODEX_HOME) { $env:CODEX_HOME } else { Join-Path $HOME '.codex' }
    $Destination = Join-Path $codexHome 'skills\ppt-slidefit'
}
$destination = [IO.Path]::GetFullPath($Destination)
if (-not $ListFiles -and $source.TrimEnd('\', '/') -ieq $destination.TrimEnd('\', '/')) {
    throw 'Destination must differ from the source repository'
}
if (-not $ListFiles -and (Test-Path -LiteralPath $destination)) {
    $item = Get-Item -LiteralPath $destination -Force
    if (-not $item.PSIsContainer) {
        throw "Destination is not a directory: $destination"
    }
    if ($item.Attributes -band [IO.FileAttributes]::ReparsePoint) {
        throw "Refusing to write through a reparse point: $destination"
    }
} elseif (-not $ListFiles) {
    New-Item -ItemType Directory -Path $destination -Force | Out-Null
}

$excludedDirectories = @('.git', '.work', '__pycache__', '.pytest_cache', 'node_modules', 'validation', 'exports', 'sources')
$excludedExtensions = @('.pptx', '.ppt', '.docx', '.pdf', '.ttf', '.otf', '.ttc', '.otc', '.log')
$files = [System.Collections.Generic.List[object]]::new()
function Add-SkillFiles([string]$directory) {
    foreach ($item in Get-ChildItem -LiteralPath $directory -Force) {
        if ($item.PSIsContainer) {
            if ($directory -eq $source -and $item.Name -notin @('agents','backends','docs','references','scripts','tests')) { continue }
            if ($excludedDirectories -contains $item.Name) { continue }
            if ($item.Attributes -band [IO.FileAttributes]::ReparsePoint) { continue }
            Add-SkillFiles $item.FullName
            continue
        }
        if ($excludedExtensions -contains $item.Extension.ToLowerInvariant()) { continue }
        if ($item.Name -in @('.install-manifest.json', '.magpie-library', '.env') -or
            $item.Name -like 'local-*.json' -or $item.Name -like '.env.*') { continue }
        $files.Add($item)
    }
}
Add-SkillFiles $source
if ($ListFiles) {
    foreach ($file in $files) {
        $file.FullName.Substring($source.Length).TrimStart('\', '/').Replace('\','/')
    }
    return
}

function Resolve-SafeTarget([string]$relative) {
    if ([IO.Path]::IsPathRooted($relative) -or (($relative -split '[\\/]') | Where-Object { $_ -eq '..' -or $_ -eq '.' })) { throw 'Non-canonical install path' }
    $candidate = [IO.Path]::GetFullPath((Join-Path $destination $relative))
    $prefix = $destination.TrimEnd('\', '/') + [IO.Path]::DirectorySeparatorChar
    if (-not $candidate.StartsWith($prefix, [StringComparison]::OrdinalIgnoreCase)) { throw 'Install path escapes destination' }
    $cursor = $candidate
    while ($cursor -and $cursor -ne $destination) {
        if ((Test-Path -LiteralPath $cursor) -and ((Get-Item -LiteralPath $cursor -Force).Attributes -band [IO.FileAttributes]::ReparsePoint)) { throw "Reparse point in install path: $cursor" }
        $cursor = Split-Path -Parent $cursor
    }
    return $candidate
}
function Get-Sha256Hex([string]$FilePath) {
    $sha = [System.Security.Cryptography.SHA256]::Create()
    $stream = [System.IO.File]::OpenRead($FilePath)
    try {
        return ([System.BitConverter]::ToString($sha.ComputeHash($stream))).Replace('-', '').ToLowerInvariant()
    } finally {
        $stream.Dispose()
        $sha.Dispose()
    }
}

$currentNames = @{}
foreach ($file in $files) { $currentNames[$file.FullName.Substring($source.Length).TrimStart('\', '/').Replace('/', '\')] = $true }
$obsolete = @()
$previousManifest = Join-Path $destination '.install-manifest.json'
if (Test-Path -LiteralPath $previousManifest) {
    $previous = Get-Content -LiteralPath $previousManifest -Raw -Encoding UTF8 | ConvertFrom-Json
    foreach ($entry in $previous.files) {
        if (-not ($entry.path -is [string]) -or [string]::IsNullOrWhiteSpace($entry.path)) { throw 'Invalid old install entry' }
        $relative = $entry.path.Replace('/', '\')
        $leaf = Split-Path -Leaf $relative
        if ($leaf -like 'local-*.json' -or $leaf -in @('.magpie-library', '.env') -or
            $leaf -like '.env.*') { continue }
        $target = Resolve-SafeTarget $relative
        if (-not $currentNames.ContainsKey($relative) -and (Test-Path -LiteralPath $target)) {
            if ((Get-Sha256Hex $target) -ne $entry.sha256) { throw "Modified obsolete file requires review: $target" }
            $obsolete += [ordered]@{ path = $relative; target = $target }
        }
    }
}

$entries = @()
foreach ($file in $files) {
    $relative = $file.FullName.Substring($source.Length).TrimStart('\', '/')
    $target = Resolve-SafeTarget $relative
    $parent = Split-Path -Parent $target
    New-Item -ItemType Directory -Path $parent -Force | Out-Null
    Copy-Item -LiteralPath $file.FullName -Destination $target -Force
    $entries += [ordered]@{
        path = ($relative -replace '\\', '/')
        sha256 = (Get-Sha256Hex $target)
    }
}

if ($obsolete.Count -gt 0) {
    $backupRoot = Join-Path $env:LOCALAPPDATA ('ppt-SlideFit\install-backups\' + [guid]::NewGuid().ToString())
    foreach ($entry in $obsolete) {
        $backup = Join-Path $backupRoot $entry.path
        New-Item -ItemType Directory -Path (Split-Path -Parent $backup) -Force | Out-Null
        Copy-Item -LiteralPath $entry.target -Destination $backup
        $safe = Resolve-SafeTarget $entry.path
        Remove-Item -LiteralPath $safe
    }
}

$manifest = [ordered]@{
    schema = 'ppt-slidefit-install.v1'
    source = $source
    installed_at = (Get-Date).ToString('o')
    files = $entries
}
$manifestPath = Join-Path $destination '.install-manifest.json'
$manifest | ConvertTo-Json -Depth 5 | Set-Content -LiteralPath $manifestPath -Encoding UTF8

foreach ($entry in $entries) {
    $target = Join-Path $destination ($entry.path -replace '/', '\')
    $actual = Get-Sha256Hex $target
    if ($actual -ne $entry.sha256) {
        throw "Install verification failed for $($entry.path)"
    }
}

[ordered]@{
    schema = 'ppt-slidefit-install-result.v1'
    source = $source
    destination = $destination
    files = $entries.Count
    verified = $true
} | ConvertTo-Json
