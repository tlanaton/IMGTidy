# Inventory only reserved program locations. Never traverse reparse points.
param([Parameter(Mandatory=$true)][string]$Root,
      [ValidateSet('Record','Remove','Preview')][string]$Mode = 'Remove',
      [switch]$KeepManifest,
      [switch]$RemoveModels)
Write-Output 'IMGTidy cleanup helper M34.7'
[AppContext]::SetSwitch('Switch.System.IO.UseLegacyPathHandling', $false)
[AppContext]::SetSwitch('Switch.System.IO.BlockLongPaths', $false)
$ErrorActionPreference = 'Stop'
$Root = [IO.Path]::GetFullPath($Root).TrimEnd('\')
if ($Root -notmatch '^[A-Za-z]:\\' -or $Root.Length -lt 4 -or $Root -eq [IO.Path]::GetPathRoot($Root)) { throw 'Unsafe installation root' }
$manifest = Join-Path $Root 'engine\uninstall-manifest.json'
$programDirs = @('engine\backend','engine\env','engine\python','engine\uv','engine\state','engine\tools','resources','locales')
# Only these private model cache locations are eligible, never global caches.
$modelDirs = @('models\hub','models\torch')
$programFiles = @('engine\bootstrap.ps1','engine\uninstall-files.ps1','engine\imgtidy-cli.bat','engine\requirements.txt','engine\fresh-install.flag','chrome_100_percent.pak','chrome_200_percent.pak','d3dcompiler_47.dll','dxcompiler.dll','dxil.dll','ffmpeg.dll','icudtl.dat','libEGL.dll','libGLESv2.dll','resources.pak','snapshot_blob.bin','v8_context_snapshot.bin','vk_swiftshader.dll','vk_swiftshader_icd.json','vulkan-1.dll','LICENSE.electron.txt','LICENSES.chromium.html','version')
# Use Unicode Win32 APIs with extended paths; Windows PowerShell 5.1's
# filesystem provider and legacy .NET path helpers can reject >260 characters.
if (-not ('ImgtidyPaths' -as [type])) {
# Avoid resolving managed System.dll against the native NSIS System.dll plugin.
$framework = [Runtime.InteropServices.RuntimeEnvironment]::GetRuntimeDirectory()
$previousCwd = [Environment]::CurrentDirectory
Push-Location -LiteralPath $framework
try {
[Environment]::CurrentDirectory = $framework
Write-Output ('Helper host: {0}; {1}-bit; compiler directory: {2}' -f $PSVersionTable.PSVersion, ([IntPtr]::Size * 8), $framework)
Add-Type -ReferencedAssemblies @((Join-Path $framework 'System.dll'), (Join-Path $framework 'System.Core.dll')) -TypeDefinition @'
using System;
using System.IO;
using System.ComponentModel;
using System.Runtime.InteropServices;
using System.Collections.Generic;
public static class ImgtidyPaths {
 [StructLayout(LayoutKind.Sequential, CharSet=CharSet.Unicode)]
 public struct Data {
  public uint Attr, CreatedLow, CreatedHigh, AccessLow, AccessHigh, WriteLow, WriteHigh, SizeHigh, SizeLow, Reserved0, Reserved1;
  [MarshalAs(UnmanagedType.ByValTStr, SizeConst=260)] public string Name;
  [MarshalAs(UnmanagedType.ByValTStr, SizeConst=14)] public string Alternate;
 }
 [DllImport("kernel32.dll", CharSet=CharSet.Unicode, ExactSpelling=true, SetLastError=true)] static extern IntPtr FindFirstFileW(string p, out Data d);
 [DllImport("kernel32.dll", CharSet=CharSet.Unicode, ExactSpelling=true, SetLastError=true)] static extern bool FindNextFileW(IntPtr h, out Data d);
 [DllImport("kernel32.dll", SetLastError=true)] static extern bool FindClose(IntPtr h);
 [DllImport("kernel32.dll", CharSet=CharSet.Unicode, ExactSpelling=true, SetLastError=true)] static extern bool DeleteFileW(string p);
 [DllImport("kernel32.dll", CharSet=CharSet.Unicode, ExactSpelling=true, SetLastError=true)] static extern bool RemoveDirectoryW(string p);
 static string Extended(string p) { return p.StartsWith(@"\\") ? @"\\?\UNC\" + p.Substring(2) : @"\\?\" + p; }
 public class Item {
  public string FullName; public FileAttributes Attributes; public long Length; public DateTime LastWriteTimeUtc;
  public bool PSIsContainer { get { return (Attributes & FileAttributes.Directory)!=0; } }
 }
 static Item Convert(string p, Data d) { return new Item { FullName=p, Attributes=(FileAttributes)d.Attr, Length=((long)d.SizeHigh<<32)|d.SizeLow, LastWriteTimeUtc=DateTime.FromFileTimeUtc(((long)d.WriteHigh<<32)|d.WriteLow) }; }
 public static Item Stat(string p) {
  Data d; IntPtr h=FindFirstFileW(Extended(p),out d);
  if(h==new IntPtr(-1)) { int e=Marshal.GetLastWin32Error(); if(e==2||e==3) return null; throw new Win32Exception(e,p); }
  FindClose(h); return Convert(p,d);
 }
 public static Item[] Children(string p) {
  var items=new List<Item>(); Data d; IntPtr h=FindFirstFileW(Extended(p+@"\*"),out d);
  if(h==new IntPtr(-1)) { int e=Marshal.GetLastWin32Error(); if(e==2) return items.ToArray(); throw new Win32Exception(e,p); }
  try { do { if(d.Name!="." && d.Name!="..") items.Add(Convert(p+@"\"+d.Name,d)); } while(FindNextFileW(h,out d)); int e=Marshal.GetLastWin32Error(); if(e!=18) throw new Win32Exception(e,p); } finally { FindClose(h); }
  return items.ToArray();
 }
 public static void Delete(string p) { if(!DeleteFileW(Extended(p))) throw new Win32Exception(Marshal.GetLastWin32Error(),p); }
 public static void RemoveDir(string p) { if(!RemoveDirectoryW(Extended(p))) throw new Win32Exception(Marshal.GetLastWin32Error(),p); }
}
'@
} catch {
    Write-Output ($_.Exception.ToString())
    Write-Output $_.ScriptStackTrace
    throw
} finally {
    [Environment]::CurrentDirectory = $previousCwd
    Pop-Location
}
}
function Parent([string]$Path) { $i=$Path.LastIndexOf('\'); if ($i -gt 2) { $Path.Substring(0,$i) } }
function Assert-PlainPath([string]$Path) {
    # Check ancestors before inspecting the leaf so a junction is never followed.
    $ancestors = New-Object 'System.Collections.Generic.List[string]'
    $p = $Path
    while ($p) { $ancestors.Add($p); $p = Parent $p }
    for ($i=$ancestors.Count-1; $i -ge 0; $i--) {
        $p = $ancestors[$i]
        $item = [ImgtidyPaths]::Stat($p)
        if ($item -and ($item.Attributes -band [IO.FileAttributes]::ReparsePoint)) { throw "Reparse point: $p" }
    }
}
function Is-SafeRelativePath([string]$Rel) {
    if (!$Rel -or $Rel -match '(^|\\)\.\.?($|\\)|[:/]') { return $false }
    if ($Rel -match '[*?<>|"\x00-\x1f]' -or ($Rel.Split('\') | Where-Object { !$_ -or $_ -match '[. ]$' })) { return $false }
    return $true
}
function Is-ProgramPath([string]$Rel) {
    if (!(Is-SafeRelativePath $Rel)) { return $false }
    if ($Rel -in $programFiles) { return $true }
    foreach ($dir in $programDirs) { if ($Rel.StartsWith($dir+'\',[StringComparison]::OrdinalIgnoreCase)) { return $true } }
    return $false
}
function Is-ModelPath([string]$Rel) {
    if (!(Is-SafeRelativePath $Rel)) { return $false }
    # Do not take ownership of recognizable personal media or databases.
    if ($Rel -match '(?i)\.(jpg|jpeg|png|gif|webp|avif|bmp|tiff?|ico|heic|heif|raw|dng|cr2|cr3|nef|arw|raf|orf|rw2|psd|svg|jxl|mp4|mov|mkv|wav|mp3|db|sqlite3?|db-wal|db-shm)$') { return $false }
    foreach ($dir in $modelDirs) { if ($Rel.StartsWith($dir+'\',[StringComparison]::OrdinalIgnoreCase)) { return $true } }
    return $false
}
function Assert-NoLibrary([string]$Path) {
    $d = Parent $Path
    while ($d -and $d.StartsWith($Root+'\',[StringComparison]::OrdinalIgnoreCase)) {
        foreach ($marker in @('.imgtidy-id.json','.toktidy-id.json','library.db')) {
            if ([ImgtidyPaths]::Stat($d+'\'+$marker)) { throw "Library data detected at $d; refusing program cleanup there." }
        }
        $d = Parent $d
    }
}
function Entry($item) {
    Assert-NoLibrary $item.FullName
    @{path=$item.FullName.Substring($Root.Length+1); size=$item.Length; ticks=$item.LastWriteTimeUtc.Ticks.ToString()}
}
function Inventory([string]$Dir) {
    Assert-PlainPath $Dir
    if (!([ImgtidyPaths]::Stat($Dir)).PSIsContainer) { return }
    foreach ($item in [ImgtidyPaths]::Children($Dir)) {
        if ($item.Attributes -band [IO.FileAttributes]::ReparsePoint) { Write-Warning "Skipping reparse point $($item.FullName)"; continue }
        if ($item.PSIsContainer) { Inventory $item.FullName }
        else { Entry $item }
    }
}
Assert-PlainPath $manifest
if ($Mode -eq 'Record') {
    if (!(Test-Path -LiteralPath (Join-Path $Root 'engine\install.json') -PathType Leaf)) { throw 'Missing installer marker' }
    $entries = @(
        foreach ($dir in $programDirs) { Inventory (Join-Path $Root $dir) }
        foreach ($rel in $programFiles) {
            $p = Join-Path $Root $rel
            Assert-PlainPath $p
            if (Test-Path -LiteralPath $p -PathType Leaf) { Entry (Get-Item -LiteralPath $p -Force) }
        }
    )
    $temp = "$manifest.new"
    Assert-PlainPath $temp
    ConvertTo-Json -InputObject $entries -Depth 3 | Set-Content -LiteralPath $temp -Encoding UTF8
    Move-Item -LiteralPath $temp -Destination $manifest -Force
    Write-Output "Recorded $($entries.Count) program files; models, library and source files excluded."
    return
}
if (!(Test-Path -LiteralPath $manifest -PathType Leaf)) { throw 'No uninstall inventory; refusing automatic runtime removal.' }
# Windows PowerShell 5.1 emits a JSON array as a single pipeline object.
# Assign the result directly, then enumerate it in foreach, not @(...pipeline...).
$entries = Get-Content -LiteralPath $manifest -Raw | ConvertFrom-Json
if ($null -eq $entries) { throw 'Empty uninstall inventory; refusing cleanup.' }
Write-Output ("Inventory entries: {0}" -f @($entries).Count)
# Validate lexical paths first. Check reparse points and library markers
# immediately before each deletion; retain individual inaccessible files.
$targets = @(
    foreach ($entry in $entries) {
        if ($null -eq $entry -or $entry -is [array] -or $entry.path -isnot [string] -or $null -eq $entry.size -or $entry.size -is [array] -or $entry.ticks -isnot [string]) {
            throw 'Invalid inventory entry: expected one path, size and timestamp per file.'
        }
        $rel = [string]$entry.path
        if (!(Is-ProgramPath $rel)) { Write-Warning "Retaining non-program entry: $rel"; continue }
        $p = $Root+'\'+$rel
        if (!$p.StartsWith($Root+'\',[StringComparison]::OrdinalIgnoreCase)) { throw 'Path outside install root' }
        @{path=$p; rel=$rel; size=[long]$entry.size; ticks=[string]$entry.ticks}
    }
)
# Model files are never adopted from a program manifest. Snapshot only the
# explicitly selected private cache directories before any deletion begins.
if ($RemoveModels) {
    $modelTargets = @(
        foreach ($dir in $modelDirs) {
            foreach ($entry in (Inventory (Join-Path $Root $dir))) {
                $rel = [string]$entry.path
                if (!(Is-ModelPath $rel)) { Write-Warning "Retaining non-cache media or database: $rel"; continue }
                @{path=$Root+'\'+$rel; rel=$rel; size=[long]$entry.size; ticks=[string]$entry.ticks}
            }
        }
    )
    Write-Output "Optional model cache entries: $($modelTargets.Count)"
    $targets += $modelTargets
}
$dirs = New-Object 'System.Collections.Generic.HashSet[string]'
$failed = 0; $retained = 0; $removed = 0; [long]$bytes = 0
foreach ($entry in $targets) {
    $p = $entry.path
    try {
        Assert-PlainPath $p
        Assert-NoLibrary $p
        $item = [ImgtidyPaths]::Stat($p)
        if (!$item) { continue }
        if ($item.PSIsContainer) { throw "Expected file: $p" }
        if ($item.Length -ne $entry.size -or $item.LastWriteTimeUtc.Ticks.ToString() -ne $entry.ticks) {
            Write-Output "Retained modified file: $($entry.rel)"; $retained++; continue
        }
        if ($Mode -eq 'Preview') { $bytes += $entry.size; $removed++; continue }
        [ImgtidyPaths]::Delete($p)
        $bytes += $entry.size; $removed++
        $d = Parent $p
        while ($d -and $d -ne $Root) { [void]$dirs.Add($d); $d = Parent $d }
    } catch { Write-Output "Retained $($entry.rel) : $_"; $failed++ }
}
foreach ($d in ($dirs | Sort-Object Length -Descending)) {
    try {
        Assert-PlainPath $d
        if (([ImgtidyPaths]::Stat($d)).PSIsContainer -and !([ImgtidyPaths]::Children($d).Count)) { [ImgtidyPaths]::RemoveDir($d) }
    } catch { Write-Output "Retained directory $d : $_" }
}
if ($Mode -eq 'Preview') {
    Write-Output ('PREVIEW: {0} eligible files ({1:N1} MiB logical size); {2} modified files; {3} failures. No files deleted.' -f $removed, ($bytes / 1MB), $retained, $failed)
    if ($failed) { throw 'Preview encountered errors; do not proceed with removal.' }
    return
}
Write-Output ('Removed {0} files ({1:N1} MiB logical size); retained {2} modified files; {3} failures.' -f $removed, ($bytes / 1MB), $retained, $failed)
if ($failed) { throw "$failed files could not be removed; close running IMGTidy processes and retry." }
if (!$KeepManifest) { Remove-Item -LiteralPath $manifest -Force }
if ($RemoveModels) { Write-Output 'Selected private model caches processed. Library, settings, other model locations and unrecorded program files retained.' }
else { Write-Output 'Models, library, settings and unrecorded files retained.' }
