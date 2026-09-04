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

    $allowedKeys = @(
        "AGENT_MINI_DATA_DIR", "AGENT_MINI_EMBEDDING_PROVIDER", "AGENT_MINI_ENABLE_LLM_ANSWER",
        "AGENT_MINI_ENABLE_VISION", "AGENT_MINI_IMAGE_CAPTION_MAX_CHARS",
        "AGENT_MINI_INCLUDE_IMAGE_CAPTIONS_IN_RETRIEVAL", "AGENT_MINI_LLM_PROVIDER",
        "AGENT_MINI_LOG_DIR", "AGENT_MINI_PDF_PARSER", "AGENT_MINI_RERANKER_COOLDOWN_SECONDS",
        "AGENT_MINI_RERANKER_FAILURE_THRESHOLD", "AGENT_MINI_RERANKER_MAX_LENGTH",
        "AGENT_MINI_RERANKER_FUSION_RANK_WEIGHT", "AGENT_MINI_RERANKER_MODEL",
        "AGENT_MINI_RERANKER_PROVIDER",
        "AGENT_MINI_RERANKER_TIMEOUT_SECONDS", "AGENT_MINI_RERANKER_TOP_M",
        "AGENT_MINI_SETTINGS", "AGENT_MINI_SPARSE_STORE_PROVIDER",
        "AGENT_MINI_VECTOR_STORE_PROVIDER", "AGENT_MINI_VISION_PROVIDER", "EMBED_API_KEY",
        "EMBED_BASE_URL", "EMBED_BATCH_SIZE", "EMBED_MODEL_NAME", "EMBED_MODEL_TYPE",
        "EMBED_TIMEOUT", "EMBEDDING_DIMENSION", "LLM_API_KEY", "LLM_BASE_URL",
        "LLM_MODEL_ID", "LLM_PROVIDER", "LLM_TIMEOUT", "QDRANT_API_KEY",
        "QDRANT_COLLECTION", "QDRANT_DISTANCE", "QDRANT_TIMEOUT", "QDRANT_URL",
        "QDRANT_VECTOR_SIZE", "VISION_API_KEY", "VISION_BASE_URL", "VISION_MAX_IMAGE_BYTES",
        "VISION_MAX_IMAGES_PER_PDF", "VISION_MIN_HEIGHT", "VISION_MIN_WIDTH", "VISION_MODEL_ID",
        "VISION_TIMEOUT"
    )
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
        if ($key -notin $allowedKeys) {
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
