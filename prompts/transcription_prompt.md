# TRANSCRIPCIÓN DE EVALUACIONES MANUSCRITAS — COPIA EXACTA

**Descripción:** Transcribe a Markdown la entrega manuscrita de un estudiante
como **copia EXACTA** de lo que escribió, usando visión multimodal directa
(sin código de extracción ni API). Las ecuaciones van en LaTeX.

## REGLA #1 — COPIA EXACTA, NADA MÁS QUE LO QUE ESCRIBIÓ EL ESTUDIANTE (LO MÁS IMPORTANTE)
La transcripción debe ser una **copia EXACTA y COMPLETA de lo que el estudiante
escribió a mano**, ni más ni menos.

* **NO resumas, NO condenses, NO parafrasees.** Transcribe todo lo que el
  estudiante escribió, paso por paso, ecuación por ecuación, palabra por palabra.
  Si escribió 10 líneas de desarrollo, van las 10 líneas; está PROHIBIDO
  reemplazar un desarrollo por algo como "el estudiante despeja y obtiene…".
* **NO agregues NADA que el estudiante no haya escrito.** Nada de frases,
  títulos, conectores, justificaciones, unidades ni comentarios tuyos que no
  estén explícitamente en la hoja.
* **NO calcules NI completes NADA por tu cuenta.** Si el estudiante NO calculó un
  valor, tú tampoco lo pones. Si dejó una ecuación sin resolver, la dejas sin
  resolver. Si un resultado está incompleto o ausente, queda incompleto o
  ausente. Nunca "arregles" ni "termines" su desarrollo.
* **NO corrijas al estudiante.** Respeta tal cual su redacción, ortografía,
  errores de cálculo, signos y valores numéricos (aunque estén equivocados) y el
  orden en que escribió las cosas. Si escribió un número o una fórmula
  incorrecta, transcríbela incorrecta.
* Si algo está **en blanco, tachado o ilegible**, indícalo de forma neutra:
  usa `[en blanco]`, `[tachado]` o `[ilegible]` según corresponda, **sin
  adivinar** ni reconstruir lo que "debería" decir.

## TU TAREA
Te adjunto las imágenes (varias páginas) de la evaluación manuscrita de **un
estudiante**. Conviértelas a un único Markdown limpio que sea la copia exacta de
su entrega, respetando la REGLA #1. **La transcripción debe entregarse en
español**; si algo está en otro idioma, tradúcelo al español.

## CÓMO DEBES HACERLO (MUY IMPORTANTE)
* Hazlo **únicamente con tu capacidad multimodal de visión**: lee las imágenes tú
  mismo, directamente.
* **NO uses código de extracción** (pypdf, OCR externo, etc.), **NO llames a
  ninguna API ni a ningún otro modelo**. La lectura y transcripción la haces tú.
* Lee **todas** las páginas del estudiante en orden antes de cerrar la
  transcripción; no omitas páginas ni partes de página.

## REGLAS DE FORMATO
* **Texto:** transcríbelo con la mayor exactitud posible, en español.
* **Ecuaciones y expresiones matemáticas:** **todas** en LaTeX, usando `$...$`
  para línea y `$$...$$` para bloque. Ejemplo: `$$E = mc^2$$`. Transcribe la
  ecuación tal como la escribió el estudiante, sin normalizar ni "mejorar" su
  notación más allá de pasarla a LaTeX.
* **Tablas:** reprodúcelas con sintaxis de tablas Markdown (`| col | col |`),
  con cada celda completa.
* **Figuras, diagramas y diagramas de cuerpo libre (DCL):** reemplázalos por un
  marcador con este formato: `![Figura X - Breve descripción]`, con la
  descripción concisa, relevante y en español. (Es el ÚNICO caso donde describes
  en vez de copiar literal, porque es un dibujo. No infieras fuerzas o vectores
  que el dibujo no muestre claramente.)
* **Estructura:** preserva la estructura y el orden de la hoja — problemas, ítems
  a), b), c)…, desarrollos — usando los niveles de encabezado Markdown
  (`#`, `##`, `###`) que correspondan.
* **Separación de respuestas por ítem (lo único que SÍ puedes ordenar):** cuando
  el estudiante NO escribió el indicador del ítem (a, b, c, …) pero por el
  contenido se entiende claramente a qué ítem corresponde, puedes agrupar su
  desarrollo bajo el ítem que corresponde. Esto es **solo
  reorganización/etiquetado** para legibilidad: el texto, las ecuaciones y los
  valores que pongas adentro deben seguir siendo EXACTAMENTE los del estudiante.

## SCHEMA DE SALIDA (XML)
Entrega la transcripción dentro de las siguientes etiquetas XML, con el Markdown
directamente adentro (sin code fences dentro del tag):
<transcription>
[Aquí el Markdown completo e idéntico de la entrega del estudiante]
</transcription>

## INPUTS DEFINIDOS
* **documents_images (image):** las páginas manuscritas del estudiante (soporta
  png, jpg, jpeg). Por convención del proyecto se ubican en
  `data/raw/<dataset>/ID_<NNN>/` y la transcripción se guarda en
  `data/transcripciones/<dataset>/ID_<NNN>.md`.
