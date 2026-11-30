# Windows PowerShell 5.1: exercise the actual inventory helper on temporary files.
$ErrorActionPreference = 'Stop'
$helper = Join-Path (Split-Path -Parent $PSScriptRoot) 'installer\uninstall-files.ps1'
$root = Join-Path ([IO.Path]::GetTempPath()) ('IMGTidy-inventory-test-' + [guid]::NewGuid())
function Put([string]$Rel, [string]$Text) {
    $p = Join-Path $root $Rel
    New-Item -ItemType Directory -Force -Path (Split-Path -Parent $p) | Out-Null
    Set-Content -LiteralPath $p -Value $Text
}
function Expect([string]$Rel,[bool]$Exists) {
    if ((Test-Path -LiteralPath (Join-Path $root $Rel)) -ne $Exists) { throw "Unexpected state: $Rel" }
}
# Build a >260-character fixture with Win32 APIs, without requiring long-path policy.
Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
using System.ComponentModel;
public static class ImgtidyLongFixture {
 [DllImport("kernel32.dll", CharSet=CharSet.Unicode, ExactSpelling=true, SetLastError=true)] static extern bool CreateDirectoryW(string path, IntPtr sec);
 [DllImport("kernel32.dll", CharSet=CharSet.Unicode, ExactSpelling=true, SetLastError=true)] static extern bool CopyFileW(string src,string dst,bool failIfExists);
 public static void Mkdir(string p) { if(!CreateDirectoryW(@"\\?\"+p,IntPtr.Zero) && Marshal.GetLastWin32Error()!=183) throw new Win32Exception(Marshal.GetLastWin32Error()); }
 public static void Copy(string src,string dst) { if(!CopyFileW(@"\\?\"+src,@"\\?\"+dst,true)) throw new Win32Exception(Marshal.GetLastWin32Error()); }
}
'@
try {
    Put 'engine\install.json' '{}'
    Put 'engine\env\Lib\runtime.dll' 'runtime'
    Put 'resources\app\main.js' 'app'
    Put 'locales\en-US.pak' 'locale'
    Put 'chrome_100_percent.pak' 'electron'
    Put 'models\weights.bin' 'model outside selected caches'
    Put 'models\hub\models--test\blobs\weights' 'model'
    Put 'models\torch\checkpoints\weights.pt' 'model'
    Put 'models\hub\personal.jpg' 'personal image'
    Put 'library\library.db' 'database'
    Put 'app\main.js' 'source'
    Put 'original.jpg' 'image'
    $longDir = Join-Path $root 'engine\env\Lib'
    foreach ($n in 1..6) { $longDir += '\' + ('deep'+$n+('x'*45)); [ImgtidyLongFixture]::Mkdir($longDir) }
    $longFile = $longDir + '\runtime-long.dll'
    if ($longFile.Length -le 260) { throw 'Long path fixture too short' }
    [ImgtidyLongFixture]::Copy((Join-Path $root 'engine\env\Lib\runtime.dll'), $longFile)
    & $helper -Root $root -Mode Record
    Expect 'engine\uninstall-manifest.json' $true
    if (!([ImgtidyPaths]::Stat($longFile))) { throw 'Long fixture missing' }
    $recorded = Get-Content -LiteralPath (Join-Path $root 'engine\uninstall-manifest.json') -Raw | ConvertFrom-Json
    if ($longFile.Substring($root.Length+1) -notin $recorded.path) { throw 'Long file not inventoried' }
    # Refresh after a reinstall and protect subsequent changes.
    Put 'engine\env\Lib\new.dll' 'new dependency'
    & $helper -Root $root -Mode Record
    Put 'resources\app\main.js' 'changed after installation'
    Put 'engine\env\Lib\later.txt' 'unrecorded'
    & $helper -Root $root -Mode Preview
    if (!([ImgtidyPaths]::Stat($longFile))) { throw 'Preview removed a file' }
    Expect 'engine\uninstall-manifest.json' $true
    & $helper -Root $root -Mode Remove
    if ([ImgtidyPaths]::Stat($longFile)) { throw 'Long path file was not removed' }
    if ([ImgtidyPaths]::Stat($longDir)) { throw 'Empty long path folder was not removed' }
    foreach ($p in @('engine\env\Lib\runtime.dll','engine\env\Lib\new.dll','locales\en-US.pak','chrome_100_percent.pak','engine\uninstall-manifest.json')) { Expect $p $false }
    foreach ($p in @('engine\install.json','models\weights.bin','models\hub\models--test\blobs\weights','models\torch\checkpoints\weights.pt','models\hub\personal.jpg','library\library.db','app\main.js','original.jpg','resources\app\main.js','engine\env\Lib\later.txt')) { Expect $p $true }
    # Opt-in model removal must not affect other locations or media.
    & $helper -Root $root -Mode Record
    & $helper -Root $root -Mode Preview -RemoveModels
    Expect 'models\hub\models--test\blobs\weights' $true
    Expect 'models\torch\checkpoints\weights.pt' $true
    & $helper -Root $root -Mode Remove -RemoveModels
    Expect 'models\hub\models--test\blobs\weights' $false
    Expect 'models\torch\checkpoints\weights.pt' $false
    foreach ($p in @('models\weights.bin','models\hub\personal.jpg','library\library.db','original.jpg')) { Expect $p $true }
    # An opted-in cache that contains a marked library must abort before removal.
    Put 'engine\env\Lib\guard.dll' 'runtime'
    Put 'models\hub\nested-library\.imgtidy-id.json' '{}'
    Put 'models\hub\nested-library\thumb.webp' 'preview'
    & $helper -Root $root -Mode Record
    $blocked = $false
    try { & $helper -Root $root -Mode Remove -RemoveModels } catch { $blocked = $true }
    if (!$blocked) { throw 'Model cache library removal was not blocked' }
    Expect 'engine\env\Lib\guard.dll' $true
    Expect 'models\hub\nested-library\thumb.webp' $true
    # Refuse adoption when a reserved program directory contains a marked library.
    Put 'engine\env\cache\.imgtidy-id.json' '{}'
    Put 'engine\env\cache\thumb.webp' 'preview'
    $blocked = $false
    try { & $helper -Root $root -Mode Record } catch { $blocked = $true }
    if (!$blocked) { throw 'Library adoption was not blocked' }
    Expect 'engine\env\cache\thumb.webp' $true
    Write-Host 'PASS: inventory repair, refresh, long-path removal, data preservation, optional model removal and library guards.'
} finally {
    # Only this randomly named, synthetic fixture is removed.
    if (Test-Path -LiteralPath $root) { Remove-Item -LiteralPath $root -Recurse -Force }
}
