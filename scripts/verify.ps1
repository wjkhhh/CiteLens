# 功能：提供项目一键验证入口，按阶段运行依赖安装、lint、test、build 和 e2e。
param(
    [switch]$SkipInstall,
    [switch]$SkipE2E
)

$ErrorActionPreference = "Stop"

# 禁止可选第三方依赖绕过项目白名单自动读取仓库 .env，避免测试输出泄露凭据。
$env:DEEPEVAL_DISABLE_DOTENV = "1"
$env:PYTHON_DOTENV_DISABLED = "1"

function Write-Section {
    param([string]$Name)
    Write-Host ""
    Write-Host "==> $Name" -ForegroundColor Cyan
}

function Write-Skip {
    param([string]$Message)
    Write-Host "SKIP: $Message" -ForegroundColor Yellow
}

function Invoke-Step {
    param(
        [string]$Name,
        [scriptblock]$Command
    )

    Write-Section $Name
    & $Command
    Write-Host "PASS: $Name" -ForegroundColor Green
}

function Test-CommandExists {
    param([string]$Command)
    return [bool](Get-Command $Command -ErrorAction SilentlyContinue)
}

function Test-PythonExecutable {
    param([string]$PythonPath)

    try {
        & $PythonPath --version *> $null
        return $LASTEXITCODE -eq 0
    } catch {
        return $false
    }
}

function Resolve-Python {
    $venvPython = Join-Path (Get-Location) ".venv\Scripts\python.exe"

    if (Test-Path $venvPython) {
        if (Test-PythonExecutable $venvPython) {
            return $venvPython
        }
        Write-Skip ".venv Python exists but is not runnable; falling back to system python."
    }

    if (Test-CommandExists "python") {
        if (Test-PythonExecutable "python") {
            return "python"
        }
    }

    throw "No runnable Python interpreter found."
}

function Test-PythonModule {
    param([string]$ModuleName)

    & $script:Python -c "import importlib.util, sys; sys.exit(0 if importlib.util.find_spec('$ModuleName') else 1)" *> $null
    return $LASTEXITCODE -eq 0
}

function Invoke-PythonModule {
    param(
        [string]$ModuleName,
        [string[]]$Arguments = @()
    )

    & $script:Python -m $ModuleName @Arguments
    if ($LASTEXITCODE -ne 0) {
        throw "python -m $ModuleName failed with exit code $LASTEXITCODE"
    }
}

function Invoke-NpmScriptIfExists {
    param([string]$ScriptName)

    if (-not (Test-Path "package.json")) {
        Write-Skip "package.json not found; npm script '$ScriptName' unavailable."
        return
    }

    if (-not (Test-CommandExists "node")) {
        Write-Skip "node not found; npm script '$ScriptName' unavailable."
        return
    }

    $package = Get-Content "package.json" -Raw | ConvertFrom-Json
    $scripts = $package.scripts

    if ($null -eq $scripts -or $null -eq $scripts.$ScriptName) {
        Write-Skip "npm script '$ScriptName' not configured."
        return
    }

    if (Test-CommandExists "pnpm") {
        pnpm run $ScriptName
        return
    }

    if (Test-CommandExists "npm") {
        npm run $ScriptName
        return
    }

    Write-Skip "pnpm/npm not found; npm script '$ScriptName' unavailable."
}

$script:Python = Resolve-Python
$srcPath = Join-Path (Get-Location) "src"
if (Test-Path $srcPath) {
    if ($env:PYTHONPATH) {
        $env:PYTHONPATH = "$srcPath$([IO.Path]::PathSeparator)$env:PYTHONPATH"
    } else {
        $env:PYTHONPATH = $srcPath
    }
}

# 默认验证必须与宿主机已有的真实服务配置隔离；仅清理当前 PowerShell 进程，
# 不修改用户/系统环境。真实服务验证由显式 opt-in 脚本负责。
$externalEnvKeys = & $script:Python -c "from agent_mini.external_config import ALLOWED_EXTERNAL_ENV_KEYS; print('\n'.join(sorted(ALLOWED_EXTERNAL_ENV_KEYS)))"
if ($LASTEXITCODE -ne 0) {
    throw "Failed to resolve the external environment allowlist."
}
foreach ($externalEnvKey in $externalEnvKeys) {
    if ($externalEnvKey) {
        [Environment]::SetEnvironmentVariable($externalEnvKey, $null, "Process")
    }
}

Write-Section "Environment"
Write-Host "Working directory: $(Get-Location)"
Write-Host "PowerShell: $($PSVersionTable.PSVersion)"
& $script:Python --version

if (-not $SkipInstall) {
    Invoke-Step "Install dependencies" {
        if (Test-Path "requirements.txt") {
            Invoke-PythonModule "pip" @("install", "-r", "requirements.txt")
        } elseif (Test-Path "pyproject.toml") {
            Write-Skip "pyproject.toml found; dependency installation is not automatic without a lockfile."
        } elseif (Test-Path "pnpm-lock.yaml") {
            if (Test-CommandExists "pnpm") {
                pnpm install --frozen-lockfile
            } else {
                Write-Skip "pnpm-lock.yaml found but pnpm is not installed."
            }
        } elseif (Test-Path "package-lock.json") {
            if (Test-CommandExists "npm") {
                npm ci
            } else {
                Write-Skip "package-lock.json found but npm is not installed."
            }
        } elseif (Test-Path "yarn.lock") {
            if (Test-CommandExists "yarn") {
                yarn install --frozen-lockfile
            } else {
                Write-Skip "yarn.lock found but yarn is not installed."
            }
        } else {
            Write-Skip "No known dependency lockfile found."
        }
    }
} else {
    Write-Skip "Dependency installation skipped by -SkipInstall."
}

Invoke-Step "Lint" {
    if (Test-Path "pyproject.toml") {
        if (Test-PythonModule "ruff") {
            Invoke-PythonModule "ruff" @("check", ".")
            Invoke-PythonModule "ruff" @("format", "--check", ".")
        } else {
            Write-Skip "ruff not installed; Python lint unavailable."
        }
    } else {
        Invoke-NpmScriptIfExists "lint"
    }
}

Invoke-Step "Test" {
    if (Test-Path "tests") {
        if (Test-PythonModule "pytest") {
            Invoke-PythonModule "pytest"
        } else {
            Write-Skip "pytest not installed; using unittest discovery."
            Invoke-PythonModule "unittest" @("discover", "-s", "tests", "-p", "test*.py")
        }
    } elseif (Test-Path "package.json") {
        Invoke-NpmScriptIfExists "test"
    } else {
        Write-Skip "No tests directory or known test command found."
    }
}

Invoke-Step "Build" {
    if (Test-Path "pyproject.toml") {
        if (Test-PythonModule "build") {
            Invoke-PythonModule "build" @("--no-isolation")
        } else {
            Write-Skip "python build module not installed; build unavailable."
        }
    } else {
        Invoke-NpmScriptIfExists "build"
    }
}

if (-not $SkipE2E) {
    Invoke-Step "E2E" {
        if (Test-Path "tests\e2e") {
            if (Test-PythonModule "pytest") {
                Invoke-PythonModule "pytest" @("tests/e2e")
            } else {
                Invoke-PythonModule "unittest" @("discover", "-s", "tests/e2e", "-p", "test*.py")
            }
        } else {
            Invoke-NpmScriptIfExists "e2e"
        }
    }
} else {
    Write-Skip "E2E skipped by -SkipE2E."
}

Write-Section "Summary"
Write-Host "Verification completed." -ForegroundColor Green

