<#
NutriScan: CloudWatch 대시보드 그래프를 그림 파일 하나로 받기 (발표 자료용)

콘솔에 들어가지 않아도, 지금 PowerShell의 AWS 로그인으로 그래프를 그려 받는다.
저장소 루트(C:\Users\kimji\Documents\NutriScan)에서 실행:

  powershell -ExecutionPolicy Bypass -File scripts\dashboard-image.ps1

- 위: 분석 결과 (성공 / 거절 / 오류, 15분 합계)
- 아래: 분석 응답 시간 (p50 / p95)
- 바탕화면에 nutriscan-dashboard.png로 저장한다. 계정 번호는 그림에 나오지 않는다.
- 시간 범위를 바꾸려면: -Hours 24
#>
param(
    [string]$Region = 'ap-northeast-2',
    [int]$Hours = 12
)

$ErrorActionPreference = 'Continue'
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$env:AWS_CLI_FILE_ENCODING = 'UTF-8'

function Step([string]$n, [string]$text) { Write-Host ''; Write-Host "[$n] $text" -ForegroundColor Cyan }
function Ok([string]$text) { Write-Host "  OK  $text" -ForegroundColor Green }
function Fail([string]$text) { Write-Host "  실패: $text" -ForegroundColor Red; Write-Host '  이 화면 전체를 복사해서 Claude에게 보내 주세요.'; exit 1 }
function Write-Utf8NoBom([string]$path, [string]$text) { [System.IO.File]::WriteAllText($path, $text, (New-Object System.Text.UTF8Encoding $false)) }

# ---------------------------------------------------------------------------
Step '1' '준비 확인'
if (-not (Get-Command aws -ErrorAction SilentlyContinue)) { Fail 'aws 명령이 없습니다.' }
aws sts get-caller-identity --query Arn --output text 2>$null | Out-Null
if ($LASTEXITCODE -ne 0) { Fail 'AWS 로그인이 안 되어 있습니다. aws login 후 다시 실행하세요.' }
Ok 'AWS 로그인 확인 (계정 번호는 출력하지 않음)'

$Width = 900
$Height = 380
$Common = "`"region`": `"$Region`", `"start`": `"-PT$($Hours)H`", `"timezone`": `"+0900`", `"width`": $Width, `"height`": $Height"

$Widgets = @(
    @{ Name = '분석 결과'; Json = @"
{ $Common,
  "title": "분석 결과 (15분 합계)", "view": "timeSeries", "stacked": true, "period": 900, "stat": "Sum",
  "metrics": [
    ["NutriScan", "SuccessCount", "Service", "Analyze", {"label": "성공", "color": "#2ca02c"}],
    [".", "RejectedCount", ".", ".", {"label": "거절 (음식 아님·확신 낮음)", "color": "#ff7f0e"}],
    [".", "ErrorCount", ".", ".", {"label": "오류", "color": "#d62728"}]
  ],
  "yAxis": {"left": {"min": 0, "showUnits": false}}
}
"@ },
    @{ Name = '응답 시간'; Json = @"
{ $Common,
  "title": "분석 응답 시간 (ms)", "view": "timeSeries", "period": 900,
  "metrics": [
    ["NutriScan", "LatencyMs", "Service", "Analyze", {"stat": "p50", "label": "p50", "color": "#1f77b4"}],
    ["...", {"stat": "p95", "label": "p95", "color": "#9467bd"}]
  ],
  "yAxis": {"left": {"min": 0, "showUnits": false}}
}
"@ }
)

# ---------------------------------------------------------------------------
Step '2' "그래프 그리기 (서울, 최근 $Hours 시간)"
$Pngs = @()
$i = 0
foreach ($w in $Widgets) {
    $i++
    $JsonPath = Join-Path $env:TEMP "nutriscan-widget-$i.json"
    $PngPath = Join-Path $env:TEMP "nutriscan-widget-$i.png"
    Write-Utf8NoBom $JsonPath $w.Json
    $B64 = aws cloudwatch get-metric-widget-image --region $Region --metric-widget "file://$JsonPath" --output-format png --query MetricWidgetImage --output text
    if ($LASTEXITCODE -ne 0 -or -not $B64) { Fail "$($w.Name) 그래프를 받지 못했습니다." }
    [System.IO.File]::WriteAllBytes($PngPath, [Convert]::FromBase64String(($B64 -join '').Trim()))
    $Pngs += $PngPath
    Ok "$($w.Name) 그래프"
}

# ---------------------------------------------------------------------------
Step '3' '그림 하나로 합치기'
Add-Type -AssemblyName System.Drawing
$Gap = 20
$Canvas = New-Object System.Drawing.Bitmap $Width, ($Height * 2 + $Gap)
$G = [System.Drawing.Graphics]::FromImage($Canvas)
$G.Clear([System.Drawing.Color]::White)
$y = 0
foreach ($p in $Pngs) {
    $Img = [System.Drawing.Image]::FromFile($p)
    $G.DrawImage($Img, 0, $y, $Width, $Height)
    $Img.Dispose()
    $y += $Height + $Gap
}
$G.Dispose()
$Out = Join-Path ([Environment]::GetFolderPath('Desktop')) 'nutriscan-dashboard.png'
$Canvas.Save($Out, [System.Drawing.Imaging.ImageFormat]::Png)
$Canvas.Dispose()
Ok "저장: $Out"

Write-Host ''
Write-Host '그림이 열립니다. 그래프가 비어 있으면 앱에서 사진을 몇 장 올리고 다시 실행하거나, -Hours 24 를 붙여 보세요.' -ForegroundColor Yellow
Start-Process $Out
