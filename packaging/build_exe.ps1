param(
    [switch]$SkipFrontendBuild,
    [switch]$SkipDependencyCheck
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Push-Location $Root
try {
    $Python = Join-Path $Root ".venv\Scripts\python.exe"
    if (-not (Test-Path $Python)) {
        throw "Python environment not found at .venv. Set it up first (see README)."
    }

    if (-not $SkipDependencyCheck) {
        & $Python -c "import PyInstaller, webview" 2>$null
        if ($LASTEXITCODE -ne 0) {
            Write-Host "Installing desktop build dependencies..." -ForegroundColor Cyan
            & $Python -m pip install -r (Join-Path $Root "packaging\requirements-build.txt")
            if ($LASTEXITCODE -ne 0) { throw "Failed to install desktop build dependencies." }
        }
    }

    if (-not $SkipFrontendBuild) {
        Push-Location (Join-Path $Root "frontend")
        try {
            if (-not (Test-Path (Join-Path $Root "frontend\node_modules"))) {
                Write-Host "Installing frontend dependencies..." -ForegroundColor Cyan
                npm ci
                if ($LASTEXITCODE -ne 0) { throw "Failed to install frontend dependencies." }
            }
            Write-Host "Building frontend..." -ForegroundColor Cyan
            npm run build
            if ($LASTEXITCODE -ne 0) { throw "Frontend build failed." }
        }
        finally {
            Pop-Location
        }
    }

    $Dist = Join-Path $Root "frontend\dist\index.html"
    if (-not (Test-Path $Dist)) {
        throw "frontend\dist\index.html is missing. Build the frontend first with npm run build."
    }

    $ReleaseDir = Join-Path $Root "release"
    $WorkDir = Join-Path $Root "build\pyinstaller"
    New-Item -ItemType Directory -Force -Path $ReleaseDir | Out-Null
    New-Item -ItemType Directory -Force -Path $WorkDir | Out-Null
    $Exe = Join-Path $ReleaseDir "Wakil.exe"

    if (Test-Path $Exe) {
        $Running = Get-Process -Name Wakil -ErrorAction SilentlyContinue | Where-Object { $_.Path -eq $Exe }
        foreach ($Process in $Running) {
            try { [void]$Process.CloseMainWindow() } catch { }
        }
        if ($Running) {
            Write-Host "Waiting for running Wakil.exe to close..." -ForegroundColor Yellow
            Start-Sleep -Seconds 3
            $Remaining = Get-Process -Name Wakil -ErrorAction SilentlyContinue | Where-Object { $_.Path -eq $Exe }
            foreach ($Process in $Remaining) {
                try { Stop-Process -Id $Process.Id -Force -ErrorAction SilentlyContinue } catch { }
            }
            Start-Sleep -Milliseconds 500
        }
    }

    Write-Host "Packaging Wakil.exe with PyInstaller..." -ForegroundColor Cyan
    & $Python -m PyInstaller `
        --noconfirm `
        --clean `
        --distpath $ReleaseDir `
        --workpath $WorkDir `
        (Join-Path $Root "packaging\wakil.spec")
    if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed to build Wakil.exe." }

    if (-not (Test-Path $Exe)) { throw "PyInstaller did not produce release\Wakil.exe." }

    $Info = Get-Item $Exe
    Write-Host ""
    Write-Host "Built: $($Info.FullName)" -ForegroundColor Green
    Write-Host ("Size: {0:N1} MB" -f ($Info.Length / 1MB)) -ForegroundColor Green
    Write-Host "Smoke test: .\release\Wakil.exe --smoke-test" -ForegroundColor DarkGray
}
finally {
    Pop-Location
}
