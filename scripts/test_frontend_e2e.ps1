param(
    [string]$BrowserPath = ''
)

$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
$frontendPath = Join-Path $projectRoot 'frontend'

if (-not $BrowserPath) {
    $browserCandidates = @(
        (Join-Path $env:ProgramFiles 'Google\Chrome\Application\chrome.exe'),
        (Join-Path ${env:ProgramFiles(x86)} 'Google\Chrome\Application\chrome.exe'),
        (Join-Path $env:ProgramFiles 'Microsoft\Edge\Application\msedge.exe')
    )
    $BrowserPath = $browserCandidates | Where-Object { Test-Path -LiteralPath $_ } | Select-Object -First 1
}

if (-not $BrowserPath -or -not (Test-Path -LiteralPath $BrowserPath)) {
    throw '找不到 Chromium 或 Chrome。请使用 -BrowserPath 指定浏览器可执行文件。'
}

$portListener = [System.Net.Sockets.TcpListener]::new([System.Net.IPAddress]::Loopback, 0)
$portListener.Start()
$port = $portListener.LocalEndpoint.Port
$portListener.Stop()

$profileToken = [guid]::NewGuid()
$profileName = "kotaemon-playwright-$profileToken"
$profilePath = Join-Path $env:TEMP $profileName
$originalEndpoint = $env:PLAYWRIGHT_CHROMIUM_CDP_ENDPOINT
$browserProcess = $null
$locationPushed = $false
$testExitCode = 1

try {
    $browserArguments = @(
        '--headless=new',
        '--no-sandbox',
        '--disable-gpu',
        '--disable-dev-shm-usage',
        '--disable-extensions',
        '--no-first-run',
        "--user-data-dir=$profilePath",
        "--remote-debugging-port=$port",
        'about:blank'
    )
    $browserProcess = Start-Process `
        -FilePath $BrowserPath `
        -ArgumentList $browserArguments `
        -WindowStyle Hidden `
        -PassThru

    $webSocketEndpoint = $null
    for ($attempt = 0; $attempt -lt 30; $attempt++) {
        try {
            $browserInfo = Invoke-RestMethod -Uri "http://127.0.0.1:$port/json/version" -TimeoutSec 1
            $webSocketEndpoint = $browserInfo.webSocketDebuggerUrl
            if ($webSocketEndpoint) { break }
        }
        catch {
            Start-Sleep -Milliseconds 500
        }
    }

    if (-not $webSocketEndpoint) {
        throw '浏览器没有在限定时间内开放 Playwright 调试接口。'
    }

    $env:PLAYWRIGHT_CHROMIUM_CDP_ENDPOINT = $webSocketEndpoint
    Push-Location $frontendPath
    $locationPushed = $true
    & npm.cmd run test:e2e
    $testExitCode = $LASTEXITCODE
}
finally {
    if ($locationPushed) {
        Pop-Location
    }

    if ($null -eq $originalEndpoint) {
        Remove-Item Env:PLAYWRIGHT_CHROMIUM_CDP_ENDPOINT -ErrorAction SilentlyContinue
    }
    else {
        $env:PLAYWRIGHT_CHROMIUM_CDP_ENDPOINT = $originalEndpoint
    }

    if ($browserProcess -and (Get-Process -Id $browserProcess.Id -ErrorAction SilentlyContinue)) {
        Stop-Process -Id $browserProcess.Id -Force -ErrorAction SilentlyContinue
    }

    $resolvedTemp = [System.IO.Path]::GetFullPath($env:TEMP).TrimEnd('\') + '\'
    $resolvedProfile = [System.IO.Path]::GetFullPath($profilePath)
    if ($resolvedProfile.StartsWith($resolvedTemp, [System.StringComparison]::OrdinalIgnoreCase)) {
        Remove-Item -LiteralPath $resolvedProfile -Recurse -Force -ErrorAction SilentlyContinue
    }
}

exit $testExitCode
