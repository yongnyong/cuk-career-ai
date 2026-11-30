param(
    [ValidateRange(1, 65535)]
    [int]$Port = 8000,
    [ValidateSet('auto', 'qwen', 'gemini', 'keyword')]
    [string]$EmbeddingProvider = 'auto',
    [switch]$Reload
)

$ErrorActionPreference = 'Stop'
$repoRoot = Split-Path -Parent $PSScriptRoot
$apiRoot = Join-Path $repoRoot 'api'
$pythonPath = Join-Path $apiRoot '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $pythonPath)) {
    throw 'Create api/.venv and install api/requirements-dev.txt first. See docs/LOCAL_DEVELOPMENT.md.'
}

# Read only model settings, never a remote DATABASE_URL, and never print keys.
$modelEnvPath = Join-Path $apiRoot '.env'
if (Test-Path -LiteralPath $modelEnvPath) {
    foreach ($line in Get-Content -LiteralPath $modelEnvPath) {
        if ($line -match '^\s*(GEMINI_API_KEY|GEMINI_MODEL)\s*=\s*(.*)$') {
            if (-not [Environment]::GetEnvironmentVariable($matches[1], 'Process')) {
                [Environment]::SetEnvironmentVariable($matches[1], $matches[2].Trim().Trim('"').Trim("'"), 'Process')
            }
        }
    }
}
if ($EmbeddingProvider -eq 'auto') {
    if ($env:CAREER_EMBEDDING_PROVIDER) { $EmbeddingProvider = $env:CAREER_EMBEDDING_PROVIDER }
    elseif (Test-Path -LiteralPath (Join-Path $apiRoot 'qwen-vectors.db')) { $EmbeddingProvider = 'qwen' }
    else { $EmbeddingProvider = 'keyword' }
}
$env:CAREER_EMBEDDING_PROVIDER = $EmbeddingProvider

# Pin this process to the local database even if the parent shell has DATABASE_URL.
$databasePath = (Join-Path $apiRoot 'dev.db').Replace('\', '/')
$env:DATABASE_URL = 'sqlite:///' + $databasePath
$careerDatabasePath = (Join-Path $apiRoot 'career.db').Replace('\', '/')
$env:CAREER_DATABASE_URL = 'sqlite:///' + $careerDatabasePath
$env:COOKIE_SECURE = '0'
$env:PYTHONUTF8 = '1'
$env:CAREER_LOCAL_AI = '1'
if (-not $env:CAREER_AI_PROVIDER) { $env:CAREER_AI_PROVIDER = 'codex' }

Push-Location $apiRoot
try {
    $serverArgs = @('-m', 'uvicorn', 'app.main:app', '--host', '127.0.0.1', '--port', "$Port")
    if ($Reload) { $serverArgs += '--reload' }
    & $pythonPath @serverArgs
    if ($LASTEXITCODE -ne 0) { throw "API exited with code $LASTEXITCODE." }
}
finally {
    Pop-Location
}
