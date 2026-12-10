param(
    [string]$Toolset = '14.44',
    [string]$InstallPath = 'C:\BuildTools\18-ci',
    [string]$ExpectedClVersion = '',
    [switch]$LoadEnv
)

$ErrorActionPreference = 'Stop'

function Find-InstalledClVersion([string]$Root, [string]$ToolsetPrefix) {
    $msvcRoot = Join-Path $Root 'VC\Tools\MSVC'
    if (-not (Test-Path -LiteralPath $msvcRoot)) {
        return $null
    }
    foreach ($dir in (Get-ChildItem -LiteralPath $msvcRoot -Directory)) {
        if ($ToolsetPrefix -and -not $dir.Name.StartsWith($ToolsetPrefix)) {
            continue
        }
        $cl = Join-Path $dir.FullName 'bin\Hostx64\x64\cl.exe'
        if (Test-Path -LiteralPath $cl) {
            $ver = (Get-Item -LiteralPath $cl).VersionInfo.FileVersion
            if (-not $ExpectedClVersion -or $ver -eq $ExpectedClVersion) {
                return @{
                    ToolsetDir = $dir.Name
                    ClPath     = $cl
                    ClVersion  = $ver
                }
            }
        }
    }
    return $null
}

$installed = Find-InstalledClVersion -Root $InstallPath -ToolsetPrefix $Toolset
if (-not $installed) {
    $tempRoot = if ($env:RUNNER_TEMP) { $env:RUNNER_TEMP } else { [IO.Path]::GetTempPath() }
    $bt = Join-Path $tempRoot 'vs_buildtools.exe'
    Invoke-WebRequest -UseBasicParsing -Uri 'https://aka.ms/vs/18/stable/vs_buildtools.exe' -OutFile $bt
    $sig = Get-AuthenticodeSignature -FilePath $bt
    if ($sig.Status -ne 'Valid' -or $sig.SignerCertificate.Subject -notmatch 'O=Microsoft Corporation') {
        throw "vs_buildtools.exe is not signed by Microsoft ($($sig.Status))"
    }

    $args = @('--installPath', ('"' + $InstallPath + '"'), '--quiet', '--wait', '--norestart', '--nocache')
    foreach ($component in @(
        'Microsoft.VisualStudio.Component.VC.14.44.17.14.x86.x64',
        'Microsoft.VisualStudio.Component.VC.CoreBuildTools',
        'Microsoft.VisualStudio.Component.Windows11SDK.26100',
        'Microsoft.VisualStudio.Component.VC.CMake.Project'
    )) {
        $args += @('--add', $component)
    }

    $proc = Start-Process -FilePath $bt -ArgumentList $args -Wait -PassThru
    Write-Host "vs_buildtools.exe exit code $($proc.ExitCode)"
    if ($proc.ExitCode -ne 0 -and $proc.ExitCode -ne 3010) {
        throw "vs_buildtools.exe exited with $($proc.ExitCode)"
    }

    $installed = Find-InstalledClVersion -Root $InstallPath -ToolsetPrefix $Toolset
    if (-not $installed) {
        if ($ExpectedClVersion) {
            throw "Expected MSVC $Toolset ($ExpectedClVersion) not found under $InstallPath after installation."
        }
        throw "MSVC $Toolset was not found under $InstallPath after installation."
    }
}

Write-Host "Using pinned MSVC $($installed.ToolsetDir) (cl.exe $($installed.ClVersion)) at $InstallPath"

if ($LoadEnv) {
    $vcvars = Join-Path $InstallPath 'VC\Auxiliary\Build\vcvars64.bat'
    $devcmd = Join-Path $InstallPath 'Common7\Tools\VsDevCmd.bat'
    if (Test-Path -LiteralPath $vcvars) {
        $call = "`"$vcvars`" -vcvars_ver=$($installed.ToolsetDir)"
    } elseif (Test-Path -LiteralPath $devcmd) {
        $call = "`"$devcmd`" -arch=x64 -host_arch=x64 -vcvars_ver=$($installed.ToolsetDir) -no_logo"
    } else {
        throw "Build Tools were not installed: neither $vcvars nor $devcmd exists"
    }

    $lines = cmd /c "$call >nul && set"
    if ($LASTEXITCODE) {
        throw "the developer environment script failed with exit code $LASTEXITCODE"
    }
    if (-not $env:GITHUB_ENV) {
        throw 'GITHUB_ENV is not set when -LoadEnv was requested.'
    }
    foreach ($line in $lines) {
        if ($line -match '^([A-Za-z_][A-Za-z0-9_()]*)=(.*)$') {
            "$($Matches[1])=$($Matches[2])" | Out-File -FilePath $env:GITHUB_ENV -Append -Encoding utf8
        }
    }
}
