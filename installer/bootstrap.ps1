# IMGTidy setup steps. The installer runs this once per step and shows the output live.
#   bootstrap.ps1 -Step <electron|uv|python|torch|libs|models|finish> -Root <install folder>
# Written for Windows PowerShell 5.1 (built into Windows 10/11). Messages are plain ASCII on purpose.
param(
    [Parameter(Mandatory = $true)][string]$Step,
    [Parameter(Mandatory = $true)][string]$Root,
    [ValidateSet('gpu', 'cpu')][string]$Torch = 'gpu',
    [string]$Models = 'siglip2,openclip',
    [string]$AppVersion = '0.0.0',
    [ValidateSet(0,1)][int]$RecordInventory = 0,
    [string]$DiagnosticLog = ''
)

$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12

# ---------------------------------------------------------------- pinned versions
$ElectronVersion = '44.11.6'
$ElectronSha256  = 'bad2e25648b1365c48a22dab323db22bf5147891ddc0be1ff3ca08234d28d8f9'
$UvVersion       = '0.12.15'
$PythonVersion   = '3.12'
$TorchVersion    = '2.15.0'
$VisionVersion   = '0.29.2'
$TorchIndex = @{
    gpu      = 'https://download-r2.pytorch.org/whl/cu132'
    gpu_alt  = 'https://download-r2.pytorch.org/whl/cu134'
    cpu      = 'https://download-r2.pytorch.org/whl/cpu'
}

$Root    = [IO.Path]::GetFullPath($Root)
$Engine  = Join-Path $Root 'engine'
$Tmp     = Join-Path $Engine 'tmp'
$State   = Join-Path $Engine 'state'
$UvExe   = Join-Path $Engine 'uv\uv.exe'
$EnvDir  = Join-Path $Engine 'env'
$PyExe   = Join-Path $EnvDir 'Scripts\python.exe'
$Models_ = Join-Path $Root 'models'

function Say([string]$Text) {
    [Console]::Out.WriteLine($Text); [Console]::Out.Flush()
    if ($DiagnosticLog) {
        try { [IO.File]::AppendAllText($DiagnosticLog, ((Get-Date -Format o) + " | PID=$PID | $Step | $Text" + [Environment]::NewLine)) } catch { }
    }
}
function Fail([string]$Text) { Say ''; Say "ERROR: $Text"; exit 1 }
function Ensure-Dir([string]$Path) { if (-not (Test-Path $Path)) { New-Item -ItemType Directory -Force -Path $Path | Out-Null } }
function Mark-Done([string]$Name) { Ensure-Dir $State; Set-Content -Path (Join-Path $State "$Name.done") -Value (Get-Date -Format s) }
function Is-Done([string]$Name) { Test-Path (Join-Path $State "$Name.done") }
function Fmt-MB([double]$Bytes) { '{0:N0} MB' -f ($Bytes / 1MB) }

function Folder-Bytes([string]$Path) {
    if (-not (Test-Path $Path)) { return 0 }
    $sum = 0
    Get-ChildItem -LiteralPath $Path -Recurse -File -Force -ErrorAction SilentlyContinue | ForEach-Object { $sum += $_.Length }
    return $sum
}

# Download with a progress line every few seconds and up to 3 attempts.
function Get-File([string]$Url, [string]$Dest, [string]$Label) {
    Ensure-Dir (Split-Path $Dest)
    for ($attempt = 1; $attempt -le 3; $attempt++) {
        try {
            $req = [System.Net.HttpWebRequest]::Create($Url)
            $req.UserAgent = 'IMGTidy-Setup'
            $req.Timeout = 60000
            $req.ReadWriteTimeout = 300000
            $resp = $req.GetResponse()
            $total = $resp.ContentLength
            $in = $resp.GetResponseStream()
            $out = [IO.File]::Create($Dest)
            try {
                $buf = New-Object byte[] 1048576
                $done = 0
                $sw = [Diagnostics.Stopwatch]::StartNew()
                $nextReport = 0
                while (($n = $in.Read($buf, 0, $buf.Length)) -gt 0) {
                    $out.Write($buf, 0, $n)
                    $done += $n
                    if ($sw.ElapsedMilliseconds -ge $nextReport) {
                        $nextReport = $sw.ElapsedMilliseconds + 4000
                        if ($total -gt 0) {
                            $pct = [int](100 * $done / $total)
                            Say ("    {0}: {1} of {2} ({3}%)" -f $Label, (Fmt-MB $done), (Fmt-MB $total), $pct)
                        } else {
                            Say ("    {0}: {1}" -f $Label, (Fmt-MB $done))
                        }
                    }
                }
            } finally {
                $out.Close(); $in.Close(); $resp.Close()
            }
            Say ("    {0}: done ({1})" -f $Label, (Fmt-MB $done))
            return
        } catch {
            Say "    Download problem (attempt $attempt of 3): $($_.Exception.Message)"
            if ($attempt -eq 3) { Fail "Could not download $Label. Check your internet connection and run the installer again. Finished steps will be skipped." }
            Start-Sleep -Seconds (5 * $attempt)
        }
    }
}

function Get-Text([string]$Url) {
    $wc = New-Object System.Net.WebClient
    $wc.Headers.Add('User-Agent', 'IMGTidy-Setup')
    try { return $wc.DownloadString($Url) } finally { $wc.Dispose() }
}

function Check-Sha256([string]$File, [string]$Expected, [string]$Label) {
    if ($Expected -notmatch '^[0-9a-fA-F]{64}$') { Fail "Invalid SHA-256 checksum for $Label. Setup will not use this download." }
    $actual = (Get-FileHash -Algorithm SHA256 -LiteralPath $File).Hash.ToLower()
    if ($actual -ne $Expected.ToLower().Trim()) {
        Remove-Item -Force -LiteralPath $File -ErrorAction SilentlyContinue
        Fail "The $Label download was damaged or changed (checksum mismatch). Please run the installer again."
    }
    Say "    Checksum OK"
}

function Expand-Zip([string]$Zip, [string]$Dest) {
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    if (Test-Path $Dest) { Remove-Item -Recurse -Force -LiteralPath $Dest }
    [IO.Compression.ZipFile]::ExtractToDirectory($Zip, $Dest)
}

# Runs a program, shows its output live, and (optionally) reports how much a
# folder has grown while the program is quiet (useful for big pip downloads).
function Invoke-Native([string]$Exe, [string[]]$Arguments, [string]$WatchDir = '', [string]$WatchLabel = 'downloaded') {
    $line = '"' + $Exe + '"'
    foreach ($a in $Arguments) {
        if ($a -match '[\s&|<>^()]') { $line += ' "' + $a + '"' } else { $line += ' ' + $a }
    }
    $psi = New-Object System.Diagnostics.ProcessStartInfo
    $psi.FileName = Join-Path $env:SystemRoot 'System32\cmd.exe'
    $psi.Arguments = '/d /s /c "' + $line + ' 2>&1"'
    $psi.UseShellExecute = $false
    $psi.RedirectStandardOutput = $true
    $psi.CreateNoWindow = $true
    $p = [System.Diagnostics.Process]::Start($psi)
    $base = 0
    if ($WatchDir) { $base = Folder-Bytes $WatchDir }
    $lastShown = -1
    $quiet = [Diagnostics.Stopwatch]::StartNew()
    $task = $p.StandardOutput.ReadLineAsync()
    while ($true) {
        if ($task.Wait(5000)) {
            $l = $task.Result
            if ($null -eq $l) { break }
            if ($l.Trim()) { Say ('    ' + $l) }
            $task = $p.StandardOutput.ReadLineAsync()
        } elseif ($WatchDir -and $quiet.ElapsedMilliseconds -ge 15000) {
            $quiet.Restart()
            $mb = [int](((Folder-Bytes $WatchDir) - $base) / 1MB)
            if ($mb -ne $lastShown -and $mb -gt 1) { $lastShown = $mb; Say ("    ... {0:N0} MB {1} so far" -f $mb, $WatchLabel) }
            else { Say '    ... still working' }
        }
    }
    $p.WaitForExit()
    return $p.ExitCode
}

function Use-UvEnvironment {
    # Do not inherit user uv overrides (indexes, mirrors, insecure hosts or hash settings).
    # This modifies only the bootstrap child process, never the user's environment.
    Get-ChildItem Env: | Where-Object { $_.Name -like 'UV_*' } | ForEach-Object {
        Remove-Item -LiteralPath ('Env:' + $_.Name)
    }
    $env:UV_NO_CONFIG = '1'

    $env:UV_PYTHON_INSTALL_DIR = Join-Path $Engine 'python'
    $env:UV_CACHE_DIR = Join-Path $Tmp 'uv-cache'
    $env:UV_PYTHON_PREFERENCE = 'only-managed'   # never touch a Python the user already has
    $env:UV_NO_PROGRESS = '1'
    $env:UV_LINK_MODE = 'copy'
    $env:UV_HTTP_TIMEOUT = '300'
    Remove-Item Env:VIRTUAL_ENV -ErrorAction SilentlyContinue
    Remove-Item Env:PYTHONHOME -ErrorAction SilentlyContinue
    Remove-Item Env:PYTHONPATH -ErrorAction SilentlyContinue
}

function Use-EngineEnvironment {
    $env:PYTHONPATH = Join-Path $Engine 'backend'
    $env:PYTHONUTF8 = '1'
    $env:PYTHONUNBUFFERED = '1'
    $env:HF_HOME = $Models_
    $env:TORCH_HOME = Join-Path $Models_ 'torch'
    $env:HF_HUB_DISABLE_PROGRESS_BARS = '1'
    $env:HF_HUB_DISABLE_IMPLICIT_TOKEN = '1'
    $env:HF_HUB_DISABLE_SYMLINKS_WARNING = '1'
}

# ---------------------------------------------------------------- steps
function Step-Electron {
    $exe = Join-Path $Root 'IMGTidy.exe'
    if ((Is-Done "electron-$ElectronVersion") -and (Test-Path $exe)) { Say '  Already installed, skipping.'; return }
    $zip = Join-Path $Tmp "electron-$ElectronVersion.zip"
    Get-File "https://github.com/electron/electron/releases/download/v$ElectronVersion/electron-v$ElectronVersion-win32-x64.zip" $zip 'App window'
    Check-Sha256 $zip $ElectronSha256 'app window'
    $x = Join-Path $Tmp 'electron'
    Say '  Unpacking ...'
    Expand-Zip $zip $x
    Remove-Item -Force -ErrorAction SilentlyContinue (Join-Path $x 'resources\default_app.asar')
    $rc = Invoke-Native (Join-Path $env:SystemRoot 'System32\robocopy.exe') @($x, $Root, '/E', '/NFL', '/NDL', '/NJH', '/NJS', '/NP', '/R:2', '/W:2')
    if ($rc -ge 8) { Fail 'The app window files could not be copied. Is IMGTidy still open?' }
    if (Test-Path $exe) { Remove-Item -Force -LiteralPath $exe }
    Move-Item -LiteralPath (Join-Path $Root 'electron.exe') -Destination $exe
    $rcedit = Join-Path $Engine 'tools\rcedit-x64.exe'
    $icon = Join-Path $Root 'resources\app\assets\icon.ico'
    if ((Test-Path $rcedit) -and (Test-Path $icon)) {
        Say '  Applying the IMGTidy icon and name ...'
        $code = Invoke-Native $rcedit @($exe, '--set-icon', $icon,
            '--set-version-string', 'ProductName', 'IMGTidy',
            '--set-version-string', 'FileDescription', 'IMGTidy',
            '--set-version-string', 'CompanyName', 'IMGTidy',
            '--set-version-string', 'InternalName', 'IMGTidy',
            '--set-version-string', 'OriginalFilename', 'IMGTidy.exe',
            '--set-product-version', $AppVersion)
        if ($code -ne 0) { Say '  (Could not change the icon; IMGTidy will still work.)' }
    }
    Remove-Item -Recurse -Force -LiteralPath $x, $zip -ErrorAction SilentlyContinue
    Mark-Done "electron-$ElectronVersion"
    Say '  App window ready.'
}

function Step-Uv {
    if ((Is-Done "uv-$UvVersion") -and (Test-Path $UvExe)) { Say '  Already installed, skipping.'; return }
    $name = 'uv-x86_64-pc-windows-msvc.zip'
    $base = "https://github.com/astral-sh/uv/releases/download/$UvVersion"
    $zip = Join-Path $Tmp $name
    Get-File "$base/$name" $zip 'Package manager'
    try {
        $expected = ((Get-Text "$base/$name.sha256").Trim() -split '\s+')[0]
    } catch {
        Fail "Could not obtain the package manager checksum. Setup will not use an unverified download. $($_.Exception.Message)"
    }
    Check-Sha256 $zip $expected 'package manager'
    $x = Join-Path $Tmp 'uv'
    Expand-Zip $zip $x
    Ensure-Dir (Split-Path $UvExe)
    Copy-Item -Force (Join-Path $x 'uv.exe') $UvExe
    Remove-Item -Recurse -Force -LiteralPath $x, $zip -ErrorAction SilentlyContinue
    Mark-Done "uv-$UvVersion"
    Say '  Package manager ready.'
}

function Test-EnvPython {
    if (-not (Test-Path $PyExe)) { return $false }
    return ((Invoke-Native $PyExe @('-c', 'import sys; print(sys.version)')) -eq 0)
}

function Step-Python {
    Use-UvEnvironment
    if (Test-EnvPython) { Say '  Python environment already exists, skipping.'; return }
    if (Test-Path $EnvDir) {
        # Usually means the IMGTidy folder was moved: the environment's launcher still
        # points at the old place. Rebuild just the launcher and keep the installed libraries.
        Say '  Repairing the Python environment (was the IMGTidy folder moved?) ...'
        Invoke-Native $UvExe @('python', 'install', $PythonVersion) | Out-Null
        Invoke-Native $UvExe @('venv', $EnvDir, '--python', $PythonVersion, '--allow-existing') | Out-Null
        if (Test-EnvPython) { Say '  Python environment repaired.'; return }
        Say '  Repair did not work; setting up Python and its libraries from scratch ...'
        Remove-Item -Recurse -Force -LiteralPath $EnvDir
        Remove-Item -Force -ErrorAction SilentlyContinue (Join-Path $State 'torch-*.done'), (Join-Path $State 'libs.done')
    }
    Say "  Downloading Python $PythonVersion (private copy, about 30 MB) ..."
    $code = Invoke-Native $UvExe @('python', 'install', $PythonVersion)
    if ($code -ne 0) { Fail 'Python could not be downloaded.' }
    $code = Invoke-Native $UvExe @('venv', $EnvDir, '--python', $PythonVersion)
    if ($code -ne 0) { Fail 'The Python environment could not be created.' }
    Say '  Python ready.'
}

function Install-Torch([string]$Index, [bool]$Reinstall) {
    $Flavor = ($Index -split '/')[-1]
    # Explicit wheel URLs keep all other dependency resolution on PyPI.
    # Official Windows x64 wheels: torch is CPython 3.12, vision is py3-none.
    $torchWheel = "$Index/torch-${TorchVersion}%2B${Flavor}-cp312-cp312-win_amd64.whl"
    $visionWheel = "$Index/torchvision-${VisionVersion}%2B${Flavor}-py3-none-win_amd64.whl"
    Say "  PyTorch wheel: $torchWheel"
    Say "  Torchvision wheel: $visionWheel"
    $req = Join-Path $Engine 'requirements.txt'
    $args_ = @('pip', 'install', '--python', $PyExe, $torchWheel, $visionWheel, '-r', $req, '--default-index', 'https://pypi.org/simple')
    if ($Reinstall) { $args_ += @('--reinstall-package', 'torch', '--reinstall-package', 'torchvision') }
    Say '  Resolving the full AI dependency set before installation ...'
    $code = Invoke-Native $UvExe ($args_ + @('--dry-run')) (Join-Path $Tmp 'uv-cache') 'downloaded'
    if ($code -ne 0) { return $code }
    return (Invoke-Native $UvExe $args_ (Join-Path $Tmp 'uv-cache') 'downloaded')
}

function Step-Torch {
    Use-UvEnvironment
    Use-EngineEnvironment
    $marker = "torch-$TorchVersion-$Torch"
    # A marker is not evidence of a usable engine. Check even if it exists.
    if (Is-Done $marker) {
        Say '  Checking the previously installed AI engine ...'
        $code = Invoke-Native $PyExe @('-m', 'imgtidy.bootstrap', 'engine-check', '--mode', $Torch)
        if ($code -eq 0) { Say '  Existing AI engine verified; skipping download.'; return }
        Say '  Existing AI engine does not match the selected mode. Repairing ...'
    }
    Remove-Item -Force -ErrorAction SilentlyContinue (Join-Path $State 'torch-*.done')
    if ($Torch -eq 'gpu') {
        Say '  Installing the CUDA 13.2 PyTorch and Torchvision pair ...'
        $code = Install-Torch $TorchIndex.gpu $true
        if ($code -eq 0) { $code = Invoke-Native $PyExe @('-m', 'imgtidy.bootstrap', 'engine-check', '--mode', 'gpu') }
        if ($code -ne 0) {
            Say '  Trying the CUDA 13.4 build ...'
            $alt = Install-Torch $TorchIndex.gpu_alt $true
            if ($alt -ne 0) { Fail 'Alternative CUDA PyTorch installation failed. See the setup log.' }
            $code = Invoke-Native $PyExe @('-m', 'imgtidy.bootstrap', 'engine-check', '--mode', 'gpu')
        }
        if ($code -ne 0) { Fail 'NVIDIA GPU computation failed. Setup will not silently switch to CPU. Retry or explicitly select CPU-only setup.' }
    } else {
        Say '  Installing the CPU-only PyTorch and Torchvision pair ...'
        $code = Install-Torch $TorchIndex.cpu $true
        if ($code -ne 0) { Fail 'PyTorch could not be installed.' }
        $code = Invoke-Native $PyExe @('-m', 'imgtidy.bootstrap', 'engine-check', '--mode', 'cpu')
        if ($code -ne 0) { Fail 'CPU engine verification failed.' }
    }
    Remove-Item -Recurse -Force -LiteralPath (Join-Path $Tmp 'uv-cache') -ErrorAction SilentlyContinue
    Mark-Done $marker
    Say '  AI engine ready.'
}

function Step-Libs {
    Use-UvEnvironment
    Use-EngineEnvironment
    Say '  Installing the remaining libraries (about 400 MB) ...'
    $req = Join-Path $Engine 'requirements.txt'
    Ensure-Dir $Tmp
    $constraints = Join-Path $Tmp 'torch-constraints.txt'
    $code = Invoke-Native $PyExe @('-m', 'imgtidy.bootstrap', 'torch-constraints', $constraints)
    if ($code -ne 0) { Fail 'Could not identify the installed PyTorch wheels. Run setup again.' }
    $code = Invoke-Native $UvExe @('pip', 'install', '--python', $PyExe, '-r', $req, '--constraint', $constraints, '--default-index', 'https://pypi.org/simple') (Join-Path $Tmp 'uv-cache') 'downloaded'
    if ($code -ne 0) { Fail 'The Python libraries could not be installed with the existing PyTorch wheels. See the setup log.' }
    $code = Invoke-Native $PyExe @('-m', 'imgtidy.bootstrap', 'torch-constraints', $constraints, '--verify')
    if ($code -ne 0) { Fail 'The PyTorch wheel versions changed unexpectedly.' }
    $code = Invoke-Native $PyExe @('-m', 'imgtidy.bootstrap', 'engine-check', '--mode', $Torch)
    if ($code -ne 0) { Fail 'AI engine failed verification after dependency installation.' }
    $code = Invoke-Native $UvExe @('pip', 'check', '--python', $PyExe)
    if ($code -ne 0) { Fail 'Installed Python dependency consistency check failed.' }
    Remove-Item -LiteralPath $constraints -Force
    Remove-Item -Recurse -Force -LiteralPath (Join-Path $Tmp 'uv-cache') -ErrorAction SilentlyContinue
    Mark-Done 'libs'
    Say '  Libraries ready.'
}

function Step-Models {
    Use-EngineEnvironment
    Ensure-Dir $Models_
    $code = Invoke-Native $PyExe @('-m', 'imgtidy.bootstrap', 'download-models', '--models', $Models)
    if ($code -ne 0) {
        Say ''
        Say '  Some models were not downloaded now. IMGTidy downloads them automatically'
        Say '  the first time they are needed, so setup can continue.'
    }
}

function Step-Finish {
    Use-EngineEnvironment
    Say '  Cleaning up temporary files ...'
    Remove-Item -Recurse -Force -LiteralPath $Tmp -ErrorAction SilentlyContinue
    $info = @{ version = $AppVersion; torch = $Torch; installed = (Get-Date -Format s) } | ConvertTo-Json
    Say '  Checking the installation ...'
    $code = Invoke-Native $PyExe @('-c', 'import imgtidy.server; import torch; import torchvision; import transformers; import huggingface_hub; import open_clip; import PIL; import numpy; import fastapi')
    if ($code -ne 0) { Fail 'The installed image backend could not be imported. Run setup again to repair it.' }
    $code = Invoke-Native $PyExe @('-m', 'imgtidy.bootstrap', 'engine-check', '--mode', $Torch)
    if ($code -ne 0) { Fail 'Final AI engine verification failed. Setup is not complete.' }
    Set-Content -Path (Join-Path $Engine 'install.json') -Value $info
    if ($RecordInventory -eq 1) {
        Say '  Recording installed program files for safe uninstall ...'
        & (Join-Path $Engine 'uninstall-files.ps1') -Root $Root -Mode Record
    } else {
        Say '  Existing uninstall inventory left unchanged.'
    }
    Say '  Done.'
}


try {
    Say "Step started (64-bit host: $([Environment]::Is64BitProcess))"
    Ensure-Dir $Engine
    switch ($Step) {
        'electron'       { Step-Electron }
        'uv'             { Step-Uv }
        'python'         { Step-Python }
        'torch'          { Step-Torch }
        'libs'           { Step-Libs }
        'models'         { Step-Models }
        'finish'         { Step-Finish }
        default          { Fail "Unknown step '$Step'" }
    }
    Say "Step completed"
    exit 0
} catch {
    Say $_.ScriptStackTrace
    Fail $_.Exception.Message
}
