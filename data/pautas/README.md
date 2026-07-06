# data/pautas/

Material de corrección oficial de cada evaluación: **rúbrica** (criterios y
puntajes) y **pauta** (solución esperada). Se aceptan PDF, Markdown o TXT, pero
**Markdown es preferible** porque preserva tablas y jerarquía.

## Organización

```
data/pautas/<dataset>/rubrica.md
data/pautas/<dataset>/pauta.md
```

Ejemplo:

```
data/pautas/demo/
├── rubrica.md
└── pauta.md
```

## Convertir PDF → Markdown

El pipeline acepta PDF directamente, pero puedes convertir a Markdown con un
LLM multimodal:

```python
from src.configs import get_model
from src.converters import pdf_to_markdown

llm = get_model("gemini-2.5-flash")
md = pdf_to_markdown("data/pautas/demo/rubrica.pdf", llm_model=llm)
open("data/pautas/demo/rubrica.md", "w", encoding="utf-8").write(md)
```

## Uso

Se pasan a los scripts de análisis con `--rubric` y `--guidelines`. Son
opcionales por separado, pero se recomienda entregar al menos uno.
