# data/raw/

Escaneos **crudos** de las evaluaciones, tal como salen del escáner o de la
plataforma (PDF, PNG o JPG). Es la entrada de la etapa 1 (transcripción) y de
los escenarios que usan imágenes (A y C).

## Organización

```
data/raw/<dataset>/ID_<NNN>/page_<PPP>.jpg
```

Ejemplo:

```
data/raw/demo/
├── ID_001/
│   ├── page_003.jpg
│   ├── page_004.jpg
│   └── page_005.jpg
└── ID_002/
    └── ...
```

## Notas

- **Esta carpeta está en `.gitignore`** (`data/raw/`): los escaneos suelen ser
  pesados y/o contener datos personales, así que no se versionan.
- Anthropic limita las imágenes a ~5 MB en base64 (Gemini ~20 MB). Si usas
  modelos Anthropic con imágenes grandes, comprímelas a JPEG antes de correr
  (ver `scripts/util/compress_images_for_anthropic.py`).
