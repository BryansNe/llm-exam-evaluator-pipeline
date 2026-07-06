# LLM-EXAM-EVALUATOR

Pipeline en Python para **transcribir y evaluar evaluaciones académicas
manuscritas con modelos de lenguaje grandes (LLMs)**, y
comparar los puntajes de la IA contra los de revisores humanos.

Está pensado para **iterar experimentos desde código**: variar prompts, modelos
y temperaturas, persistir cada corrida y analizar los resultados, sin levantar
ningún servidor web.

---

## 1. Qué hace

El pipeline opera en tres etapas (las dos últimas son independientes entre sí):

1. **Transcripción** — convierte una evaluación escaneada (PDF/imagen) en texto
   estructurado (Markdown + LaTeX) usando un LLM multimodal.
2. **Análisis técnico** — produce un análisis criterio-por-criterio con un
   puntaje final sobre 100, usando una de **tres configuraciones de input**
   (Escenarios A/B/C):
   - **Escenario A** — transcripción + imágenes + rúbrica/pauta.
   - **Escenario B** — solo transcripción + rúbrica/pauta (línea base).
   - **Escenario C** — solo imágenes + rúbrica/pauta (sin transcripción).
3. **Scoring** — extrae el puntaje numérico del análisis (la extracción puede fallar, auditar con algun modelo de IA)

---

## 2. Requisitos

* **Python 3.11+**
* **[uv](https://docs.astral.sh/uv/)** para gestión de dependencias y venv
  (`pip install uv` si no lo tienes).
* **API keys**
---

## 3. Instalación

```bash
# 1. Crea el venv e instala las dependencias
uv sync

# 2. Configura las API keys
cp .env.example .env        # Windows: copy .env.example .env
#    edita .env y pega tus claves
```

Extras opcionales:

```bash
uv sync --extra notebooks   # Jupyter, para notebooks/analisis_resultados.ipynb
uv sync --extra stats       # pingouin, para ICC(2,1) en src/scoring.py
uv sync --extra dev         # pytest
```

> ⚠️ Nunca subas `.env` a git — ya está en `.gitignore`.

---

## 4. Datos de entrada

Todos los datos que se le inyectan al pipeline viven en una **única carpeta
`data/`**, organizada por tipo y luego por *dataset* (el conjunto que evalúas,
p. ej. `demo`):

```
data/
├── raw/             # escaneos crudos (PDF/PNG/JPG)        -> data/raw/<dataset>/ID_<NNN>/
├── transcripciones/ # transcripciones en Markdown          -> data/transcripciones/<dataset>/ID_<NNN>.md
├── pautas/          # rúbricas y pautas                     -> data/pautas/<dataset>/rubrica.md, pauta.md
└── ground_truth/    # notas humanas (opcional)             -> data/ground_truth/<dataset>/teacher_grades.csv
```

El repositorio se publica **sin datos**: solo la estructura y un README por
carpeta. Detalle de la convención de nombres en [data/README.md](data/README.md).

---

## 5. Uso

### 5.1 Por línea de comandos (un script por etapa/escenario)

Los scripts CLI están en `experiments/`:

| Script | Etapa / Escenario |
|---|---|
| `run_transcription.py` | Etapa 1 — transcripción |
| `run_experiment_A.py`  | Análisis A (transcripción + imágenes) |
| `run_experiment_B.py`  | Análisis B (solo transcripción) |
| `run_experiment_C.py`  | Análisis C (solo imágenes) |

Smoke test sin gastar tokens:

```bash
uv run python experiments/run_transcription.py --mock --run-name smoke_t
```

Ejemplo de análisis (Escenario B):

```bash
uv run python experiments/run_experiment_B.py \
    --transcription-text data/transcripciones/demo/ID_001.md \
    --rubric data/pautas/demo/rubrica.md \
    --guidelines data/pautas/demo/pauta.md \
    --analysis-model claude-haiku-4-5-20251001 \
    --temperature 0.7 \
    --run-name demo_B
```

### 5.2 Por lote (PowerShell)

Los runners de `scripts/` aplican una etapa sobre muchos estudiantes de un
dataset, leyendo de `data/` y escribiendo en `results/`:

```powershell
# 1) Transcribir
.\scripts\run_loop_transcription.ps1 -Dataset demo -Ids (1..10)
# 2) Evaluar (Escenario B)
.\scripts\run_loop_B.ps1 -Dataset demo -Ids (1..10) -Model claude-haiku-4-5-20251001
```

Parámetros y convenciones en [scripts/README.md](scripts/README.md).

### 5.3 Desde código Python

```python
from src.pipeline import analyze
from src.configs import get_model
from src.services.prompt_service import PromptRepository
from src.store import RunStore
from src.models import PromptType

repo = PromptRepository(); repo.load_dir("prompts/")
prompt = repo.list_prompts(prompt_type=PromptType.TECHNICAL_ANALYSIS)[0]
llm = get_model("claude-haiku-4-5-20251001")

with open("data/transcripciones/demo/ID_001.md", encoding="utf-8") as f:
    transcripcion = f.read()

with RunStore("results/demo/exp_temp", manifest={"hipotesis": "barrido T"}) as store:
    for temp in [0.0, 0.5, 1.0]:
        rec = analyze(
            llm_model=llm, base_prompt=prompt,
            target_text=transcripcion,
            rubric="data/pautas/demo/rubrica.md",
            temperature=temp,
        )
        store.save(rec)
```

---

## 6. Dónde van los resultados

Cada corrida se persiste en `results/<dataset>/<run_name>/` (carpeta ignorada
por git salvo el README):

```
results/<dataset>/<run_name>/
├── records/
│   └── 0001_technical_analysis_T0.7_<modelo>.json   # record completo (Pydantic)
├── index.jsonl          # una línea por record
├── manifest.json        # metadatos de la corrida
└── experiment_log.jsonl # una línea por análisis (cargar en pandas)
```

Para analizar una corrida, abre [notebooks/analisis_resultados.ipynb](notebooks/analisis_resultados.ipynb),
apunta `RUN_DIR` a la carpeta de la corrida y ejecuta: obtienes una tabla
resumen por modelo/temperatura/escenario.

---

## 7. Estructura del repo

```
evaluaLLM-core/
├── README.md
├── .env.example                # plantilla de variables de entorno
├── pyproject.toml / uv.lock    # dependencias (uv)
├── src/                        # toda la lógica del pipeline
│   ├── models.py               #   modelos Pydantic
│   ├── configs.py              #   carga configs/models.yaml
│   ├── pipeline.py             #   API de alto nivel (transcribe / analyze)
│   ├── llm_factory.py          #   factory de LLMs por provider
│   ├── files.py                #   extracción de texto (PDF/MD/TXT)
│   ├── converters.py           #   PDF -> Markdown con LLM
│   ├── scoring.py              #   extractores de puntaje + métricas IA vs humano
│   ├── metrics.py              #   métricas agregadas para notebooks
│   ├── store.py                #   persistencia (JSON + JSONL)
│   ├── experiment_log.py       #   log JSONL + helpers de costo/idioma/criterios
│   ├── pricing.py              #   tarifas USD/Mtok por modelo
│   ├── encryption/             #   Fernet (opcional)
│   ├── strategies/             #   Strategy pattern (análisis / transcripción)
│   ├── services/               #   orquestación de cada etapa
│   ├── importers/              #   importador de records legacy (CLI)
│   └── scripts/                #   utilidades de mantenimiento (re-pricing)
├── prompts/                    # prompts en Markdown (ver prompts/README.md)
├── data/                       # datos de entrada (ver data/README.md)
├── configs/
│   └── models.yaml             # catálogo de modelos LLM
├── experiments/                # scripts CLI (uno por etapa/escenario)
├── scripts/                    # runners por lote (PowerShell) + utilidades
├── notebooks/                  # analisis_resultados.ipynb (tabla resumen)
├── results/                    # salida de las corridas (gitignored)
└── tests/                      # smoke tests
```

---

## 8. Extender

### 8.1 Agregar un modelo

Edita `configs/models.yaml` (ver [configs/README.md](configs/README.md)) y úsalo
con `get_model("<model_id>")`. Si el provider es nuevo (no Google/OpenAI/
Anthropic), agrega su método en `src/llm_factory.py`.

### 8.2 Agregar un prompt

Crea un `.md` en `prompts/` con el formato documentado en
[prompts/README.md](prompts/README.md).

---

## 9. Licencia

MIT. (Si publicas el repo, añade un archivo `LICENSE` con el titular de copyright
que prefieras.)
