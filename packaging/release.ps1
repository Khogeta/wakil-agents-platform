param(
    [string]$Version = "",
    [string]$NotesFile = "",
    [string]$Notes = "",
    [switch]$SkipBuild,
    [switch]$SkipGitChecks,
    [switch]$SkipTagPush,
    [switch]$Draft
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Push-Location $Root
try {
    $Python = Join-Path $Root ".venv\Scripts\python.exe"
    if (-not (Test-Path $Python)) {
        throw "Python environment not found at .venv."
    }

    $PyVersion = (& $Python -c "from backend.app.version import APP_VERSION; print(APP_VERSION)").Trim()
    if (-not $Version) { $Version = $PyVersion }
    if ($Version -ne $PyVersion) {
        throw "Requested version $Version does not match backend/app/version.py ($PyVersion). Update the version file first."
    }
    $Repo = (& $Python -c "from backend.app.version import GITHUB_REPO; print(GITHUB_REPO)").Trim()
    $Tag = "v$Version"

    if (-not $SkipGitChecks) {
        $Status = git status --porcelain
        if ($Status) {
            throw "Working tree is not clean. Commit or stash changes before releasing:`n$Status"
        }
        $Branch = (git rev-parse --abbrev-ref HEAD).Trim()
        if ($Branch -ne "main") {
            throw "Release must be created from the main branch (current: $Branch)."
        }
    }

    if (-not $SkipBuild) {
        Write-Host "Building frontend and Wakil.exe..." -ForegroundColor Cyan
        & powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $Root "packaging\build_exe.ps1")
        if ($LASTEXITCODE -ne 0) { throw "EXE build failed." }
    }

    $Exe = Join-Path $Root "release\Wakil.exe"
    if (-not (Test-Path $Exe)) { throw "release\Wakil.exe is missing." }

    Write-Host "Running isolated smoke test..." -ForegroundColor Cyan
    $SmokeDir = Join-Path $env:TEMP ("wakil-release-smoke-" + [guid]::NewGuid().ToString("N"))
    New-Item -ItemType Directory -Path $SmokeDir | Out-Null
    try {
        $PreviousDataDir = $env:WAKIL_DATA_DIR
        $env:WAKIL_DATA_DIR = $SmokeDir
        $SmokeOut = Join-Path $SmokeDir "out.log"
        $SmokeErr = Join-Path $SmokeDir "err.log"
        $Smoke = Start-Process -FilePath $Exe -ArgumentList "--smoke-test", "--port", "8796" -PassThru -Wait -NoNewWindow -RedirectStandardOutput $SmokeOut -RedirectStandardError $SmokeErr
        if ($Smoke.ExitCode -ne 0) {
            Get-Content $SmokeErr -Encoding UTF8 -ErrorAction SilentlyContinue | Select-Object -Last 20
            throw "Smoke test failed with exit code $($Smoke.ExitCode)."
        }
    }
    finally {
        if ($null -eq $PreviousDataDir) { Remove-Item Env:\WAKIL_DATA_DIR -ErrorAction SilentlyContinue } else { $env:WAKIL_DATA_DIR = $PreviousDataDir }
        Remove-Item -Recurse -Force $SmokeDir -ErrorAction SilentlyContinue
    }
    Write-Host "Smoke test passed." -ForegroundColor Green

    Write-Host "Auditing release for secrets and bundled user data..." -ForegroundColor Cyan
    & $Python (Join-Path $Root "packaging\audit_release.py") --exe $Exe
    if ($LASTEXITCODE -ne 0) { throw "Release security audit failed." }

    $Hash = (Get-FileHash -Path $Exe -Algorithm SHA256).Hash.ToLowerInvariant()
    $ChecksumFile = Join-Path $Root "release\Wakil.exe.sha256"
    [System.IO.File]::WriteAllText($ChecksumFile, "$Hash  Wakil.exe`n", [System.Text.UTF8Encoding]::new($false))

    $ReleaseNotesPath = Join-Path $Root "release\RELEASE_NOTES-$Tag.md"
    if ($NotesFile) {
        if (-not (Test-Path $NotesFile)) { throw "Notes file not found: $NotesFile" }
        Copy-Item -Force $NotesFile $ReleaseNotesPath
    }
    else {
        $Header = if ($Notes) { $Notes.Trim() } else {
@'
## وكيل __VERSION__

- نسخة Windows المحمولة `Wakil.exe` — لا تحتاج إلى تثبيت Python أو Node.js.
- المتطلبات: Windows 10/11 (64-bit) مع Microsoft Edge WebView2 Runtime (مثبت افتراضياً على Windows 11).
- كل البيانات (المحادثات، الإعدادات، قواعد البيانات، والمفاتيح التي تدخلها) تبقى محلية في `%LOCALAPPDATA%\Wakil\data` ولا تُرسل في ملف التطبيق.
- التحديثات: افتح «الإعدادات» ← «تحديثات التطبيق» ← «التحقق من التحديثات»؛ ينزّل التطبيق النسخة الجديدة ويتحقق من بصمة SHA-256 ثم يستبدل نفسه ويعيد التشغيل.
'@
        }
        $Header = $Header.Replace("__VERSION__", $Tag)
        $Body = $Header + "`n`n### بصمة الملف`n- Wakil.exe SHA-256: " + $Hash + "`n- ملف التحقق: Wakil.exe.sha256`n"
        [System.IO.File]::WriteAllText($ReleaseNotesPath, $Body, [System.Text.UTF8Encoding]::new($false))
    }

    $ExistingTag = git tag -l $Tag
    if (-not $ExistingTag) {
        git tag -a $Tag -m "Wakil $Tag"
        if ($LASTEXITCODE -ne 0) { throw "Failed to create git tag $Tag." }
    }
    if (-not $SkipTagPush) {
        git push origin $Tag
        if ($LASTEXITCODE -ne 0) { throw "Failed to push tag $Tag." }
    }

    Write-Host "Publishing GitHub release $Tag..." -ForegroundColor Cyan
    $ReleaseArgs = @(
        "release", "create", $Tag,
        "--repo", $Repo,
        "--title", "وكيل $Tag",
        "--notes-file", $ReleaseNotesPath
    )
    if ($Draft) { $ReleaseArgs += "--draft" } else { $ReleaseArgs += "--latest" }
    if ($SkipTagPush) { $ReleaseArgs += "--target"; $ReleaseArgs += "main" }
    $ReleaseArgs += $Exe
    $ReleaseArgs += $ChecksumFile
    & gh @ReleaseArgs
    if ($LASTEXITCODE -ne 0) { throw "GitHub release failed." }

    Write-Host ""
    Write-Host "Released Wakil $Tag" -ForegroundColor Green
    Write-Host "EXE: $Exe"
    Write-Host "SHA256: $Hash"
    Write-Host "Release: https://github.com/$Repo/releases/tag/$Tag"
}
finally {
    Pop-Location
}
