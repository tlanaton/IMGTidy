# Build a versioned unsigned installer, with a SHA-256 checksum and build log.
# Run from any directory on Windows with NSIS 3 installed.
[CmdletBinding()]
param([string]$MakeNsis = '')
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$version = (Get-Content (Join-Path $root 'app/package.json') -Raw | ConvertFrom-Json).version
if ($version -notmatch '^\d+\.\d+\.\d+$') { throw 'Invalid application version' }
if (-not $MakeNsis) {
    $candidates = @()
    foreach ($base in @(${env:ProgramFiles(x86)}, $env:ProgramFiles)) {
        if ($base) { $candidates += (Join-Path $base 'NSIS\makensis.exe') }
    }
    $MakeNsis = $candidates | Where-Object { Test-Path -LiteralPath $_ -PathType Leaf } | Select-Object -First 1
    if (-not $MakeNsis) { $MakeNsis = (Get-Command makensis.exe -ErrorAction Stop).Source }
}
$MakeNsis = (Resolve-Path -LiteralPath $MakeNsis).Path
$dist = Join-Path $root 'dist'
$build = Join-Path $PSScriptRoot 'build'
New-Item -ItemType Directory -Force -Path $dist,$build | Out-Null
$exe = Join-Path $dist "IMGTidy-Setup-$version.exe"
$log = Join-Path $dist "IMGTidy-Setup-$version.build.log"
# Never mistake an old executable for a successful new build.
foreach ($file in @($exe, "$exe.sha256")) { if (Test-Path -LiteralPath $file) { Remove-Item -LiteralPath $file } }
# Check every local path referenced by the NSIS script (except generated rcedit and output).
$scriptText = Get-Content -LiteralPath (Join-Path $PSScriptRoot 'IMGTidy.nsi') -Raw
$sourcePaths = [regex]::Matches($scriptText, '\$\{SOURCE_ROOT\}\$\{SRCSEP\}([^"\r\n]+)')
foreach ($match in $sourcePaths) {
    $relative = $match.Groups[1].Value.Replace('${SRCSEP}', '\')
    if ($relative.StartsWith('dist\') -or $relative -eq 'installer\build\rcedit-x64.exe') { continue }
    $path = Join-Path $root $relative
    if (-not (Test-Path -LiteralPath $path -PathType Leaf)) {
        $message = "Missing required source file: $path. Extract the entire source ZIP before building."
        Set-Content -LiteralPath $log -Value $message -Encoding UTF8
        throw $message
    }
}
$editor = Join-Path $build 'rcedit-x64.exe'
$expected = '3E7801DB1A5EDBEC91B49A24A094AAD776CB4515488EA5A4CA2289C400EADE2A'
if (-not (Test-Path -LiteralPath $editor)) {
    [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
    Invoke-WebRequest -UseBasicParsing -Uri 'https://github.com/electron/rcedit/releases/download/v2.0.0/rcedit-x64.exe' -OutFile "$editor.download"
    if ((Get-FileHash -LiteralPath "$editor.download" -Algorithm SHA256).Hash -ne $expected) { throw 'Downloaded rcedit checksum mismatch' }
    Move-Item -LiteralPath "$editor.download" -Destination $editor
}
if ((Get-FileHash -LiteralPath $editor -Algorithm SHA256).Hash -ne $expected) { throw 'Cached rcedit checksum mismatch' }
Push-Location $PSScriptRoot
try {
    # Capture both streams without Windows PowerShell native-pipeline encoding issues.
    $stdout = "$log.stdout"
    $stderr = "$log.stderr"
    $proc = Start-Process -FilePath $MakeNsis -ArgumentList @('/V4', "/DVERSION=$version", ('"/DSOURCE_ROOT=' + $root + '"'), '/DWINDOWS_SOURCE_PATHS', 'IMGTidy.nsi') -WorkingDirectory $PSScriptRoot -NoNewWindow -Wait -PassThru -RedirectStandardOutput $stdout -RedirectStandardError $stderr
    function Read-CompilerOutput([string]$Path) {
        $bytes = [IO.File]::ReadAllBytes($Path)
        if ($bytes.Length -eq 0) { return '' }
        if ($bytes.Length -ge 2 -and $bytes[0] -eq 255 -and $bytes[1] -eq 254) { return [Text.Encoding]::Unicode.GetString($bytes).TrimStart([char]0xFEFF) }
        if ($bytes.Length -ge 2 -and $bytes[1] -eq 0) { return [Text.Encoding]::Unicode.GetString($bytes) }
        return [Text.Encoding]::UTF8.GetString($bytes).TrimStart([char]0xFEFF)
    }
    $report = @('Compiler stdout:', (Read-CompilerOutput $stdout), 'Compiler stderr:', (Read-CompilerOutput $stderr), "Compiler exit code: $($proc.ExitCode)") -join "`r`n"
    Set-Content -LiteralPath $log -Value $report -Encoding UTF8
    Write-Host $report
    if ($proc.ExitCode -ne 0 -or -not (Test-Path -LiteralPath $exe -PathType Leaf)) { throw "Installer compilation failed; see $log" }
    $hash = (Get-FileHash -LiteralPath $exe -Algorithm SHA256).Hash.ToLowerInvariant()
    "$hash  $([IO.Path]::GetFileName($exe))" | Set-Content -LiteralPath "$exe.sha256" -Encoding ascii
    Write-Host "Built unsigned installer: $exe"
} finally { Pop-Location }
