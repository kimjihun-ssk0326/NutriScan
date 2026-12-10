<#
NutriScan: 모델 업로드 -> SageMaker 배포 -> 실제 호출 시험

저장소 루트(C:\Users\kimji\Documents\NutriScan)에서 실행:

  powershell -ExecutionPolicy Bypass -File scripts\deploy-model.ps1 -ModelZip "C:\경로\nutriscan-model-mnv3l-c1-20261204-d7b82b40.zip"

요금: [6] 배포부터 발생한다. SAM이 바뀔 자원 목록을 보여 주고 y를 입력해야 진행한다.
배포 없이 시험만 다시: 같은 명령 끝에 -TestOnly
자원 삭제: docs/deploy-sagemaker.md '비용과 정리'
#>
param(
    [Parameter(Mandatory = $true)][string]$ModelZip,
    [string]$Region = 'ap-northeast-2',
    [string]$StackName = 'NutriScan-Backend',
    [string]$Bucket = 'nutriscan-uploads-seoul-269ccea90d75',
    [string]$EndpointName = 'nutriscan-food-classifier',
    [string]$AnalyzeFunction = 'NutriScan-Analyze',
    [string]$RecordsTable = 'NutriScan-AnalysisRecords',
    [ValidateSet('serverless', 'realtime')][string]$EndpointType = 'serverless',
    [string]$AlarmEmail = '',
    [switch]$TestOnly
)

# 네이티브 명령(aws, sam, git)의 성공 여부는 $LASTEXITCODE로 직접 확인한다.
$ErrorActionPreference = 'Continue'
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$Inv = [System.Globalization.CultureInfo]::InvariantCulture

function Step([string]$n, [string]$text) { Write-Host ''; Write-Host "[$n] $text" -ForegroundColor Cyan }
function Ok([string]$text) { Write-Host "  OK  $text" -ForegroundColor Green }
function Note([string]$text) { Write-Host "  $text" -ForegroundColor Yellow }
function Fail([string]$text) { Write-Host "  실패: $text" -ForegroundColor Red; Write-Host '  이 화면 전체를 복사해서 Claude에게 보내 주세요.'; exit 1 }
function Write-Utf8NoBom([string]$path, [string]$text) { [System.IO.File]::WriteAllText($path, $text, (New-Object System.Text.UTF8Encoding $false)) }

# ---------------------------------------------------------------------------
Step '1' '준비 확인'
$Repo = Split-Path -Parent $PSScriptRoot
Set-Location $Repo
if (-not (Select-String -Path 'infra\template.yaml' -Pattern 'ModelDataUrl' -Quiet)) {
    Fail 'infra\template.yaml에 SageMaker 연동이 없습니다. git switch feature/sagemaker-integration 후 다시 실행하세요.'
}
$Branch = (git rev-parse --abbrev-ref HEAD | Out-String).Trim()
Ok "저장소: $Repo (브랜치 $Branch)"
foreach ($tool in @('aws', 'sam')) {
    if (-not (Get-Command $tool -ErrorAction SilentlyContinue)) { Fail "$tool 명령을 찾을 수 없습니다." }
}
aws sts get-caller-identity --query Arn --output text | Out-Null
if ($LASTEXITCODE -ne 0) { Fail 'AWS 로그인이 안 되어 있습니다. aws configure 또는 aws sso login 후 다시 실행하세요.' }
Ok 'AWS 로그인 확인 (계정 번호는 출력하지 않음)'

# ---------------------------------------------------------------------------
Step '2' '모델 패키지 확인'
if (-not (Test-Path $ModelZip)) { Fail "zip 파일이 없습니다: $ModelZip" }
$PackageRoot = Join-Path $Repo 'ml\models\package'          # .gitignore 대상
New-Item -ItemType Directory -Force $PackageRoot | Out-Null
$Dest = Join-Path $PackageRoot ([System.IO.Path]::GetFileNameWithoutExtension($ModelZip))
Expand-Archive -Path $ModelZip -DestinationPath $Dest -Force
$Tar = Get-ChildItem $Dest -Recurse -Filter 'model.tar.gz' | Select-Object -First 1
if (-not $Tar) { Fail 'zip 안에 model.tar.gz가 없습니다.' }
$PkgDir = $Tar.DirectoryName
$Expected = ((Get-Content (Join-Path $PkgDir 'model.tar.gz.sha256') -Raw).Trim() -split '\s+')[0].ToLower()
$Actual = (Get-FileHash $Tar.FullName -Algorithm SHA256).Hash.ToLower()
if ($Expected -ne $Actual) { Fail "SHA-256 불일치 (파일 $Actual, 기록 $Expected). 파일이 손상됐습니다." }
$Card = Get-Content (Join-Path $PkgDir 'model-card.json') -Raw -Encoding UTF8 | ConvertFrom-Json
$Version = $Card.model_version
$Threshold = [string]::Format($Inv, '{0:0.00}', [double]$Card.default_threshold)
$S3Key = "models/$Version/model.tar.gz"
$S3Uri = "s3://$Bucket/$S3Key"
Ok "model_version $Version, 임계값 $Threshold ($($Card.threshold_status)), SHA-256 일치"

if (-not $TestOnly) {
    # -----------------------------------------------------------------------
    Step '3' "S3 업로드: $S3Uri"
    $Remote = aws s3api head-object --bucket $Bucket --key $S3Key --region $Region --query ContentLength --output text 2>$null
    if ($LASTEXITCODE -eq 0 -and [int64]$Remote -eq $Tar.Length) {
        Ok '이미 올라가 있음 (크기 일치), 건너뜀'
    } else {
        aws s3 cp $Tar.FullName $S3Uri --region $Region
        if ($LASTEXITCODE -ne 0) { Fail 'S3 업로드 실패' }
        Ok '업로드 완료'
    }

    # -----------------------------------------------------------------------
    Step '4' '버킷 수명 주기 확인 (models/가 자동 삭제되면 안 됨)'
    $LcJson = aws s3api get-bucket-lifecycle-configuration --bucket $Bucket --region $Region --output json 2>$null
    if ($LASTEXITCODE -ne 0) {
        Ok '수명 주기 규칙 없음'
    } else {
        $Lc = ($LcJson | Out-String) | ConvertFrom-Json
        foreach ($Rule in $Lc.Rules) {
            $Prefix = ''
            if ($Rule.Filter -and $Rule.Filter.Prefix) { $Prefix = $Rule.Filter.Prefix }
            elseif ($Rule.Filter -and $Rule.Filter.And -and $Rule.Filter.And.Prefix) { $Prefix = $Rule.Filter.And.Prefix }
            elseif ($Rule.Prefix) { $Prefix = $Rule.Prefix }
            if ($Rule.Status -eq 'Enabled' -and $Rule.Expiration -and $S3Key.StartsWith($Prefix)) {
                Fail "수명 주기 규칙 '$($Rule.ID)'(prefix '$Prefix')이 models/도 지웁니다. 규칙을 uploads/로 좁힌 뒤 다시 실행하세요."
            }
            Ok "규칙 '$($Rule.ID)' prefix '$Prefix' - models/ 영향 없음"
        }
    }

    # -----------------------------------------------------------------------
    Step '5' 'SAM 빌드'
    sam build -t infra/template.yaml
    if ($LASTEXITCODE -ne 0) { Fail 'sam build 실패' }
    Ok '빌드 완료'

    # -----------------------------------------------------------------------
    Step '6' "배포 ($EndpointType) - 여기서부터 요금 발생"
    Note '곧 바뀔 자원 목록이 나옵니다. 아래 범위 안이면 y, Delete/Remove가 보이면 N:'
    Note '  처음 배포: Add SageMakerExecutionRole, FoodClassifierModel, FoodClassifierEndpointConfig, ModelEndpoint'
    Note '  기록 기능: Add RecordsTable, RecordsFunction(+Role, 이벤트 2개)'
    Note '  Modify    AnalyzeFunction, AnalyzeFunctionRole, NutriScanHttpApi (주소는 그대로)'
    Note '  웹 링크·운영: Add WebBucket, WebBucketPolicy, WebOriginAccessControl, WebSecurityHeaders,'
    Note '               WebDistribution, OpsDashboard, AnalyzeErrorAlarm, AnalyzeLatencyAlarm, LambdaErrorAlarm'
    Note '               (-AlarmEmail을 주면 AlarmTopic도 Add)'
    Note '  기록 사진: Modify RecordsFunction, RecordsFunctionRole, WebSecurityHeaders'
    $DeployArgs = @('deploy', '--stack-name', $StackName, '--region', $Region,
        '--capabilities', 'CAPABILITY_IAM', 'CAPABILITY_NAMED_IAM',
        '--confirm-changeset', '--no-fail-on-empty-changeset',
        '--parameter-overrides', "ModelDataUrl=$S3Uri", "ModelVersion=$Version",
        "ModelThreshold=$Threshold", "EndpointType=$EndpointType", "EndpointName=$EndpointName")
    if ($AlarmEmail) { $DeployArgs += "AlarmEmail=$AlarmEmail" }
    $HasBucketConfig = $false
    foreach ($Cfg in @('samconfig.toml', 'infra\samconfig.toml')) {
        if ((Test-Path $Cfg) -and (Select-String -Path $Cfg -Pattern 's3_bucket|resolve_s3' -Quiet)) { $HasBucketConfig = $true }
    }
    if (-not $HasBucketConfig) { $DeployArgs += '--resolve-s3' }
    & sam @DeployArgs
    if ($LASTEXITCODE -ne 0) { Fail 'sam deploy 실패' }
}

# ---------------------------------------------------------------------------
Step '7' "Endpoint 상태 확인: $EndpointName (처음 만들 때 5~10분)"
$Status = aws sagemaker describe-endpoint --endpoint-name $EndpointName --region $Region --query EndpointStatus --output text 2>$null
if ($LASTEXITCODE -ne 0) { Fail 'Endpoint가 없습니다. [6]에서 N을 눌렀거나 배포가 실패했습니다.' }
if ($Status -ne 'InService') {
    Note "현재 $Status - InService가 될 때까지 기다립니다..."
    aws sagemaker wait endpoint-in-service --endpoint-name $EndpointName --region $Region
    $Status = aws sagemaker describe-endpoint --endpoint-name $EndpointName --region $Region --query EndpointStatus --output text
}
if ($Status -ne 'InService') {
    $Reason = aws sagemaker describe-endpoint --endpoint-name $EndpointName --region $Region --query FailureReason --output text
    Fail "Endpoint 상태 $Status : $Reason"
}
$EnvName = aws lambda get-function-configuration --function-name $AnalyzeFunction --region $Region --query 'Environment.Variables.SAGEMAKER_ENDPOINT_NAME' --output text
if ($EnvName -ne $EndpointName) { Fail "Analyze Lambda가 Endpoint에 연결되지 않았습니다 (SAGEMAKER_ENDPOINT_NAME=$EnvName)." }
Ok "Endpoint InService, Analyze Lambda 연결됨"

# ---------------------------------------------------------------------------
Step '8' 'Endpoint 직접 호출 - 샘플 3장 (첫 호출은 콜드 스타트로 느림)'
$Out = Join-Path $env:TEMP 'nutriscan-endpoint-out.json'
$AllMatch = $true
foreach ($Exp in Get-ChildItem (Join-Path $PkgDir 'samples') -Filter '*.expected.json') {
    $Name = $Exp.Name -replace '\.expected\.json$', ''
    $Img = Join-Path $Exp.DirectoryName "$Name.jpg"
    $Want = Get-Content $Exp.FullName -Raw -Encoding UTF8 | ConvertFrom-Json
    $Sw = [System.Diagnostics.Stopwatch]::StartNew()
    aws sagemaker-runtime invoke-endpoint --endpoint-name $EndpointName --region $Region `
        --content-type image/jpeg --accept application/json --custom-attributes "threshold=$Threshold" `
        --cli-read-timeout 120 --body "fileb://$Img" $Out | Out-Null
    $Ms = $Sw.ElapsedMilliseconds
    if ($LASTEXITCODE -ne 0) { Fail "$Name 호출 실패" }
    $Got = Get-Content $Out -Raw -Encoding UTF8 | ConvertFrom-Json
    $Same = ($Got.status -eq $Want.status) -and ($Got.food_id -eq $Want.food_id) -and ([math]::Abs($Got.confidence - $Want.confidence) -le 0.002)
    if (-not $Same) { $AllMatch = $false }
    $Mark = if ($Same) { 'OK ' } else { 'DIFF' }
    Write-Host ("  {0} {1,-24} {2,-9} {3,-12} conf {4}  (예상 {5} {6})  threshold {7}  {8} ms" -f $Mark, $Name, $Got.status, $Got.food_id, $Got.confidence, $Want.food_id, $Want.confidence, $Got.threshold, $Ms)
}
if (-not $AllMatch) { Note '로컬 예상값과 다른 결과가 있습니다. 화면을 Claude에게 보내 주세요.' } else { Ok 'Endpoint 결과가 로컬 결과와 일치' }

# ---------------------------------------------------------------------------
Step '9' '실제 Analyze Lambda 시험: S3 사진 -> SageMaker -> DynamoDB 영양정보 -> 기록 저장'
$Sub = 'e2e-test-' + (Get-Date -Format 'yyyyMMddHHmmss')
$Key = "uploads/$Sub/accepted.jpg"
aws s3 cp (Join-Path $PkgDir 'samples\accepted.jpg') "s3://$Bucket/$Key" --content-type image/jpeg --region $Region | Out-Null
if ($LASTEXITCODE -ne 0) { Fail '시험 사진 업로드 실패' }
$Body = @{ s3_key = $Key } | ConvertTo-Json -Compress
$EventJson = @{ requestContext = @{ authorizer = @{ jwt = @{ claims = @{ sub = $Sub } } } }; body = $Body } | ConvertTo-Json -Depth 8 -Compress
$EventPath = Join-Path $env:TEMP 'nutriscan-analyze-event.json'
$RespPath = Join-Path $env:TEMP 'nutriscan-analyze-response.json'
Write-Utf8NoBom $EventPath $EventJson
$Sw = [System.Diagnostics.Stopwatch]::StartNew()
aws lambda invoke --function-name $AnalyzeFunction --region $Region --payload "fileb://$EventPath" --cli-read-timeout 60 $RespPath | Out-Null
$Ms = $Sw.ElapsedMilliseconds
$InvokeExit = $LASTEXITCODE
aws s3 rm "s3://$Bucket/$Key" --region $Region | Out-Null        # 시험 사진 정리
if ($InvokeExit -ne 0) { Fail 'Lambda 호출 실패' }
$Resp = Get-Content $RespPath -Raw -Encoding UTF8 | ConvertFrom-Json
$Result = $Resp.body | ConvertFrom-Json
Write-Host "  HTTP $($Resp.statusCode)  ($Ms ms)"
if ($Resp.statusCode -eq 200 -and $Result.status -eq 'success') {
    $N = $Result.nutrition
    Ok ("{0} {1}: {2} kcal, 탄수화물 {3} g, 단백질 {4} g, 지방 {5} g (신뢰도 {6:P1}, {7})" -f $N.name_ko, $N.basis, $N.kcal, $N.carbs_g, $N.protein_g, $N.fat_g, [double]$Result.confidence, $Result.model_version)
} else {
    Fail ("예상과 다른 응답: " + $Resp.body)
}
if ($N.serving) {
    Ok ("{0}: {1} kcal, 탄수화물 {2} g, 단백질 {3} g, 지방 {4} g" -f $N.serving.label, $N.serving.kcal, $N.serving.carbs_g, $N.serving.protein_g, $N.serving.fat_g)
} else {
    Note '1인분 값이 응답에 없습니다 (serving 없음).'
}
Write-Host "  request_id $($Result.request_id)  latency_ms $($Result.latency_ms)"
if ($Result.record_saved) {
    # 시험용 가상 사용자의 기록이므로 바로 지운다 (사진은 위에서 지움)
    $KeyJson = @{ user_id = @{ S = $Sub }; record_id = @{ S = $Result.record_id } } | ConvertTo-Json -Compress
    $KeyPath = Join-Path $env:TEMP 'nutriscan-record-key.json'
    Write-Utf8NoBom $KeyPath $KeyJson
    aws dynamodb delete-item --table-name $RecordsTable --region $Region --key "file://$KeyPath" | Out-Null
    if ($LASTEXITCODE -eq 0) { Ok "기록 저장 확인 ($($Result.record_id)), 시험 기록 삭제함" } else { Note "시험 기록 삭제 실패: $($Result.record_id)" }
} else {
    Note '기록이 저장되지 않았습니다 (record_saved=false). 화면을 Claude에게 보내 주세요.'
}

# ---------------------------------------------------------------------------
Step '10' '끝 - 남은 확인'
Write-Host '  1) cd frontend; npm run dev  ->  http://localhost:5173 (주소에 ?mock 없이)'
Write-Host '     로그인 -> 음식 사진 업로드 -> 결과 카드에 음식 이름, 영양정보, 출처, 모델 버전'
Write-Host "  2) 로그: aws logs tail /aws/lambda/$AnalyzeFunction --since 15m --region $Region"
Write-Host '  3) 이 화면과 웹 결과 화면을 캡처해 두세요 (보고서 증빙).'
if ($EndpointType -eq 'realtime') { Note 'realtime Endpoint는 켜져 있는 동안 시간당 요금이 나갑니다. 발표 후 바로 정리하세요.' }
