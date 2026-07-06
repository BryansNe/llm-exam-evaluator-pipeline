# data/

Carpeta **única** con todos los datos de entrada del pipeline. Toda la
información que se le inyecta al sistema (escaneos, transcripciones, rúbricas y
notas humanas) vive aquí, organizada por tipo y luego por *dataset*.

> El repositorio se publica **vacío de datos**: solo se versiona la estructura
> (`.gitkeep`) y estos READMEs. Los datos reales los aporta cada usuario.

## Estructura

```
data/
├── raw/             # Escaneos crudos de las evaluaciones (PDF/PNG/JPG)
├── transcripciones/ # Transcripciones generadas por la etapa 1 (Markdown)
├── pautas/          # Rúbricas y pautas de corrección (PDF/MD/TXT)
└── ground_truth/    # Notas humanas de referencia (CSV/XLSX)
```

## Convención de nombres

Dentro de cada tipo, los datos se agrupan por **dataset** (el conjunto que
estás evaluando, p. ej. `demo`, `evaluacion_01`). Los scripts de `scripts/`
reciben ese nombre con el parámetro `-Dataset` y esperan esta convención:

| Tipo | Ruta esperada |
|---|---|
| Imágenes crudas | `data/raw/<dataset>/ID_<NNN>/page_<PPP>.jpg` |
| Transcripción   | `data/transcripciones/<dataset>/ID_<NNN>.md` |
| Rúbrica         | `data/pautas/<dataset>/rubrica.md` |
| Pauta           | `data/pautas/<dataset>/pauta.md` |
| Notas humanas   | `data/ground_truth/<dataset>/teacher_grades.csv` |

Donde `<NNN>` es el identificador del estudiante (`001`, `002`, …) y `<PPP>` el
número de página (`003`, `004`, …). Puedes adaptar la convención: los scripts
construyen las rutas a partir de estos parámetros, así que basta con ajustar
el runner si usas otro esquema.

## Cómo poblar

1. Copia los escaneos a `data/raw/<dataset>/...`.
2. Copia rúbrica y pauta a `data/pautas/<dataset>/`.
3. Genera las transcripciones con `experiments/run_transcription.py`
   (quedan en `data/transcripciones/<dataset>/`).
4. Si tienes notas humanas para comparar, ponlas en
   `data/ground_truth/<dataset>/`.

Los archivos colocados aquí no se modifican durante las corridas: el pipeline
solo lee de `data/` y escribe en `results/`.
