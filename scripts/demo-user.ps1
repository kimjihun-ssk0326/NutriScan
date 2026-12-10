<#
NutriScan: 발표·체험용 공용 계정 만들기 / 끄기

저장소 루트(C:\Users\kimji\Documents\NutriScan)에서 실행:

  만들기 또는 비밀번호 바꾸기:
    powershell -ExecutionPolicy Bypass -File scripts\demo-user.ps1

  발표가 끝난 뒤 로그인 막기:
    powershell -ExecutionPolicy Bypass -File scripts\demo-user.ps1 -Disable

  다시 열기:
    powershell -ExecutionPolicy Bypass -File scripts\demo-user.ps1 -Enable

- 이메일 인증 없이 바로 로그인할 수 있는 계정을 만든다. 메일은 보내지 않는다.
- 비밀번호는 화면에 보이지 않게 입력받고, 어디에도 저장하거나 출력하지 않는다.
- 여러 사람이 같은 계정을 쓰므로 기록(사진 포함)을 서로 볼 수 있다.
#>
param(
    [string]$Region = 'ap-northeast-2',
    [string]$UserPoolId = 'ap-northeast-2_vStEF0NtL',
    [string]$Email = 'demo@example.com',
    [switch]$Disable,
    [switch]$Enable
)

$ErrorActionPreference = 'Continue'
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8

function Step([string]$n, [string]$text) { Write-Host ''; Write-Host "[$n] $text" -ForegroundColor Cyan }
function Ok([string]$text) { Write-Host "  OK  $text" -ForegroundColor Green }
function Note([string]$text) { Write-Host "  $text" -ForegroundColor Yellow }
function Fail([string]$text) { Write-Host "  실패: $text" -ForegroundColor Red; Write-Host '  이 화면 전체를 복사해서 Claude에게 보내 주세요. (비밀번호는 화면에 나오지 않습니다)'; exit 1 }

# ---------------------------------------------------------------------------
Step '1' '준비 확인'
if (-not (Get-Command aws -ErrorAction SilentlyContinue)) { Fail 'aws 명령이 없습니다.' }
aws sts get-caller-identity --query Arn --output text 2>$null | Out-Null
if ($LASTEXITCODE -ne 0) { Fail 'AWS 로그인이 안 되어 있습니다. aws login 후 다시 실행하세요.' }
Ok 'AWS 로그인 확인 (계정 번호는 출력하지 않음)'

$Status = aws cognito-idp admin-get-user --region $Region --user-pool-id $UserPoolId --username $Email --query UserStatus --output text 2>$null
$Exists = ($LASTEXITCODE -eq 0)

if ($Disable -or $Enable) {
    if (-not $Exists) { Fail "$Email 계정이 없습니다." }
    if ($Disable) {
        Step '2' "$Email 로그인 막기"
        aws cognito-idp admin-disable-user --region $Region --user-pool-id $UserPoolId --username $Email
        if ($LASTEXITCODE -ne 0) { Fail '계정을 막지 못했습니다.' }
        aws cognito-idp admin-user-global-sign-out --region $Region --user-pool-id $UserPoolId --username $Email 2>$null | Out-Null
        Ok '이제 이 계정으로 로그인할 수 없습니다. 이미 로그인한 기기도 로그아웃 처리했습니다.'
    } else {
        Step '2' "$Email 다시 열기"
        aws cognito-idp admin-enable-user --region $Region --user-pool-id $UserPoolId --username $Email
        if ($LASTEXITCODE -ne 0) { Fail '계정을 열지 못했습니다.' }
        Ok '다시 로그인할 수 있습니다.'
    }
    exit 0
}

# ---------------------------------------------------------------------------
Step '2' "체험 계정 $Email"
if ($Exists) {
    Ok "이미 있습니다 (상태: $Status). 비밀번호만 새로 정합니다."
} else {
    aws cognito-idp admin-create-user --region $Region --user-pool-id $UserPoolId --username $Email `
        --user-attributes Name=email,Value=$Email Name=email_verified,Value=true `
        --message-action SUPPRESS --query User.Username --output text | Out-Null
    if ($LASTEXITCODE -ne 0) { Fail '계정을 만들지 못했습니다.' }
    Ok '만들었습니다 (메일은 보내지 않음)'
}

# ---------------------------------------------------------------------------
Step '3' '비밀번호 정하기'
Note '8자 이상, 영어 대문자·소문자·숫자·특수문자(! @ # 같은 것)를 섞어 주세요. 띄어쓰기와 큰따옴표(")는 빼 주세요. 입력하는 글자는 화면에 보이지 않습니다.'
Note '평소 쓰는 비밀번호는 쓰지 마세요. 여러 사람에게 알려 줄 비밀번호입니다.'
$Secure1 = Read-Host '  비밀번호' -AsSecureString
$Secure2 = Read-Host '  한 번 더' -AsSecureString
$Plain1 = [Runtime.InteropServices.Marshal]::PtrToStringBSTR([Runtime.InteropServices.Marshal]::SecureStringToBSTR($Secure1))
$Plain2 = [Runtime.InteropServices.Marshal]::PtrToStringBSTR([Runtime.InteropServices.Marshal]::SecureStringToBSTR($Secure2))
if ($Plain1 -ne $Plain2) { Fail '두 비밀번호가 다릅니다. 다시 실행하세요.' }
if ($Plain1.Length -lt 8) { Fail '8자 이상이어야 합니다.' }

aws cognito-idp admin-set-user-password --region $Region --user-pool-id $UserPoolId --username $Email --password $Plain1 --permanent
$Code = $LASTEXITCODE
$Plain1 = $null; $Plain2 = $null
if ($Code -ne 0) { Fail '비밀번호를 정하지 못했습니다. 위 오류가 InvalidPasswordException이면 규칙(대문자·소문자·숫자·특수문자)을 맞춰 다시 실행하세요.' }

aws cognito-idp admin-enable-user --region $Region --user-pool-id $UserPoolId --username $Email 2>$null | Out-Null
Ok '비밀번호를 정했습니다. 바로 로그인할 수 있습니다.'

Write-Host ''
Write-Host "체험 계정: $Email  (비밀번호는 방금 정한 것)" -ForegroundColor Green
Write-Host '발표가 끝나면: powershell -ExecutionPolicy Bypass -File scripts\demo-user.ps1 -Disable' -ForegroundColor Yellow
