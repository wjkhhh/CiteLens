# 功能：一键启动 agent-mini FastAPI Web 工作台与 Vue 3 前端服务，支持开发联调与单进程生产/公网只读演示模式。
param(
    [ValidateSet("dev", "prod")]
    [string]$Mode = "dev",
    [string]$Settings = "",
    [string]$EnvFile = "",
    [string]$HostAddress = "127.0.0.1",
    [int]$Port = 8000,
    [switch]$DemoReadOnly,
    [switch]$SeedDemo
)

$ErrorActionPreference = "Stop"

$repoRoot = Split-Path -Parent $PSScriptRoot
$venvPython = Join-Path $repoRoot ".venv\Scripts\python.exe"
$python = if (Test-Path $venvPython) { $venvPython } else { "python" }
$env:PYTHONPATH = Join-Path $repoRoot "src"

if ($DemoReadOnly) {
    $env:AGENT_MINI_DEMO_READONLY = "true"
}

if ($SeedDemo) {
    Write-Host "==> 正在生成并摄取多页演示 PDF 与离线 Golden 测试集..." -ForegroundColor Cyan
    $seedArgs = @("scripts/seed_demo_docs.py")
    if ($Settings) { $seedArgs += @("--settings", $Settings) }
    if ($EnvFile) { $seedArgs += @("--env-file", $EnvFile) }
    & $python @seedArgs
    if ($LASTEXITCODE -ne 0) {
        throw "seed_demo_docs.py 执行失败 (exit=$LASTEXITCODE)"
    }
}

$apiArgs = @(
    "scripts/start_web_api.py",
    "--host", $HostAddress,
    "--port", "$Port"
)
if ($Settings) { $apiArgs += @("--settings", $Settings) }
if ($EnvFile) { $apiArgs += @("--env-file", $EnvFile) }
if ($DemoReadOnly) { $apiArgs += "--demo-readonly" }

if ($Mode -eq "prod") {
    $distIndex = Join-Path $repoRoot "frontend\dist\index.html"
    if (-not (Test-Path $distIndex)) {
        Write-Host "==> 未检测到 frontend/dist，正在构建 Vue 3 生产包..." -ForegroundColor Cyan
        Push-Location (Join-Path $repoRoot "frontend")
        try {
            npm run build
            if ($LASTEXITCODE -ne 0) { throw "前端构建失败" }
        } finally {
            Pop-Location
        }
    }
    Write-Host "==> 单进程生产模式启动：http://${HostAddress}:${Port}" -ForegroundColor Green
    if ($DemoReadOnly) {
        Write-Host "    [只读演示模式已开启: AGENT_MINI_DEMO_READONLY=true]" -ForegroundColor Yellow
    }
    & $python @apiArgs
    exit $LASTEXITCODE
}

Write-Host "==> 开发联调模式启动：" -ForegroundColor Green
Write-Host "    FastAPI 后端: http://${HostAddress}:${Port}" -ForegroundColor Cyan
Write-Host "    Vue 3 前端:   http://127.0.0.1:5173" -ForegroundColor Cyan
if ($DemoReadOnly) {
    Write-Host "    [只读演示模式已开启: AGENT_MINI_DEMO_READONLY=true]" -ForegroundColor Yellow
}

$backendProc = Start-Process -FilePath $python -ArgumentList ($apiArgs + @("--reload")) -WorkingDirectory $repoRoot -PassThru -NoNewWindow
try {
    Push-Location (Join-Path $repoRoot "frontend")
    try {
        npm run dev
    } finally {
        Pop-Location
    }
} finally {
    if ($backendProc -and -not $backendProc.HasExited) {
        Write-Host "==> 正在停止 FastAPI 后端进程..." -ForegroundColor Yellow
        Stop-Process -Id $backendProc.Id -Force -ErrorAction SilentlyContinue
    }
}
