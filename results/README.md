# results/

Salida del pipeline. **Cada corrida se persiste automáticamente** aquí; el
contenido está en `.gitignore` (solo se versionan este README y `.gitkeep`).

## Estructura por corrida

```
results/<dataset>/<run_name>/
├── records/
│   └── 0001_technical_analysis_T0.7_<modelo>.json   # record completo (Pydantic)
├── index.jsonl          # una línea por record (resumen indexable)
├── manifest.json        # metadatos de la corrida (params, timestamps)
└── experiment_log.jsonl # log con una línea por análisis (para cargar en pandas)
```

## Cómo se genera

Los scripts de `experiments/` escriben aquí. Para personalizar la ubicación:

```bash
python experiments/run_experiment_B.py --run-name mi_exp ...     # -> results/mi_exp/
python experiments/run_experiment_B.py --results-dir results/demo --run-name r1 ...
python experiments/run_experiment_B.py --no-save ...             # desactiva persistencia
```

## Cómo analizar

Abre `notebooks/analisis_resultados.ipynb`, apunta `RUN_DIR` a una carpeta de
corrida y obtén una tabla resumen por modelo/temperatura.
