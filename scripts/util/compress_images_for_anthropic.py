"""Comprime PNG -> JPEG q=90 para usar imágenes con modelos Anthropic.

Motivo: la API de Anthropic Messages limita cada imagen a ~5 MB. Los escaneos
PNG originales pueden superar ese límite. Gemini/GPT aceptan PNG grandes;
Anthropic (Haiku/Sonnet) necesita estos JPEG.

Reglas (mantenerlas para validez experimental):
- Calidad **uniforme** para TODAS las imágenes (sin manipulación diferencial).
- Se preservan las dimensiones (NO se reescala); solo cambia el contenedor
  PNG -> JPEG.
- Estructura y nombres idénticos: por cada `<dir>/.../x.png` se escribe
  `<out>/.../x.jpg` respetando la jerarquía de carpetas.

Uso:
    # Comprime en el mismo lugar (el .jpg queda junto al .png):
    python scripts/util/compress_images_for_anthropic.py data/raw/demo

    # O a una carpeta de salida separada:
    python scripts/util/compress_images_for_anthropic.py data/raw/demo --out data/raw/demo_jpg --quality 90
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from PIL import Image

QUALITY = 90
WARN_MB = 5.0  # límite duro de Anthropic por imagen


def compress_dir(src_dir: Path, out_dir: Path, quality: int = QUALITY) -> None:
    if not src_dir.is_dir():
        sys.exit(f"[ERROR] no existe el directorio {src_dir}")

    pngs = sorted(p for p in src_dir.rglob("*") if p.suffix.lower() == ".png")
    if not pngs:
        sys.exit(f"[ERROR] no se encontraron PNG en {src_dir}")

    print(f"[INFO] {len(pngs)} PNG en {src_dir} -> JPEG q={quality} en {out_dir}")
    max_mb = 0.0
    over = []
    for i, png in enumerate(pngs, 1):
        rel = png.relative_to(src_dir).with_suffix(".jpg")
        out = out_dir / rel
        out.parent.mkdir(parents=True, exist_ok=True)
        with Image.open(png) as im:
            if im.mode != "RGB":  # JPEG no soporta alpha/paleta
                im = im.convert("RGB")
            im.save(out, "JPEG", quality=quality, optimize=True)
        mb = out.stat().st_size / 1e6
        max_mb = max(max_mb, mb)
        if mb >= WARN_MB:
            over.append((rel, mb))
        if i % 50 == 0 or i == len(pngs):
            print(f"  ... {i}/{len(pngs)}")

    print(f"[OK] {len(pngs)} JPEG escritos. Tamaño máximo: {max_mb:.2f} MB")
    if over:
        print(f"[WARN] {len(over)} imagen(es) >= {WARN_MB} MB (revisar):")
        for rel, mb in over:
            print(f"    {rel}  {mb:.2f} MB")
    else:
        print(f"[OK] todas < {WARN_MB} MB (compatibles con Anthropic).")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("src", help="carpeta con los PNG a comprimir (ej. data/raw/demo)")
    ap.add_argument("--out", default=None,
                    help="carpeta de salida (por defecto: la misma de entrada, el .jpg junto al .png)")
    ap.add_argument("--quality", type=int, default=QUALITY)
    args = ap.parse_args()
    src = Path(args.src)
    out = Path(args.out) if args.out else src
    compress_dir(src, out, args.quality)


if __name__ == "__main__":
    main()
