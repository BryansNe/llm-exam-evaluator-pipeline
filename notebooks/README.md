# notebooks/

## `analisis_resultados.ipynb`

Notebook genérico y mínimo para revisar **una corrida** del pipeline. No está
atado a ningún dataset: apuntas `RUN_DIR` a cualquier carpeta
`results/<dataset>/<run>/` y obtienes:

1. La carga de `experiment_log.jsonl` a un `DataFrame` de pandas.
2. Una **tabla resumen** por modelo / temperatura / escenario (n, score medio,
   costo USD, tokens medios).
3. (Opcional) Si la corrida incluyó notas humanas (`data/ground_truth/`), una
   tabla de acuerdo vs. ground truth (sesgo medio y MAE por modelo).

### Requisitos

```bash
uv sync --extra notebooks
```

Luego abre el notebook con Jupyter (`uv run jupyter lab`) o desde tu IDE, edita
la variable `RUN_DIR` y ejecuta todas las celdas.

### Notas

- Solo depende de `pandas` (ya está en las dependencias base).
- Si quieres análisis estadístico más avanzado (ICC, Bland-Altman, ANOVA),
  amplíalo a partir de las columnas del log; el esquema completo de
  `experiment_log.jsonl` está documentado en `src/experiment_log.py`.
