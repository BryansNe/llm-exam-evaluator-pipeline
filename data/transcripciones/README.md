# data/transcripciones/

Transcripciones en **Markdown** del desarrollo de cada estudiante. Las genera
la etapa 1 del pipeline (`experiments/run_transcription.py`) a partir de los
escaneos de `data/raw/`, o las puedes colocar a mano.

## Organización

```
data/transcripciones/<dataset>/ID_<NNN>.md
```

Ejemplo:

```
data/transcripciones/demo/
├── ID_001.md
├── ID_002.md
└── ...
```

## Uso

Son la entrada de los escenarios de análisis técnico que usan texto:

- **Escenario A** — transcripción + imágenes + rúbrica/pauta.
- **Escenario B** — solo transcripción + rúbrica/pauta.

Se pasan a los scripts con `--transcription-text data/transcripciones/<dataset>/ID_<NNN>.md`.
