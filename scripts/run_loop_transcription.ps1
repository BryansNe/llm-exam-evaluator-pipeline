# =============================================================================
# scripts/run_loop_transcription.ps1  —  Etapa 1: TRANSCRIPCIÓN
# =============================================================================
# Por cada estudiante:
#   1) Llama a experiments/run_transcription.py con todas las imágenes de
#      data/raw/<Dataset>/ID_<NNN>/.
#   2) Extrae el bloque <transcription>...</transcription> del record JSON
#      recién creado y lo guarda en data/transcripciones/<Dataset>/ID_<NNN>.md
#
# Pre-requisitos:
#   - La API key del proveedor del modelo cargada en .env.
#   - Imágenes en data/raw/<Dataset>/ID_<NNN>/*.{jpg,jpeg,png}.
#
# Recomendación: revisa a mano cada .md producido antes de correr los loops A/B.
#
# Uso:
#   .\scripts\run_loop_transcription.ps1 -Dataset demo -Ids (1..10)
#   .\scripts\run_loop_transcription.ps1 -Dataset demo -Ids 5,6 -Model gemini-2.5-flash -SkipExisting
# =============================================================================
param(
    [int[]]$Ids            = (1..1),
    [string]$Dataset       = "demo",
    [string]$Model         = "gemini-2.5-flash",
    [string]$Prompt        = "transcription_prompt",
    [string]$RunName       = "",
    [double]$Temperature   = 0.3,
    [int]$MaxTokens        = 20000,
    [bool]$EnableThinking  = $true,
    [switch]$SkipExisting
)

$RepoRoot = Split-Path -Parent $PSScriptRoot
Set-Location $RepoRoot

if (-not $RunName) { $RunName = "${Dataset}_transcripciones" }
$TempStr = $Temperature.ToString([System.Globalization.CultureInfo]::InvariantCulture)

$total = $Ids.Count
$idx = 0
$startTime = Get-Date
$failed = @()
$wrote  = @()

$outDir = Join-Path $RepoRoot "data/transcripciones/$Dataset"
if (-not (Test-Path $outDir)) { New-Item -ItemType Directory -Path $outDir | Out-Null }

Write-Host "==> Loop transcripcion - $total estudiantes | dataset=$Dataset" -ForegroundColor Cyan
Write-Host "    Modelo: $Model  T=$Temperature  | Run: $RunName" -ForegroundColor Cyan
Write-Host "    Output .md -> $outDir" -ForegroundColor Cyan
Write-Host ""

foreach ($id in $Ids) {
    $idx++
    $sNNN = "{0:D3}" -f $id
    $imgDir = "data/raw/$Dataset/ID_$sNNN"

    Write-Host "[$idx/$total] === ID_$sNNN ===" -ForegroundColor Yellow

    if (-not (Test-Path $imgDir)) {
        Write-Host "  [SKIP] no existe carpeta de imagenes: $imgDir" -ForegroundColor Red
        $failed += "ID_$sNNN (no imgs)"; continue
    }

    $targetMd = Join-Path $outDir "ID_$sNNN.md"
    if ($SkipExisting -and (Test-Path $targetMd)) {
        Write-Host "  [SKIP] ya existe transcripcion (uso -SkipExisting)" -ForegroundColor DarkGray
        continue
    }

    $imgs = @(Get-ChildItem -Path (Join-Path $imgDir '*') -Include *.jpg,*.jpeg,*.png -File |
              Sort-Object Name | ForEach-Object { $_.FullName })
    if ($imgs.Count -eq 0) {
        Write-Host "  [SKIP] sin imagenes en: $imgDir" -ForegroundColor Red
        $failed += "ID_$sNNN (0 imgs)"; continue
    }

    # 1) Corre la transcripcion
    $argList = @(
        "run","python","experiments/run_transcription.py",
        "--files"
    ) + $imgs + @(
        "--transcription-model", $Model,
        "--temperature", $TempStr,
        "--max-tokens", "$MaxTokens",
        "--prompt", $Prompt,
        "--results-dir", "results/$Dataset",
        "--run-name", $RunName
    )
    if ($EnableThinking) { $argList += "--enable-thinking" }

    uv @argList

    if ($LASTEXITCODE -ne 0) {
        Write-Host "  [WARN] transcripcion fallo (exit $LASTEXITCODE)" -ForegroundColor Red
        $failed += "ID_$sNNN (run exit $LASTEXITCODE)"; continue
    }

    # 2) Extrae <transcription>...</transcription> del ultimo record .json
    $recordsDir = Join-Path $RepoRoot "results/$Dataset/$RunName/records"
    $py = @"
import json, re, sys
from pathlib import Path

records_dir = Path(r'''$recordsDir''')
target_md   = Path(r'''$targetMd''')

if not records_dir.exists():
    print(f'ERROR: no existe {records_dir}'); sys.exit(2)

jsons = sorted(records_dir.glob('*.json'), key=lambda p: p.stat().st_mtime)
if not jsons:
    print(f'ERROR: no hay records en {records_dir}'); sys.exit(2)
latest = jsons[-1]

rec = json.loads(latest.read_text(encoding='utf-8'))
raw = rec.get('reviewed_text') or rec.get('raw_response') or ''

m = re.search(r'<\s*transcription\s*>(.*?)<\s*/\s*transcription\s*>', raw, re.IGNORECASE | re.DOTALL)
text = m.group(1).strip() if m else raw.strip()

if not text:
    print(f'ERROR: texto vacio en {latest.name}'); sys.exit(2)

target_md.write_text(text, encoding='utf-8')
print(f'OK escrito {target_md.name} ({len(text)} chars) <- {latest.name}')
"@

    $py | uv run python -

    if ($LASTEXITCODE -eq 0) { $wrote += "ID_$sNNN" }
    else { $failed += "ID_$sNNN (extraccion .md fallo)" }
}

$elapsed = (Get-Date) - $startTime
Write-Host ""
Write-Host "==> Listo. $total transcripciones intentadas en $($elapsed.ToString('hh\:mm\:ss'))" -ForegroundColor Green
Write-Host "==> Records JSON crudos en: results/$Dataset/$RunName/records/" -ForegroundColor Green
Write-Host "==> Markdown listos en:     data/transcripciones/$Dataset/" -ForegroundColor Green
Write-Host ""

if ($wrote.Count -gt 0) {
    Write-Host "OK ($($wrote.Count)):" -ForegroundColor Green
    $wrote | ForEach-Object { Write-Host "    - $_" -ForegroundColor Green }
}
if ($failed.Count -gt 0) {
    Write-Host ""
    Write-Host "FALLARON ($($failed.Count)):" -ForegroundColor Red
    $failed | ForEach-Object { Write-Host "    - $_" -ForegroundColor Red }
    exit 1
}
exit 0
