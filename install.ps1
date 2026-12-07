# agy-switch installer for Windows — usage (PowerShell):
#   irm https://raw.githubusercontent.com/ZhangNy301/agy-switch/main/install.ps1 | iex
# or, from a cloned repo:  .\install.ps1
$ErrorActionPreference = 'Stop'

$RepoRaw = if ($env:AGY_SWITCH_REPO_RAW) { $env:AGY_SWITCH_REPO_RAW } else { 'https://raw.githubusercontent.com/ZhangNy301/agy-switch/main' }
$Root = Join-Path $env:LOCALAPPDATA 'agy-switch'
$BinDir = Join-Path $Root 'bin'
$Script = Join-Path $Root 'agy-switch.py'

Write-Host 'agy-switch installer'

# --- requirement: python >= 3.7 -------------------------------------------
# The `py` launcher is preferred: the launchers below keep working after a
# Python upgrade, where a stored python.exe path would go stale.
$PyCommand = $null
$Python = $null
$SysRoot = if ($env:SystemRoot) { $env:SystemRoot } else { 'C:\Windows' }
# PowerShell never runs a bare name from the current folder, but a relative
# PATH entry (".", "tools") still resolves under it: only trust absolute entries
$AbsPathDirs = @($env:Path -split ';' | ForEach-Object { $_.Trim().Trim('"').TrimEnd('\') } |
    Where-Object { $_ -match '^([A-Za-z]:|\\\\)' -and $_ -notmatch '^[A-Za-z]:[^\\]' })
foreach ($cand in @(@('py', '-3'), @('python'), @('python3'))) {
    $exe = $cand[0]
    $pre = @($cand | Select-Object -Skip 1)
    $exePath = $null
    if ($exe -eq 'py') {
        $sysPy = Join-Path $SysRoot 'py.exe'
        $localPy = Join-Path $env:LOCALAPPDATA 'Programs\Python\Launcher\py.exe'
        if (Test-Path -PathType Leaf $sysPy) { $exePath = $sysPy }
        elseif (Test-Path -PathType Leaf $localPy) { $exePath = $localPy }
    }
    if (-not $exePath) {
        $cmd = Get-Command $exe -CommandType Application -ErrorAction SilentlyContinue | Where-Object {
            (Split-Path -Parent $_.Source).TrimEnd('\') -in $AbsPathDirs
        } | Select-Object -First 1
        if ($cmd) { $exePath = $cmd.Source }
    }
    if (-not $exePath) { continue }
    try {
        # no quotes inside: Windows PowerShell 5.1 mangles them in native arguments
        $out = & $exePath @pre -c 'import sys; print(sys.executable * (sys.version_info[:2] >= (3, 7)))' 2>$null
    } catch { continue }
    if ($LASTEXITCODE -eq 0 -and $out -and (Test-Path $out)) {
        $Python = "$out".Trim()
        $PyCommand = if ($exe -eq 'py') { @($exePath) + $pre } else { @($Python) }
        break
    }
}
if (-not $Python) {
    Write-Error "Python 3.7+ is required but was not found.`n  install it with: winget install Python.Python.3.12"
}
Write-Host "  python: $Python"

New-Item -ItemType Directory -Force $BinDir | Out-Null

# --- install the script -----------------------------------------------------
$Local = if ($PSScriptRoot) { Join-Path $PSScriptRoot 'bin\agy-switch' } else { $null }
if ($Local -and (Test-Path $Local)) {
    Copy-Item $Local $Script -Force
} else {
    Invoke-WebRequest -UseBasicParsing "$RepoRaw/bin/agy-switch" -OutFile $Script
}

# .cmd files are read in the console code page, which can't hold every
# character (e.g. C:\Users\José): use the 8.3 short path for such paths.
function Get-CmdSafePath([string]$Path) {
    if ($Path -match '^[\x20-\x7e]*$') { return $Path }
    try {
        $fso = New-Object -ComObject Scripting.FileSystemObject
        $short = if (Test-Path -PathType Container $Path) { $fso.GetFolder($Path).ShortPath } else { $fso.GetFile($Path).ShortPath }
        if ($short -match '^[\x20-\x7e]*$') { return $short }
    } catch {}
    return $Path
}

$PySafe = (Get-CmdSafePath $PyCommand[0]).Replace('%', '%%')
$PyExe = '"' + $PySafe + '"'
$PyArgs = ($PyCommand | Select-Object -Skip 1) -join ' '
# %~dp0 is expanded by cmd itself, so a non-ASCII install folder never has to
# pass through the code page
$ScriptRef = '%~dp0..\agy-switch.py'
$Run = "$PyExe $PyArgs `"$ScriptRef`" %*"
if ($Run -match '^[\x00-\x7f]*$') {
    $Lines = '@echo off', $Run, 'exit /b %ERRORLEVEL%'
    $encoding = [Text.Encoding]::ASCII
} else {
    # no 8.3 short name for a non-ASCII Python path: write UTF-8 and switch cmd
    # to it, rather than letting ASCII encoding turn the path into "?". The
    # console's code page is put back afterwards (last word of chcp's localized
    # output; %%~n drops a trailing "."), and chcp is called by full path so a
    # chcp.com in the current folder can't run instead.
    $Chcp = '"%SystemRoot%\System32\chcp.com"'
    $Lines = '@echo off', 'setlocal',
        "for /f `"tokens=*`" %%a in ('%SystemRoot%\System32\chcp.com') do for %%b in (%%a) do set `"AGY_CP=%%~nb`"",
        "$Chcp 65001 >nul",
        $Run,
        'set "AGY_RC=%ERRORLEVEL%"',
        "if defined AGY_CP $Chcp %AGY_CP% >nul",
        'exit /b %AGY_RC%'
    $encoding = New-Object System.Text.UTF8Encoding $false
}
$Cmd = ($Lines -join "`r`n") + "`r`n"
foreach ($name in 'agy-switch', 'asw') {
    [IO.File]::WriteAllText((Join-Path $BinDir "$name.cmd"), $Cmd, $encoding)
}
Write-Host "  installed: $BinDir\agy-switch.cmd (+ asw alias)"

# --- PATH -------------------------------------------------------------------
# Read and write the registry value directly: [Environment]::Get/SetEnvironmentVariable
# expand %VARS% on read and save a plain string, flattening entries like
# %USERPROFILE%\... for good.
$EnvKey = [Microsoft.Win32.Registry]::CurrentUser.OpenSubKey('Environment', $true)
$Raw = [string]$EnvKey.GetValue('Path', '', [Microsoft.Win32.RegistryValueOptions]::DoNotExpandEnvironmentNames)
$Kind = if ($EnvKey.GetValueNames() -contains 'Path') { $EnvKey.GetValueKind('Path') } else { [Microsoft.Win32.RegistryValueKind]::ExpandString }
$Parts = @($Raw -split ';' | Where-Object { $_ })
if ($Parts -notcontains $BinDir) {
    $EnvKey.SetValue('Path', (@($Parts) + $BinDir) -join ';', $Kind)
    # tell Explorer and new terminals that the environment changed
    if (-not ('AgySwitch.EnvNotify' -as [type])) {
        Add-Type -Namespace AgySwitch -Name EnvNotify -MemberDefinition @'
[DllImport("user32.dll", SetLastError = true, CharSet = CharSet.Unicode)]
public static extern IntPtr SendMessageTimeout(IntPtr hWnd, uint Msg, UIntPtr wParam, string lParam, uint fuFlags, uint uTimeout, out UIntPtr lpdwResult);
'@
    }
    $result = [UIntPtr]::Zero
    [void][AgySwitch.EnvNotify]::SendMessageTimeout([IntPtr]0xffff, 0x1A, [UIntPtr]::Zero, 'Environment', 2, 5000, [ref]$result)
    $env:Path = "$env:Path;$BinDir"
    Write-Host "  added $BinDir to your user PATH (open a new terminal to pick it up)"
}
$EnvKey.Close()

Write-Host ''
Write-Host 'done. next steps:'
Write-Host '  agy-switch login    # add your first account'
Write-Host '  asw                 # interactive switcher'
