# 功能：安全加载外部真实服务配置并执行隔离验证。
# External real-service verification entry point.
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)]
    [string]$EnvFile,
    [string]$Settings = "config/settings.real-services.local.yaml",
    [string]$CollectionPrefix = "agent-mini-real-validation",
    [string]$FixtureSourceDir,
    [string]$RerankerProvider,
    [string[]]$FixtureQuery,
    [int[]]$FixtureCaseIndex,
    [switch]$VerifyReranker,
    [switch]$SkipIngestQuery
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

function Import-ExternalEnvironment {
    param([string]$Path)

    foreach ($line in Get-Content -LiteralPath $Path) {
        $trimmed = $line.Trim()
        if (-not $trimmed -or $trimmed.StartsWith("#")) {
            continue
        }
        $parts = $trimmed -split "=", 2
        if ($parts.Count -ne 2) {
            continue
        }
        $key = $parts[0].Trim()
        $value = $parts[1].Trim().Trim('"').Trim("'")
        if ($key -eq "QDRANT_COLLECTION") {
            continue
        }
        [Environment]::SetEnvironmentVariable($key, $value, "Process")
    }
}

$repoRoot = Split-Path -Parent $PSScriptRoot
$resolvedEnvFile = (Resolve-Path -LiteralPath $EnvFile).Path
$python = Join-Path $repoRoot ".venv\Scripts\python.exe"
if (-not (Test-Path -LiteralPath $python)) {
    throw "Project virtual-environment Python was not found: $python"
}
if ($CollectionPrefix -notmatch "^[A-Za-z0-9_-]+$") {
    throw "CollectionPrefix may contain only letters, digits, underscores, and hyphens."
}

Import-ExternalEnvironment -Path $resolvedEnvFile
$runId = Get-Date -Format "yyyyMMddHHmmssfff"
$env:QDRANT_COLLECTION = "$CollectionPrefix-$runId"
$env:AGENT_MINI_DATA_DIR = "tmp/real-services/$runId/data"
$env:AGENT_MINI_LOG_DIR = "tmp/real-services/$runId/logs"
if ($RerankerProvider) {
    if ($RerankerProvider -notin @("none", "llm")) {
        throw "RerankerProvider must be none or llm."
    }
    $env:AGENT_MINI_RERANKER_PROVIDER = $RerankerProvider
}

$exitCode = 0
Push-Location $repoRoot
try {
    & $python "scripts/verify_real_services.py" --settings $Settings --skip-llm
    $exitCode = $LASTEXITCODE
    if ($exitCode -eq 0 -and $VerifyReranker) {
        & $python "scripts/verify_real_reranker.py" --settings $Settings
        $exitCode = $LASTEXITCODE
    }
    if ($exitCode -eq 0 -and -not $SkipIngestQuery) {
        & $python "scripts/verify_real_ingest_query.py" --settings $Settings --collection "agent-mini-real-validation"
        $exitCode = $LASTEXITCODE
    }
    if ($exitCode -eq 0 -and -not $SkipIngestQuery) {
        & $python "scripts/verify_real_pdf_ingest_query.py" --settings $Settings --collection "agent-mini-real-validation"
        $exitCode = $LASTEXITCODE
    }
    if ($exitCode -eq 0 -and -not $SkipIngestQuery -and $FixtureSourceDir) {
        $fixtureArgs = @(
            "scripts/verify_fixture_pdf_baseline.py",
            "--settings", $Settings,
            "--collection", "agent-mini-real-validation",
            "--source-dir", $FixtureSourceDir
        )
        foreach ($query in $FixtureQuery) {
            $fixtureArgs += "--query", $query
        }
        foreach ($caseIndex in $FixtureCaseIndex) {
            $fixtureArgs += "--case-index", $caseIndex
        }
        & $python @fixtureArgs
        $exitCode = $LASTEXITCODE
    }
}
finally {
    Pop-Location
}

exit $exitCode