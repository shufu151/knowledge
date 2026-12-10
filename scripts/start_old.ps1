$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
Push-Location $projectRoot
try {
    $env:PYTHONPATH = "$projectRoot\libs\ktem;$projectRoot\libs\kotaemon;$projectRoot"
    & .\.venv\Scripts\python.exe -Xutf8 app.py
    if ($LASTEXITCODE -ne 0) { throw '旧版 Gradio 服务退出时发生错误。' }
}
finally {
    Pop-Location
}
