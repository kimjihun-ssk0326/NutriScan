<#
NutriScan: 웹 화면(frontend)을 빌드해서 CloudFront 링크로 올린다.

저장소 루트(C:\Users\kimji\Documents\NutriScan)에서 실행:

  powershell -ExecutionPolicy Bypass -File scripts\deploy-web.ps1

먼저 scripts\deploy-model.ps1로 스택을 배포해서 WebBucket / WebDistribution이 있어야 한다.
요금: S3 저장(수 MB)과 CloudFront 전송량만 발생한다 (프리 티어 범위).
#>
param(
    [string]$Region = 'ap-northeast-2',
    [string]$StackName = 'NutriScan-Backend',
    [string]$UploadBucket = 'nutriscan-uploads-seoul-269ccea90d75'
)

$ErrorActionPreference = 'Continue'
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8

function Step([string]$n, [string]$text) { Write-Host ''; Write-Host "[$n] $text" -ForegroundColor Cyan }
function Ok([string]$text) { Write-Host "  OK  $text" -ForegroundColor Green }
function Note([string]$text) { Write-Host "  $text" -ForegroundColor Yellow }
function Fail([string]$text) { Write-Host "  실패: $text" -ForegroundColor Red; Write-Host '  이 화면 전체를 복사해서 Claude에게 보내 주세요.'; exit 1 }
function Write-Utf8NoBom([string]$path, [string]$text) { [System.IO.File]::WriteAllText($path, $text, (New-Object System.Text.UTF8Encoding $false)) }

# ---------------------------------------------------------------------------
Step '1' '준비 확인'
$Repo = Split-Path -Parent $PSScriptRoot
Set-Location $Repo
foreach ($tool in @('aws', 'npm')) {
    if (-not (Get-Command $tool -ErrorAction SilentlyContinue)) { Fail "$tool 명령을 찾을 수 없습니다." }
}
aws sts get-caller-identity --query Arn --output text | Out-Null
if ($LASTEXITCODE -ne 0) { Fail 'AWS 로그인이 안 되어 있습니다.' }
Ok 'AWS 로그인 확인 (계정 번호는 출력하지 않음)'

$OutputsJson = aws cloudformation describe-stacks --stack-name $StackName --region $Region --query 'Stacks[0].Outputs' --output json
if ($LASTEXITCODE -ne 0) { Fail "스택 $StackName 을 읽지 못했습니다." }
$Outputs = @{}
foreach ($o in ($OutputsJson | Out-String | ConvertFrom-Json)) { $Outputs[$o.OutputKey] = $o.OutputValue }
$WebBucket = $Outputs['WebBucketName']
$DistId = $Outputs['WebDistributionId']
$WebUrl = $Outputs['WebUrl']
if (-not $WebBucket -or -not $DistId -or -not $WebUrl) {
    Fail '스택에 웹 호스팅 자원이 없습니다. 먼저 scripts\deploy-model.ps1로 배포하세요.'
}
Ok "웹 주소: $WebUrl"

# ---------------------------------------------------------------------------
Step '2' '웹 화면 빌드 (frontend/dist)'
Push-Location frontend
npm ci --no-audit --no-fund
if ($LASTEXITCODE -ne 0) { Pop-Location; Fail 'npm ci 실패' }
npm run build
if ($LASTEXITCODE -ne 0) { Pop-Location; Fail 'npm run build 실패' }
Pop-Location
if (-not (Test-Path 'frontend\dist\index.html')) { Fail 'frontend\dist\index.html이 없습니다.' }
Ok '빌드 완료'

# ---------------------------------------------------------------------------
Step '3' "S3 업로드: s3://$WebBucket"
# 이름에 해시가 붙은 assets/는 1년 캐시, 나머지(index.html 등)는 매번 새로 확인
aws s3 sync frontend/dist/assets "s3://$WebBucket/assets" --delete --region $Region --cache-control 'public,max-age=31536000,immutable' --only-show-errors
if ($LASTEXITCODE -ne 0) { Fail 'assets 업로드 실패' }
aws s3 sync frontend/dist "s3://$WebBucket" --delete --region $Region --exclude 'assets/*' --cache-control 'no-cache' --only-show-errors
if ($LASTEXITCODE -ne 0) { Fail 'index.html 업로드 실패' }
Ok '업로드 완료'

# ---------------------------------------------------------------------------
Step '4' "사진 업로드 버킷 CORS에 $WebUrl 추가"
$Cors = Get-Content 'infra\s3-cors.json' -Raw -Encoding UTF8 | ConvertFrom-Json
$Rule = $Cors.CORSRules[0]
if (@($Rule.AllowedOrigins) -notcontains $WebUrl) { $Rule.AllowedOrigins = @($Rule.AllowedOrigins) + $WebUrl }
$CorsFile = Join-Path $env:TEMP 'nutriscan-s3-cors.json'
Write-Utf8NoBom $CorsFile ($Cors | ConvertTo-Json -Depth 10)
aws s3api put-bucket-cors --bucket $UploadBucket --region $Region --cors-configuration "file://$CorsFile"
if ($LASTEXITCODE -ne 0) { Fail 'put-bucket-cors 실패' }
$Live = aws s3api get-bucket-cors --bucket $UploadBucket --region $Region --query 'CORSRules[0].AllowedOrigins' --output text
if ("$Live" -notmatch [regex]::Escape($WebUrl)) { Fail "CORS에 $WebUrl 이 보이지 않습니다: $Live" }
Ok "허용 주소: $Live"

# ---------------------------------------------------------------------------
Step '5' 'CloudFront 캐시 비우기'
aws cloudfront create-invalidation --distribution-id $DistId --paths '/*' --query 'Invalidation.Id' --output text
if ($LASTEXITCODE -ne 0) { Fail 'create-invalidation 실패' }
Ok '요청 완료 (반영까지 1~2분)'

# ---------------------------------------------------------------------------
Step '6' '접속 확인'
$Page = $null
for ($i = 0; $i -lt 12 -and -not $Page; $i++) {
    try { $Page = Invoke-WebRequest -Uri $WebUrl -UseBasicParsing -TimeoutSec 15 } catch { Start-Sleep -Seconds 10 }
}
if (-not $Page -or $Page.StatusCode -ne 200 -or $Page.Content -notmatch 'NutriScan') {
    Fail "$WebUrl 이 아직 열리지 않습니다. 처음 배포 직후면 5분 뒤 이 스크립트를 다시 실행하세요."
}
Ok "HTTP $($Page.StatusCode), 보안 헤더 CSP: $([bool]$Page.Headers['Content-Security-Policy'])"

Write-Host ''
Write-Host '[끝] 친구들에게 보낼 링크:' -ForegroundColor Cyan
Write-Host "  $WebUrl" -ForegroundColor Green
