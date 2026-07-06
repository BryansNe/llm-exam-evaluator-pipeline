# data/ground_truth/

Notas humanas de referencia (*ground truth*) para comparar contra las del LLM.
Son **opcionales**: solo se necesitan si quieres calcular métricas de acuerdo
(MAE, RMSE, Pearson, ICC, etc.) IA vs. humano.

## Organización

```
data/ground_truth/<dataset>/teacher_grades.csv
```

Puedes añadir más archivos según tus correctores (p. ej. `ta_grades.csv` para
una segunda fuente, o `rubrica_niveles.csv` con el nivel logrado por criterio).

## Formato sugerido

`teacher_grades.csv` con, como mínimo, el identificador del estudiante y el
puntaje total sobre 100:

```csv
student_id,score_total
ID_001,78
ID_002,64
```

El proyecto trabaja **siempre sobre /100** y no reescala a otras escalas. El
notebook `notebooks/analisis_resultados.ipynb` cruza estos puntajes con los del
modelo para la tabla resumen.
