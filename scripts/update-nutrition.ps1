<#
NutriScan: 음식 영양정보 표(DynamoDB)에 당류·나트륨 넣기

먼저 data\foods-v1.json에 값을 넣는다 (python data\add_sugar_sodium.py "엑셀 경로").
그다음 저장소 루트(C:\Users\kimji\Documents\NutriScan)에서 실행:

  powershell -ExecutionPolicy Bypass -File scripts\update-nutrition.ps1

- 이미 있는 음식 항목에 sugars_g, sodium_mg 두 값만 넣거나 지운다. 다른 값과 새 음식은 건드리지 않는다.
- 몇 번을 다시 돌려도 결과가 같다.
#>
param(
    [string]$Region = 'ap-northeast-2',
    [string]$FoodTable = 'NutriScan-FoodNutrition'
)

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
if (-not (Get-Command aws -ErrorAction SilentlyContinue)) { Fail 'aws 명령이 없습니다.' }
aws sts get-caller-identity --query Arn --output text 2>$null | Out-Null
if ($LASTEXITCODE -ne 0) { Fail 'AWS 로그인이 안 되어 있습니다.' }
Ok 'AWS 로그인 확인 (계정 번호는 출력하지 않음)'

# ---------------------------------------------------------------------------
Step '2' 'data\foods-v1.json 읽기'
$Data = Get-Content -Raw -Encoding UTF8 'data\foods-v1.json' | ConvertFrom-Json
$Foods = @($Data.foods)
$WithValues = @($Foods | Where-Object { $null -ne $_.sugars_g -or $null -ne $_.sodium_mg })
if ($WithValues.Count -eq 0) {
    Fail '당류·나트륨 값이 없습니다. 먼저 python data\add_sugar_sodium.py "엑셀 경로" 를 실행하세요.'
}
Ok "음식 $($Foods.Count)종 중 $($WithValues.Count)종에 값 있음"

# ---------------------------------------------------------------------------
Step '3' "DynamoDB $FoodTable 에 넣기"
$Tmp = Join-Path $env:TEMP 'nutriscan-nutrition'
New-Item -ItemType Directory -Force -Path $Tmp | Out-Null
$KeyPath = Join-Path $Tmp 'key.json'
$ValPath = Join-Path $Tmp 'values.json'
$Failed = 0

foreach ($Food in $Foods) {
    $Set = @()
    $Remove = @()
    $Values = @{}
    if ($null -ne $Food.sugars_g) { $Set += 'sugars_g = :s'; $Values[':s'] = @{ N = ([double]$Food.sugars_g).ToString($Inv) } } else { $Remove += 'sugars_g' }
    if ($null -ne $Food.sodium_mg) { $Set += 'sodium_mg = :n'; $Values[':n'] = @{ N = ([double]$Food.sodium_mg).ToString($Inv) } } else { $Remove += 'sodium_mg' }

    $Expr = @()
    if ($Set.Count) { $Expr += 'SET ' + ($Set -join ', ') }
    if ($Remove.Count) { $Expr += 'REMOVE ' + ($Remove -join ', ') }

    Write-Utf8NoBom $KeyPath (@{ food_id = @{ S = $Food.food_id } } | ConvertTo-Json -Compress)
    $CliArgs = @('dynamodb', 'update-item', '--table-name', $FoodTable, '--region', $Region,
        '--key', "file://$KeyPath", '--update-expression', ($Expr -join ' '),
        '--condition-expression', 'attribute_exists(food_id)')
    if ($Values.Count) {
        Write-Utf8NoBom $ValPath ($Values | ConvertTo-Json -Compress)
        $CliArgs += @('--expression-attribute-values', "file://$ValPath")
    }

    aws @CliArgs 2>&1 | Out-Null
    $Shown = "당류 $(if ($null -ne $Food.sugars_g) { $Food.sugars_g } else { '-' }) g, 나트륨 $(if ($null -ne $Food.sodium_mg) { $Food.sodium_mg } else { '-' }) mg (100g당)"
    if ($LASTEXITCODE -eq 0) { Ok ("{0,-20} {1}" -f $Food.food_id, $Shown) }
    else { Write-Host ("  실패 {0} (표에 없는 음식이거나 권한 문제)" -f $Food.food_id) -ForegroundColor Red; $Failed++ }
}
if ($Failed) { Fail "$Failed 건 실패" }

# ---------------------------------------------------------------------------
Step '4' '표에서 다시 읽어 확인'
$Sample = $WithValues[0].food_id
Write-Utf8NoBom $KeyPath (@{ food_id = @{ S = $Sample } } | ConvertTo-Json -Compress)
$Got = aws dynamodb get-item --table-name $FoodTable --region $Region --key "file://$KeyPath" `
    --projection-expression 'food_id, sugars_g, sodium_mg' --output json | ConvertFrom-Json
if (-not $Got.Item.sodium_mg -and -not $Got.Item.sugars_g) { Fail "$Sample 에 값이 안 보입니다." }
Ok "$Sample : 당류 $($Got.Item.sugars_g.N) g, 나트륨 $($Got.Item.sodium_mg.N) mg"

Write-Host ''
Write-Host '[끝] 이제 새로 분석하는 음식부터 당류·나트륨이 나옵니다. 예전 기록은 그대로입니다.' -ForegroundColor Cyan
