# configs/

## `models.yaml`

Catálogo de los modelos LLM disponibles para el pipeline. Lo carga
`src/configs.py` (`load_models_yaml()` / `get_model("<model_id>")`).

### Esquema de cada entrada

Corresponde uno-a-uno con `src/models.py:LLMModel`:

```yaml
models:
  - provider: anthropic            # "google" | "openai" | "anthropic"
    model_id: claude-haiku-4-5-20251001   # id del modelo en el API del proveedor
    description: "Texto libre."
    is_thinking_model: true        # habilita modo extended thinking / reasoning
    available_reasoning_efforts: [low, medium, high]
    is_legacy: false               # true para ids históricos importados
    supports_images: true
    supports_audio: false
```

### Agregar un modelo

1. Añade una entrada nueva bajo `models:`.
2. Úsalo en código con `get_model("<model_id>")` o por CLI con
   `--analysis-model <model_id>`.
3. Si el provider es **nuevo** (no Google/OpenAI/Anthropic), agrega su método
   `_create_<provider>` en `src/llm_factory.py` y regístralo en el enum
   `Provider` de `src/models.py`.

> Las tarifas por modelo (para el cálculo de costo) viven aparte, en
> `src/pricing.py`.
