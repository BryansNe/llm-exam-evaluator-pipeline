# scripts/

Runners en PowerShell que aplican el pipeline en **lote** sobre un conjunto de
estudiantes, más utilidades. Cada runner es genérico y parametrizado: lee de la
carpeta unificada `data/` y escribe en `results/<dataset>/`.

## Runners por lote

| Script | Etapa / Escenario | Lee de `data/` | Llama a |
|---|---|---|---|
| `run_loop_transcription.ps1` | Etapa 1 — transcripción | `raw/` | `experiments/run_transcription.py` |
| `run_loop_A.ps1` | Análisis A (texto + imágenes) | `transcripciones/`, `raw/`, `pautas/` | `experiments/run_experiment_A.py` |
| `run_loop_B.ps1` | Análisis B (solo texto) | `transcripciones/`, `pautas/` | `experiments/run_experiment_B.py` |
| `run_loop_C.ps1` | Análisis C (solo imágenes) | `raw/`, `pautas/` | `experiments/run_experiment_C.py` |

### Parámetros comunes

| Parámetro | Default | Descripción |
|---|---|---|
| `-Dataset` | `demo` | Nombre del conjunto dentro de `data/` (y de `results/`). |
| `-Ids` | `(1..1)` | IDs de estudiantes a procesar, p. ej. `(1..10)` o `3,7,15`. |
| `-Model` | según script | `model_id` del catálogo `configs/models.yaml`. |
| `-Prompt` | según escenario | Nombre del prompt en `prompts/`. |
| `-RunName` | autogenerado | Nombre de la corrida → `results/<Dataset>/<RunName>/`. |
| `-Temperature` | `1.0` (analítico) / `0.3` (transcripción) | Temperatura del modelo. |
| `-MaxTokens` | `20000` | Tope de tokens de salida. |
| `-EnableThinking` | `$true` | Activa el modo *thinking* / reasoning. |
| `-DelaySeconds` | `0` | Pausa entre estudiantes (para *rate limits*). |

### Convención de rutas (ver `data/README.md`)

```
data/raw/<Dataset>/ID_<NNN>/*.{jpg,jpeg,png}   # imágenes
data/transcripciones/<Dataset>/ID_<NNN>.md     # transcripción
data/pautas/<Dataset>/rubrica.md               # rúbrica  (opcional)
data/pautas/<Dataset>/pauta.md                 # pauta    (opcional)
results/<Dataset>/<RunName>/                    # salida
```

### Ejemplo de flujo completo

```powershell
# 1) Transcribir los primeros 10 estudiantes del dataset "demo"
.\scripts\run_loop_transcription.ps1 -Dataset demo -Ids (1..10)

# 2) Evaluar (escenario B, solo texto) con un modelo
.\scripts\run_loop_B.ps1 -Dataset demo -Ids (1..10) -Model claude-haiku-4-5-20251001

# 3) Analizar resultados en notebooks/analisis_resultados.ipynb (RUN_DIR = results/demo/<run>)
```

## Utilidades (`util/`)

| Script | Para qué |
|---|---|
| `util/compress_images_for_anthropic.py` | Convierte PNG → JPEG q=90 para respetar el límite de ~5 MB/imagen de Anthropic. |
| `util/reparse_logs.py` | Re-extrae `parsed_score_total` de `experiment_log.jsonl` tras cambiar el extractor (sin re-llamar al LLM). |
