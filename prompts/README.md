# prompts/

Esta carpeta contiene los prompts del proyecto **evaluaLLM-core**. Desde la
versión actual el formato preferido es **Markdown** (.md), pero `PromptRepository`
también soporta YAML y JSON por compatibilidad.

## Formato Markdown (recomendado)

Cada `.md` se parsea en un objeto `Prompt` con esta estructura de secciones
(case-insensitive, tildes opcionales):

```markdown
# Título del prompt

**Descripción:** texto corto opcional.
**Tipo:** transcription | technical_analysis | other         (opcional)

## BACKGROUND
Texto que va a `<background>` en el system prompt.

## CONTEXTO
Texto que va a `<context>`.

## INSTRUCCIONES
* Una instrucción por bullet.
* Otra instrucción.

## SCHEMA DE SALIDA (XML)
Texto del schema (XML o JSON). Va a `<output_instructions>`.

## EJEMPLOS DE OUTPUT
(opcional) Ejemplos completos.

## INPUTS DEFINIDOS
* **identifier (type):** descripción.
```

## Inyección de inputs: Modo 1 (placeholders) vs Modo 2 (auto-inyección)

El análisis técnico necesita 3 datos: **transcripción**, **rúbrica** y **pauta**.
El motor (`LangChainAnalysisStrategy`) los puede inyectar de dos formas según
cómo escribas tu prompt:

### Modo 1 — Placeholders explícitos (recomendado)

**Cuándo se activa:** cuando declaras el input en `## INPUTS DEFINIDOS` **y**
escribes el placeholder `{{identifier}}` en BACKGROUND, CONTEXTO o INSTRUCCIONES.

**Qué hace el motor:** reemplaza el placeholder en el `system_prompt` por el
contenido real, **en el lugar exacto donde lo pusiste**. El `user_content`
queda vacío (o solo con la transcripción si no se declaró).

**Identifiers reconocidos:**

| identifier               | placeholder                  | viene de               |
|--------------------------|------------------------------|------------------------|
| `transcription`          | `{{transcription}}`          | `target_text` / `source_record` |
| `input_text`             | `{{input_text}}`             | igual que el anterior (alias legacy) |
| `reviewed_technical_analysis` | `{{reviewed_technical_analysis}}` | igual (alias para feedback loop) |
| `rubric`                 | `{{rubric}}`                 | parámetro `rubric=` de `analyze()` |
| `evaluation_guidelines`  | `{{evaluation_guidelines}}`  | parámetro `guidelines=` de `analyze()` |

**Ejemplo:** así está escrito hoy `prompts/analisis_tecnico_prompt_texto.md`:

```markdown
## CONTEXTO
A continuación se entregan los TRES insumos oficiales:

### Transcripción del desarrollo del estudiante
{{transcription}}

### Rúbrica oficial
{{rubric}}

### Pauta de corrección
{{evaluation_guidelines}}

## INPUTS DEFINIDOS
* **transcription (text):** Transcripción en Markdown del estudiante.
* **rubric (document):** Rúbrica oficial.
* **evaluation_guidelines (document):** Pauta de corrección.
```

**Ventajas:**
- Tú controlas el orden y la posición exacta de cada insumo dentro del prompt.
- Permite intercalar narrativa entre los datos ("ahora viene la rúbrica, léela
  con atención antes de continuar...").
- El prompt es human-readable: al leerlo tal cual sabes qué espera el modelo.

### Modo 2 — Auto-inyección (fallback)

**Cuándo se activa:** cuando NO declaras el identifier en `## INPUTS DEFINIDOS`
o cuando lo declaras pero no usas el placeholder `{{...}}` en el cuerpo.

**Qué hace el motor:** anexa los datos al final del `user_content` como
bloques XML:

```xml
<inputs>
  <input>
  # Target Text (transcripción)
  ...contenido...
  </input>
  <input>
  # RUBRIC / CRITERIA (rubrica.md)
  ...contenido...
  </input>
  <input>
  # ADDITIONAL GUIDELINES (pauta.md)
  ...contenido...
  </input>
</inputs>
```

**Cuándo conviene:** prompts simples donde no necesitas controlar la posición
de los inputs (p.ej., un evaluador genérico que solo dice "evalúa esto contra
la rúbrica").

### Salvaguarda automática

Si declaras `{{rubric}}` pero olvidas pasar `--rubric` por CLI (o `rubric=` en
`analyze()`), el placeholder NO se filtra al LLM como sintaxis cruda: el motor
lo reemplaza por `[INPUT 'rubric' NO PROVISTO]`, lo que es visible en debug.

**Tipo se infiere** del nombre del archivo si no se declara:
- `transcription_*.md` o que contenga "transcripcion" → `transcription`
- `analisis*.md`, `analysis*.md`, "tecnic", "technical" → `technical_analysis`
- Cualquier otro → `other`

El título del H1 también se usa como heurística (ej: "ANÁLISIS TÉCNICO ..." → `technical_analysis`).
Si quieres ser explícito, agrega `**Tipo:** technical_analysis` al inicio.

## Cómo se cargan en código

```python
from src.services.prompt_service import PromptRepository
from src.models import PromptType

repo = PromptRepository()
n = repo.load_dir("prompts/")        # carga .md/.yaml/.yml/.json (ignora README.md)
print(f"Cargados {n} prompts")

prompt_t = repo.list_prompts(prompt_type=PromptType.TRANSCRIPTION)[0]
prompt_a = repo.list_prompts(prompt_type=PromptType.TECHNICAL_ANALYSIS)[0]
```

## Tip importante para `scoring`

Si usas `RegexScoreExtractor` o `TotalScoreExtractor` para extraer el puntaje
del análisis técnico, el prompt debe forzar el formato de salida. El prompt
CoT del proyecto ya lo hace incluyendo:

```xml
<propuesta_calificacion>
  Total: puntaje obtenido / puntaje máximo.
</propuesta_calificacion>
```

Esto permite que `TotalScoreExtractor(scale=(0, 100))` recupere automáticamente
el puntaje. **El proyecto trabaja siempre sobre /100 y NO se reescala** a otras
escalas (ej. 1-7 chilena): si la rúbrica entrega `Total: 78 / 100`, el extractor
devuelve `78.0` directo. Mantén el formato `Total: X / 100` en el prompt para
que el extractor funcione sin tocar parámetros.

## Formato YAML/JSON (alternativo)

Además de Markdown, `PromptRepository` carga prompts en YAML o JSON con la
estructura de [src/models.py](../src/models.py)::Prompt:

```yaml
id: 1
title: "Transcripción de evaluación"
type: transcription            # transcription | technical_analysis | other
description: "..."
is_public: true

background:
  - "Eres un asistente especializado en..."

context:
  - "Las evaluaciones provienen de un curso de ciencias..."

instructions:
  - "Transcribe en Markdown."
  - "Usa LaTeX para todas las fórmulas."

output_format: xml             # xml | json
output_instructions:
  - "Envuelve el resultado en <transcription>...</transcription>"

inputs:
  - identifier: transcription
    type: image
    description: "Imagen escaneada de la evaluación"
    is_optional: false

outputs:
  - name: transcription
    description: "Texto transcrito en Markdown"
    required: true
```

Se cargan igual que los `.md`:

```python
from src.services.prompt_service import PromptRepository

repo = PromptRepository()
repo.load_dir("prompts/")    # carga .md/.yaml/.yml/.json (ignora README.md)
```

## Importante

* La etapa de *feedback* al estudiante está deshabilitada en esta versión:
  `PromptRepository.load_dir()` filtra los prompts `type='feedback'` por defecto
  (`skip_feedback=True`).
* Los prompts `type='other'` se conservan tal cual.
