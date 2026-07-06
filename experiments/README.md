# experiments/

Scripts CLI ejecutables, **uno por etapa/escenario** del pipeline. Toman las
rutas por argumento, así que sirven tanto para una corrida puntual como
invocados en lote desde `scripts/`.

| Script | Etapa / Escenario | Inputs principales |
|---|---|---|
| `run_transcription.py` | Etapa 1 — transcripción | `--files` (PDF/imagen) |
| `run_experiment_A.py`  | Análisis A | `--transcription-text` + `--images` + rúbrica/pauta |
| `run_experiment_B.py`  | Análisis B | `--transcription-text` + rúbrica/pauta (sin imágenes) |
| `run_experiment_C.py`  | Análisis C | `--images` + rúbrica/pauta (sin transcripción) |

## Flags comunes

| Flag | Descripción |
|---|---|
| `--analysis-model` / `--transcription-model` | `model_id` del catálogo `configs/models.yaml`. |
| `--prompt` | Título o nombre de archivo del prompt en `prompts/`. |
| `--temperature`, `--max-tokens` | Parámetros de muestreo. |
| `--enable-thinking`, `--reasoning-effort` | Modo *thinking* / reasoning del modelo. |
| `--results-dir`, `--run-name` | Dónde persistir → `results/<results-dir>/<run-name>/`. |
| `--no-save` | Desactiva la persistencia. |
| `--list-models` | Lista los modelos del catálogo y sale. |
| `--mock` (solo transcripción) | Genera una salida simulada sin llamar al LLM. |

## Persistencia

Cada corrida deja:

```
results/<...>/<run_name>/
├── records/0001_*.json   # record completo (Pydantic dump)
├── index.jsonl           # una línea por record
├── manifest.json         # metadatos (params, timestamps)
└── experiment_log.jsonl  # una línea por análisis (para pandas)
```

## Smoke test sin tokens

```bash
uv run python experiments/run_transcription.py --mock --run-name smoke_t
```

Verifica que la persistencia y el catálogo de modelos están bien configurados
sin gastar API. Los ejemplos de uso completos están en el docstring de cada
script y en el [README raíz](../README.md).
