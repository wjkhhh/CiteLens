# 功能：解析显式配置路径并使用项目虚拟环境启动火山真实服务安全验证。
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)]
    [string]$Settings,
    [Parameter(Mandatory = $true)]
    [string]$EnvFile
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

function Find-ProjectPython {
    param([string]$RepoRoot)

    $localPython = Join-Path $RepoRoot ".venv\Scripts\python.exe"
    if (Test-Path -LiteralPath $localPython -PathType Leaf) {
        return $localPython
    }

    $gitCommonDir = (& git -C $RepoRoot rev-parse --git-common-dir 2>$null)
    if ($LASTEXITCODE -eq 0 -and $gitCommonDir) {
        $gitCommonDir = $gitCommonDir.Trim()
        if (-not [System.IO.Path]::IsPathRooted($gitCommonDir)) {
            $gitCommonDir = [System.IO.Path]::GetFullPath((Join-Path $RepoRoot $gitCommonDir))
        }
        $sharedPython = Join-Path (Split-Path -Parent $gitCommonDir) ".venv\Scripts\python.exe"
        if (Test-Path -LiteralPath $sharedPython -PathType Leaf) {
            return $sharedPython
        }
    }

    throw "Project virtual-environment Python was not found."
}

$repoRoot = Split-Path -Parent $PSScriptRoot
$resolvedSettings = (Resolve-Path -LiteralPath $Settings -ErrorAction Stop).Path
$resolvedEnvFile = (Resolve-Path -LiteralPath $EnvFile -ErrorAction Stop).Path
$python = Find-ProjectPython -RepoRoot $repoRoot
$sourceRoot = Join-Path $repoRoot "src"
$previousPythonPath = $env:PYTHONPATH
$pathSeparator = [System.IO.Path]::PathSeparator
$env:PYTHONPATH = if ($previousPythonPath) {
    "$sourceRoot$pathSeparator$previousPythonPath"
}
else {
    $sourceRoot
}

$exitCode = 1
Push-Location $repoRoot
try {
    & $python "$PSScriptRoot\verify_volcengine_services.py" `
        --settings $resolvedSettings `
        --env-file $resolvedEnvFile
    $exitCode = $LASTEXITCODE
}
finally {
    Pop-Location
    $env:PYTHONPATH = $previousPythonPath
}

exit $exitCode
