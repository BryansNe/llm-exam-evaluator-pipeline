# =============================================================================
# scripts/run_loop_B.ps1  —  Escenario B (solo transcripción + rúbrica/pauta)
# =============================================================================
# Línea base: el modelo ve solo el texto transcrito (sin imágenes).
#
# Convención de rutas (ver data/README.md):
#   - Transcripción : data/transcripciones/<Dataset>/ID_<NNN>.md   (requerida)
#   - Rúbrica       : data/pautas/<Dataset>/rubrica.md             (si existe)
#   - Pauta         : data/pautas/<Dataset>/pauta.md               (si existe)
#   - Resultados    : results/<Dataset>/<RunName>/
#
# Uso:
#   .\scripts\run_loop_B.ps1 -Dataset demo -Ids (1..10)
#   .\scripts\run_loop_B.ps1 -Dataset demo -Ids 3,7,15 -Model gemini-2.5-flash
# =============================================================================
param(
    [int[]]$Ids            = (1..1),
    [string]$Dataset       = "demo",
    [string]$Model         = "claude-haiku-4-5-20251001",
    [string]$Prompt        = "analisis_tecnico_prompt_texto",
    [string]$RunName       = "",
    [double]$Temperature   = 1.0,
    [int]$MaxTokens        = 20000,
    [int]$DelaySeconds     = 0,
    [bool]$EnableThinking  = $true,
    [string]$Asignatura    = "",
    [string]$TipoEvaluacion= ""
)

$RepoRoot = Split-Path -Parent $PSScriptRoot
Set-Location $RepoRoot

if (-not $RunName)        { $RunName = "${Dataset}_B_${Model}" }
if (-not $Asignatura)     { $Asignatura = $Dataset }
if (-not $TipoEvaluacion) { $TipoEvaluacion = $Dataset }
$TempStr = $Temperature.ToString([System.Globalization.CultureInfo]::InvariantCulture)

$rubric = "data/pautas/$Dataset/rubrica.md"
$pauta  = "data/pautas/$Dataset/pauta.md"

$total = $Ids.Count
$idx = 0
$startTime = Get-Date
$failed = @()

Write-Host "==> Loop Escenario B (solo texto) - $total estudiantes | dataset=$Dataset" -ForegroundColor Cyan
Write-Host "    Modelo: $Model | Prompt: $Prompt | Run: $RunName" -ForegroundColor Cyan
Write-Host ""

foreach ($id in $Ids) {
    $idx++
    $sNNN = "{0:D3}" -f $id
    $txt  = "data/transcripciones/$Dataset/ID_$sNNN.md"
    $tag  = "${Dataset}_ID_$sNNN"

    Write-Host "[$idx/$total] === ID_$sNNN ===" -ForegroundColor Yellow

    if (-not (Test-Path $txt)) {
        Write-Host "  [SKIP] no existe transcripcion: $txt" -ForegroundColor Red
        $failed += "ID_$sNNN (no txt)"; continue
    }
    if (-not (Test-Path $rubric) -and -not (Test-Path $pauta)) {
        Write-Host "  [SKIP] falta rubrica y pauta en data/pautas/$Dataset/" -ForegroundColor Red
        $failed += "ID_$sNNN (no rubrica/pauta)"; continue
    }

    $argList = @(
        "run","python","experiments/run_experiment_B.py",
        "--transcription-text", $txt,
        "--analysis-model", $Model,
        "--temperature", $TempStr,
        "--max-tokens", "$MaxTokens",
        "--prompt", $Prompt,
        "--results-dir", "results/$Dataset",
        "--run-name", $RunName,
        "--experiment-id", "${RunName}_escenarioB",
        "--transcription-id", $tag,
        "--asignatura", $Asignatura,
        "--tipo-evaluacion", $TipoEvaluacion
    )
    if (Test-Path $rubric) { $argList += @("--rubric", $rubric) }
    if (Test-Path $pauta)  { $argList += @("--guidelines", $pauta) }
    if ($EnableThinking)   { $argList += "--enable-thinking" }

    uv @argList

    if ($LASTEXITCODE -ne 0) {
        Write-Host "  [WARN] ID_$sNNN exit code $LASTEXITCODE" -ForegroundColor Red
        $failed += "ID_$sNNN (exit $LASTEXITCODE)"
    }
    if ($idx -lt $total -and $DelaySeconds -gt 0) { Start-Sleep -Seconds $DelaySeconds }
}

$elapsed = (Get-Date) - $startTime
Write-Host ""
Write-Host "==> Listo. $total corridas en $($elapsed.ToString('hh\:mm\:ss'))" -ForegroundColor Green
Write-Host "==> Resultados: results/$Dataset/$RunName/" -ForegroundColor Green

if ($failed.Count -gt 0) {
    Write-Host ""
    Write-Host "==> Fallaron $($failed.Count):" -ForegroundColor Red
    $failed | ForEach-Object { Write-Host "    - $_" -ForegroundColor Red }
    exit 1
}
exit 0
