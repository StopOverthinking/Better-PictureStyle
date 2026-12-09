<#
.SYNOPSIS
    canon-pf3-studio 새 PC 초기 설정 스크립트 (Windows PowerShell 5.1 / PowerShell 7 호환)

.DESCRIPTION
    1) 기본 동봉 기준 사진: template\<ID>.CR3 -> template\<ID>_AdobeStandard.CR3 복사 + SHA-256 검증
    2) GitHub Release 에셋(기준 사진의 <ID>_AdobeStandard.tif) 다운로드 + SHA-256 검증 (gh CLI 사용)
    3) template\_work\.venv, studio\.venv 가상환경 생성 + requirements 설치 (uv 우선, 없으면 venv + pip)
    4) 로컬 Canon 소프트웨어(Picture Style Editor · DPP4 · EOS Utility) 설치 위치와 EdsCFParse.dll 확인
    5) template\ 의 입력(기준 사진 · 추가 RAW · Adobe Standard 기준본 · 기준 Hald) 준비 상태 요약

    1) 2) 의 기준 크기/해시는 저장소 루트의 release_assets_sha256.json 을 따른다.
    저장소의 추적 파일은 수정하지 않는다.

.PARAMETER Repo
    Release 를 내려받을 GitHub 저장소 (owner/name). 기본값: release_assets_sha256.json 의 repo

.PARAMETER Tag
    Release 태그. 기본값: release_assets_sha256.json 의 release_tag

.PARAMETER SkipAssets
    Release 에셋(TIFF) 다운로드를 건너뛴다.

.PARAMETER SkipVenv
    가상환경 생성/패키지 설치를 건너뛴다.

.PARAMETER TrackBOnly
    Track B(template\_work\.venv)만 준비하고 studio\.venv 는 건너뛴다.

.PARAMETER Force
    해시가 일치하는 기존 파일도 다시 복사/다운로드하고, 기존 가상환경을 지우고 다시 만든다.

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File .\setup.ps1

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File .\setup.ps1 -TrackBOnly -SkipAssets
#>
[CmdletBinding()]
param(
    [string]$Repo,
    [string]$Tag,
    [switch]$SkipAssets,
    [switch]$SkipVenv,
    [switch]$TrackBOnly,
    [switch]$Force
)

Set-StrictMode -Version 2.0
$ErrorActionPreference = 'Stop'

$Root = $PSScriptRoot
if (-not $Root) { $Root = Split-Path -Parent $MyInvocation.MyCommand.Path }
$ManifestPath = Join-Path $Root 'release_assets_sha256.json'

$script:Failures = New-Object System.Collections.ArrayList
$script:Warnings = New-Object System.Collections.ArrayList

# ------------------------------------------------------------------ helpers
function Write-Step([string]$Text) { Write-Host ''; Write-Host "=== $Text ===" -ForegroundColor Cyan }
function Write-Ok([string]$Text) { Write-Host "  [OK]   $Text" -ForegroundColor Green }
function Write-Skip([string]$Text) { Write-Host "  [SKIP] $Text" -ForegroundColor DarkGray }
function Write-Info([string]$Text) { Write-Host "  [INFO] $Text" }
function Write-Todo([string]$Text) { Write-Host "  [TODO] $Text" -ForegroundColor Yellow }
function Add-Warn([string]$Text) {
    [void]$script:Warnings.Add($Text)
    Write-Host "  [WARN] $Text" -ForegroundColor Yellow
}
function Add-Fail([string]$Text) {
    [void]$script:Failures.Add($Text)
    Write-Host "  [FAIL] $Text" -ForegroundColor Red
}

function Get-RepoPath([string]$RelPath) {
    return (Join-Path $Root ($RelPath -replace '/', '\'))
}

function Get-Sha256([string]$Path) {
    return (Get-FileHash -LiteralPath $Path -Algorithm SHA256).Hash.ToLowerInvariant()
}

# 파일이 기대 크기/해시와 일치하는지 확인
function Test-FileMatch([string]$Path, [long]$Size, [string]$Sha256) {
    if (-not (Test-Path -LiteralPath $Path -PathType Leaf)) { return $false }
    if ((Get-Item -LiteralPath $Path).Length -ne $Size) { return $false }
    return ((Get-Sha256 $Path) -eq $Sha256.ToLowerInvariant())
}

function Test-CommandExists([string]$Name) {
    return [bool](Get-Command $Name -ErrorAction SilentlyContinue)
}

# 네이티브 명령 실행 후 종료 코드 확인
function Invoke-Native([string]$Exe, [string[]]$Arguments) {
    Write-Host "  > $Exe $($Arguments -join ' ')" -ForegroundColor DarkGray
    # PS 5.1 에서 네이티브 명령의 stderr 출력(진행률 등)이 종료 오류로 바뀌지 않도록 함수 범위에서만 Continue
    $ErrorActionPreference = 'Continue'
    & $Exe @Arguments
    if ($LASTEXITCODE -ne 0) { throw "명령 실패 (exit $LASTEXITCODE): $Exe $($Arguments -join ' ')" }
}

# ------------------------------------------------------------------ manifest
$Manifest = $null
if (Test-Path -LiteralPath $ManifestPath -PathType Leaf) {
    $Manifest = [System.IO.File]::ReadAllText($ManifestPath, [System.Text.Encoding]::UTF8) | ConvertFrom-Json
    if (-not $Repo) { $Repo = [string]$Manifest.repo }
    if (-not $Tag) { $Tag = [string]$Manifest.release_tag }
}

Write-Host "canon-pf3-studio setup" -ForegroundColor Cyan
Write-Host "  저장소 루트 : $Root"
if ($Manifest) { Write-Host "  Release     : $Repo @ $Tag" }
Write-Host "  PowerShell  : $($PSVersionTable.PSVersion)"

# 기준 사진 <ID> 의 원본 RAW 경로 (release 에셋 이름 <ID>_AdobeStandard.tif 기준)
function Get-BaselineRawPath([string]$AssetName) {
    $id = $AssetName -replace '_AdobeStandard\.tif$', ''
    return (Get-RepoPath "template/$id.CR3")
}

# ------------------------------------------------------------------ 1. CR3 copies
Write-Step '1/5  기준 사진 Adobe Standard CR3 사본 생성'
if (-not $Manifest) {
    Add-Fail "release_assets_sha256.json 을 찾을 수 없습니다: $ManifestPath"
} else {
    foreach ($c in @($Manifest.cr3_copies)) {
        $src = Get-RepoPath $c.source_path
        $dst = Get-RepoPath $c.target_path
        $size = [long]$c.size_bytes
        $hash = [string]$c.sha256
        try {
            if (-not (Test-Path -LiteralPath $src -PathType Leaf)) {
                Write-Skip "$($c.source_path) 없음 (기준 사진을 사용하지 않는 구성)"
                continue
            }
            if (-not (Test-FileMatch $src $size $hash)) {
                Add-Fail "원본 CR3 해시가 기준과 다릅니다: $($c.source_path)"
                continue
            }
            if ((-not $Force) -and (Test-FileMatch $dst $size $hash)) {
                Write-Skip "$($c.target_path) (이미 존재, 해시 일치)"
                continue
            }
            Copy-Item -LiteralPath $src -Destination $dst -Force
            if (Test-FileMatch $dst $size $hash) {
                Write-Ok "$($c.source_path) -> $($c.target_path)"
            } else {
                Add-Fail "복사 후 해시 불일치: $($c.target_path)"
            }
        } catch {
            Add-Fail "$($c.target_path): $($_.Exception.Message)"
        }
    }
}

# ------------------------------------------------------------------ 2. release assets
Write-Step '2/5  Release 에셋(기준 사진 Adobe Standard TIFF) 다운로드'
if (-not $Manifest) {
    Write-Skip 'release_assets_sha256.json 없음'
} elseif ($SkipAssets) {
    Write-Skip '-SkipAssets 지정'
} else {
    $pending = @()
    foreach ($a in @($Manifest.assets)) {
        $dst = Get-RepoPath $a.target_path
        if (-not (Test-Path -LiteralPath (Get-BaselineRawPath ([string]$a.name)) -PathType Leaf)) {
            Write-Skip "$($a.target_path) (기준 RAW 없음)"
        } elseif ((-not $Force) -and (Test-FileMatch $dst ([long]$a.size_bytes) ([string]$a.sha256))) {
            Write-Skip "$($a.target_path) (이미 존재, 해시 일치)"
        } else {
            $pending += $a
        }
    }
    if ($pending.Count -gt 0) {
        if (-not (Test-CommandExists 'gh')) {
            Add-Fail "gh (GitHub CLI) 가 없습니다. 설치 후 'gh auth login' 하고 다시 실행하거나 -SkipAssets 로 건너뛰세요: winget install GitHub.cli"
        } else {
            $staging = Join-Path $Root '.setup_download'
            if (-not (Test-Path -LiteralPath $staging)) { New-Item -ItemType Directory -Path $staging | Out-Null }
            foreach ($a in $pending) {
                $name = [string]$a.name
                $dst = Get-RepoPath $a.target_path
                $tmp = Join-Path $staging $name
                try {
                    if (Test-Path -LiteralPath $tmp) { Remove-Item -LiteralPath $tmp -Force }
                    $sizeMiB = [math]::Round(([long]$a.size_bytes) / 1MB, 1)
                    Write-Info "$name 다운로드 중 ($sizeMiB MiB)"
                    Invoke-Native 'gh' @('release', 'download', $Tag, '--repo', $Repo, '--pattern', $name, '--dir', $staging, '--clobber')
                    if (-not (Test-FileMatch $tmp ([long]$a.size_bytes) ([string]$a.sha256))) {
                        Add-Fail "다운로드 파일 해시 불일치: $name (임시 파일 유지: $tmp)"
                        continue
                    }
                    Move-Item -LiteralPath $tmp -Destination $dst -Force
                    Write-Ok "$($a.target_path) (SHA-256 일치)"
                } catch {
                    Add-Fail "$name : $($_.Exception.Message)"
                }
            }
            if (@(Get-ChildItem -LiteralPath $staging -Force).Count -eq 0) {
                Remove-Item -LiteralPath $staging -Force
            }
        }
    }
}

# ------------------------------------------------------------------ 3. virtual environments
function Find-Python312 {
    $ErrorActionPreference = 'Continue'
    if (Test-CommandExists 'py') {
        $out = & py -3.12 -c 'import sys; print(sys.executable)' 2>$null
        if ($LASTEXITCODE -eq 0 -and $out) { return [string]($out | Select-Object -First 1) }
    }
    if (Test-CommandExists 'python') {
        $ver = & python -c 'import sys; print("%d.%d" % sys.version_info[:2])' 2>$null
        if ($LASTEXITCODE -eq 0 -and $ver -eq '3.12') { return (Get-Command python).Source }
        if ($LASTEXITCODE -eq 0 -and $ver) {
            Add-Warn "python 버전이 $ver 입니다 (권장 3.12). 그대로 사용합니다."
            return (Get-Command python).Source
        }
    }
    return $null
}

function Install-Venv([string]$Label, [string]$VenvDir, [string[]]$Requirements) {
    Write-Info "[$Label] $VenvDir"
    try {
        foreach ($r in $Requirements) {
            if (-not (Test-Path -LiteralPath $r -PathType Leaf)) { throw "requirements 파일 없음: $r" }
        }
        $venvPy = Join-Path $VenvDir 'Scripts\python.exe'
        if ($Force -and (Test-Path -LiteralPath $VenvDir)) {
            Write-Info "[$Label] -Force: 기존 가상환경 삭제"
            Remove-Item -LiteralPath $VenvDir -Recurse -Force
        }
        $reqArgs = @()
        foreach ($r in $Requirements) { $reqArgs += @('-r', $r) }

        if (Test-CommandExists 'uv') {
            if (-not (Test-Path -LiteralPath $venvPy -PathType Leaf)) {
                Invoke-Native 'uv' @('venv', '--python', '3.12', $VenvDir)
            } else {
                Write-Info "[$Label] 기존 가상환경 재사용"
            }
            Invoke-Native 'uv' (@('pip', 'install', '--python', $venvPy) + $reqArgs)
        } else {
            if (-not (Test-Path -LiteralPath $venvPy -PathType Leaf)) {
                $py = Find-Python312
                if (-not $py) { throw 'Python 3.12 를 찾을 수 없습니다 (uv 또는 Python 3.12 설치 필요).' }
                Invoke-Native $py @('-m', 'venv', $VenvDir)
            } else {
                Write-Info "[$Label] 기존 가상환경 재사용"
            }
            Invoke-Native $venvPy @('-m', 'pip', 'install', '--upgrade', 'pip')
            Invoke-Native $venvPy (@('-m', 'pip', 'install') + $reqArgs)
        }
        Write-Ok "[$Label] 가상환경 준비 완료"
    } catch {
        Add-Fail "[$Label] $($_.Exception.Message)"
    }
}

Write-Step '3/5  Python 가상환경 준비'
if ($SkipVenv) {
    Write-Skip '-SkipVenv 지정'
} else {
    if (Test-CommandExists 'uv') { Write-Info 'uv 사용' } else { Write-Info 'uv 없음 -> python -m venv + pip 사용' }
    Install-Venv 'template' (Get-RepoPath 'template/_work/.venv') @(
        (Get-RepoPath 'template/_work/requirements.txt'))
    $studioReq = Get-RepoPath 'studio/requirements.txt'
    $studioLock = Get-RepoPath 'studio/requirements-lock.txt'
    if ($TrackBOnly) {
        Write-Skip '[studio] -TrackBOnly 지정'
    } elseif ((Test-Path -LiteralPath $studioReq -PathType Leaf) -and (Test-Path -LiteralPath $studioLock -PathType Leaf)) {
        Install-Venv 'studio' (Get-RepoPath 'studio/.venv') @($studioReq, $studioLock)
    } else {
        Write-Skip '[studio] studio 폴더 없음 (Track B 단독 패키지)'
    }
}

# ------------------------------------------------------------------ 4. local Canon software
Write-Step '4/5  로컬 Canon 소프트웨어 확인 (사용자 PC 설치본을 그대로 사용)'
$pf86 = ${env:ProgramFiles(x86)}
if (-not $pf86) { $pf86 = $env:ProgramFiles }
$pseCandidates = @()
if ($env:CANON_PSE_DIR) { $pseCandidates += $env:CANON_PSE_DIR }
$pseCandidates += @((Join-Path $env:ProgramFiles 'Canon\Picture Style Editor'), (Join-Path $pf86 'Canon\Picture Style Editor'))
$pseDir = $null
foreach ($p in $pseCandidates) { if ($p -and (Test-Path -LiteralPath $p -PathType Container)) { $pseDir = $p; break } }
if ($pseDir) {
    Write-Ok "Canon Picture Style Editor: $pseDir"
    $dll = @((Join-Path $pseDir 'EdsCFParse.dll'), (Join-Path $pseDir 'DPP4Lib\EdsCFParse.dll')) |
        Where-Object { Test-Path -LiteralPath $_ -PathType Leaf } | Select-Object -First 1
    if ($dll) { Write-Ok "EdsCFParse.dll: $dll (PF3 판독 · 베이스 PF3 런타임 생성)" }
    else { Add-Warn 'EdsCFParse.dll 을 찾지 못했습니다 (Picture Style Editor 재설치 또는 CANON_PSE_DIR 지정).' }
    if (Test-Path -LiteralPath (Join-Path $pseDir 'DPP4Lib') -PathType Container) { Write-Ok 'DPP4Lib (기준 렌더 render_bases.py)' }
    else { Add-Warn 'DPP4Lib 폴더가 없습니다 (추가 RAW 의 기준 렌더 render_bases.py 에 필요).' }
} else {
    Add-Warn 'Canon Picture Style Editor 설치 폴더를 찾지 못했습니다 (설치 후 다시 실행하거나 CANON_PSE_DIR 지정).'
}
$SoftChecks = @(
    @{ Name = 'Canon Digital Photo Professional 4'; Paths = @((Join-Path $env:ProgramFiles 'Canon\Digital Photo Professional 4'), (Join-Path $pf86 'Canon\Digital Photo Professional 4')) },
    @{ Name = 'Canon EOS Utility'; Paths = @((Join-Path $pf86 'Canon\EOS Utility'), (Join-Path $env:ProgramFiles 'Canon\EOS Utility')) }
)
foreach ($s in $SoftChecks) {
    $hit = $null
    foreach ($p in $s.Paths) { if (Test-Path -LiteralPath $p) { $hit = $p; break } }
    if ($hit) { Write-Ok "$($s.Name): $hit" } else { Write-Info "$($s.Name) 설치 폴더를 찾지 못했습니다 (기본 경로 기준, 해당 기능을 쓸 때만 필요)." }
}

# ------------------------------------------------------------------ 5. template inputs
Write-Step '5/5  Track B 입력 준비 상태 (template\)'
$tmpl = Get-RepoPath 'template'
$baselineIds = @()
if ($Manifest) { $baselineIds = @($Manifest.assets | ForEach-Object { ([string]$_.name) -replace '_AdobeStandard\.tif$', '' }) }
$raws = @(Get-ChildItem -LiteralPath $tmpl -File -ErrorAction SilentlyContinue |
    Where-Object { @('.cr3', '.cr2') -contains $_.Extension.ToLowerInvariant() -and $_.BaseName -notlike '*_AdobeStandard' })
if ($raws.Count -eq 0) {
    Write-Todo 'Canon RAW 가 없습니다. 기본 기준 사진을 복원하거나 직접 촬영한 RAW(.CR3/.CR2)를 template\ 에 넣으세요 (template\README.md 1절).'
} else {
    Write-Ok "Canon RAW $($raws.Count)장: $(($raws | ForEach-Object { $_.Name }) -join ', ')"
    foreach ($r in $raws) {
        $ref = Join-Path $tmpl ($r.BaseName + '_AdobeStandard.tif')
        if (Test-Path -LiteralPath $ref -PathType Leaf) { Write-Ok "$($r.BaseName)_AdobeStandard.tif" }
        elseif ($baselineIds -contains $r.BaseName) { Write-Info "$($r.BaseName)_AdobeStandard.tif 없음 (기본 기준 사진: -SkipAssets 없이 setup.ps1 실행 시 다운로드. 렌더 · 정합 캐시는 동봉)" }
        else { Write-Todo "$($r.BaseName)_AdobeStandard.tif 내보내기 필요 (Adobe Standard, 프리셋 없음, 16-bit Adobe RGB)" }
    }
}
if (Test-Path -LiteralPath (Join-Path $tmpl 'HaldCLUT_AdobeStandard.tif') -PathType Leaf) { Write-Ok 'HaldCLUT_AdobeStandard.tif' }
else { Write-Todo 'HaldCLUT_AdobeStandard.tif: Hald 경로를 쓸 때 HaldCLUT_Identity.png 를 프리셋 없이 한 번 내보내세요.' }
Write-Info '자세한 점검: template\_work\scripts 에서 ..\.venv\Scripts\python.exe check_env.py'

# ------------------------------------------------------------------ summary
Write-Host ''
Write-Host '================ 요약 ================' -ForegroundColor Cyan
if ($script:Warnings.Count -gt 0) {
    Write-Host "경고 $($script:Warnings.Count)건:" -ForegroundColor Yellow
    foreach ($w in $script:Warnings) { Write-Host "  - $w" }
}
if ($script:Failures.Count -gt 0) {
    Write-Host "실패 $($script:Failures.Count)건:" -ForegroundColor Red
    foreach ($f in $script:Failures) { Write-Host "  - $f" }
    exit 1
}
Write-Host '완료: 설정 단계가 성공했습니다.' -ForegroundColor Green
exit 0
