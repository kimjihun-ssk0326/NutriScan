<#
NutriScan: CloudWatch 대시보드 그래프를 그림 파일 하나로 받기 (발표 자료용)

콘솔에 들어가지 않아도, 지금 PowerShell의 AWS 로그인으로 그래프를 그려 받는다.
저장소 루트(C:\Users\kimji\Documents\NutriScan)에서 실행:

  powershell -ExecutionPolicy Bypass -File scripts\dashboard-image.ps1

- 위: 분석 결과 합계 (성공 / 거절 / 오류)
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

# AWS가 그리는 그림에는 한글 글꼴이 없어 글자가 네모로 깨진다.
# 그래서 그래프에는 제목·범례를 넣지 않고, 한글 제목과 범례는 여기서 맑은 고딕으로 직접 쓴다.
$Width = 900
$ChartH = 330
$HeadH = 70
$Common = "`"region`": `"$Region`", `"start`": `"-PT$($Hours)H`", `"timezone`": `"+0900`", `"width`": $Width, `"height`": $ChartH, `"legend`": {`"position`": `"hidden`"}"

$Widgets = @(
    @{ Name = '분석 결과'; Title = "분석 결과 (최근 $($Hours)시간 합계, 건수)"
       Legend = @(@('성공', '#2ca02c'), @('거절 (음식 아님·판별 어려움)', '#ff7f0e'), @('오류', '#d62728'))
       Json = @"
{ $Common,
  "view": "bar", "setPeriodToTimeRange": true, "stat": "Sum",
  "metrics": [
    ["NutriScan", "SuccessCount", "Service", "Analyze", {"color": "#2ca02c"}],
    [".", "RejectedCount", ".", ".", {"color": "#ff7f0e"}],
    [".", "ErrorCount", ".", ".", {"color": "#d62728"}]
  ],
  "yAxis": {"left": {"min": 0, "showUnits": false}}
}
"@ },
    @{ Name = '응답 시간'; Title = "분석 응답 시간 (최근 $($Hours)시간, ms)"
       Legend = @(@('중앙값 p50', '#1f77b4'), @('p95', '#9467bd'))
       Json = @"
{ $Common,
  "view": "bar", "setPeriodToTimeRange": true,
  "metrics": [
    ["NutriScan", "LatencyMs", "Service", "Analyze", {"stat": "p50", "color": "#1f77b4"}],
    ["...", {"stat": "p95", "color": "#9467bd"}]
  ],
  "yAxis": {"left": {"min": 0, "showUnits": false}}
}
"@ }
)

# ---------------------------------------------------------------------------
Step '2' "그래프 그리기 (서울, 최근 $Hours 시간)"
$i = 0
foreach ($w in $Widgets) {
    $i++
    $JsonPath = Join-Path $env:TEMP "nutriscan-widget-$i.json"
    $PngPath = Join-Path $env:TEMP "nutriscan-widget-$i.png"
    Write-Utf8NoBom $JsonPath $w.Json
    $B64 = aws cloudwatch get-metric-widget-image --region $Region --metric-widget "file://$JsonPath" --output-format png --query MetricWidgetImage --output text
    if ($LASTEXITCODE -ne 0 -or -not $B64) { Fail "$($w.Name) 그래프를 받지 못했습니다." }
    [System.IO.File]::WriteAllBytes($PngPath, [Convert]::FromBase64String(($B64 -join '').Trim()))
    $w.Png = $PngPath
    Ok "$($w.Name) 그래프"
}

# ---------------------------------------------------------------------------
Step '3' '한글 제목을 붙여 그림 하나로 합치기'
Add-Type -AssemblyName System.Drawing
$Gap = 24
$CropTop = 40
$Canvas = New-Object System.Drawing.Bitmap $Width, (($HeadH + $ChartH - $CropTop) * 2 + $Gap)
$G = [System.Drawing.Graphics]::FromImage($Canvas)
$G.Clear([System.Drawing.Color]::White)
$G.TextRenderingHint = [System.Drawing.Text.TextRenderingHint]::AntiAliasGridFit
$TitleFont = New-Object System.Drawing.Font 'Malgun Gothic', 15, ([System.Drawing.FontStyle]::Bold)
$LegendFont = New-Object System.Drawing.Font 'Malgun Gothic', 11
$Ink = New-Object System.Drawing.SolidBrush ([System.Drawing.ColorTranslator]::FromHtml('#16191f'))
$y = 0
foreach ($w in $Widgets) {
    $G.DrawString($w.Title, $TitleFont, $Ink, 16, ($y + 6))
    $x = 18
    foreach ($item in $w.Legend) {
        $Brush = New-Object System.Drawing.SolidBrush ([System.Drawing.ColorTranslator]::FromHtml($item[1]))
        $G.FillRectangle($Brush, $x, ($y + 45), 13, 13)
        $Brush.Dispose()
        $G.DrawString($item[0], $LegendFont, $Ink, ($x + 18), ($y + 40))
        $x += 18 + $G.MeasureString($item[0], $LegendFont).Width + 22
    }
    # 위쪽의 영어 자동 제목(예: LatencyMs) 줄은 잘라 내고 그래프만 붙인다
    $Img = [System.Drawing.Image]::FromFile($w.Png)
    $Src = New-Object System.Drawing.Rectangle 0, $CropTop, $Width, ($ChartH - $CropTop)
    $Dst = New-Object System.Drawing.Rectangle 0, ($y + $HeadH), $Width, ($ChartH - $CropTop)
    $G.DrawImage($Img, $Dst, $Src, [System.Drawing.GraphicsUnit]::Pixel)
    $Img.Dispose()
    $y += $HeadH + $ChartH - $CropTop + $Gap
}
$TitleFont.Dispose(); $LegendFont.Dispose(); $Ink.Dispose()
$G.Dispose()
$Out = Join-Path ([Environment]::GetFolderPath('Desktop')) 'nutriscan-dashboard.png'
$Canvas.Save($Out, [System.Drawing.Imaging.ImageFormat]::Png)
$Canvas.Dispose()
Ok "저장: $Out"

Write-Host ''
Write-Host '그림이 열립니다. 그래프가 비어 있으면 앱에서 사진을 몇 장 올리고 다시 실행하거나, -Hours 24 를 붙여 보세요.' -ForegroundColor Yellow
Start-Process $Out
