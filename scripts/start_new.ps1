$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
$frontendPath = Join-Path $projectRoot 'frontend'

Push-Location $frontendPath
try {
    if (-not (Test-Path (Join-Path $frontendPath 'node_modules'))) {
        & npm.cmd ci
        if ($LASTEXITCODE -ne 0) { throw '安装新版前端依赖失败。' }
    }
    & npm.cmd run build
    if ($LASTEXITCODE -ne 0) { throw '构建新版前端失败。' }
}
finally {
    Pop-Location
}

Push-Location $projectRoot
try {
    & .\.venv\Scripts\python.exe -Xutf8 api_app.py
    if ($LASTEXITCODE -ne 0) { throw '新版服务已退出。请检查上方错误信息和端口占用情况。' }
}
finally {
    Pop-Location
}
