# Actividad 2 · Cambios de tráfico con sketches de Cauchy

Se estima la distancia $L_1$ entre frecuencias de paquetes por IP de destino. La Actividad 2.1 compara intervalos consecutivos de una captura. La Actividad 2.2 compara ventanas correspondientes y capturas completas de distintos días. Ambas contrastan el sketch con conteos exactos.

## Archivos

| Archivo | Función |
|---|---|
| `consecutive_intervals.cpp` | Calcula sketches por intervalo, mide la memoria de la referencia hash y ejecuta los benchmarks de caché. |
| `compare_days.cpp` | Guarda los sketches, calcula distancias exactas y caracteriza los destinos principales por protocolo y puerto. |
| `run_activity21.py`, `run_activity22.py` | Compilan, ejecutan y registran las campañas, luego generan las tablas y figuras. |
| `analysis_activity21.py`, `analysis_activity22.py` | Validan mediciones guardadas y regeneran tablas y figuras sin leer trazas. |
| `analysis.ipynb`, `package_results.py` | Presentan ambas actividades y preparan los resultados portátiles. |

Los programas usan `cauchySketch.hpp` y `cache.hpp` de la raíz. La referencia exacta para ventanas consecutivas está en `exact_ref.cpp`. La validación de la Actividad 1 está en `validar_sketch.py` y `cauchy_cli.cpp`.

## Entorno y trazas

Para ejecutar las campañas se requiere Linux little-endian, GNU C++20 y util-linux (`findmnt`, `lscpu`). La preparación de trazas usa Bash, `curl` y `zcat`. El entorno registrado fue GCC 15.2.0, Python 3.14.4, NumPy 2.5.5, pandas 3.1.1, SciPy 1.18.1 y Matplotlib 3.11.2. Para el cuaderno se requiere JupyterLab, ipykernel y Jinja2 para presentar tablas. Los manifiestos guardan las versiones y tiempos de cada campaña.

Desde la raíz, prepare los archivos `data/201801251400.bin`, `data/201801261400.bin` y `data/201801301400.bin` con el conversor del proyecto. Las capturas corresponden a las 14:00 JST (05:00 UTC) en el punto samplepoint-F. [Archivo MAWI de enero de 2018](https://mawi.wide.ad.jp/mawi/samplepoint-F/2018/).

```bash
bash preparar_trazas.sh 201801251400 201801261400 201801301400
```

Cada binario contiene registros IPv4 de 24 bytes. Ambos ejecutores abren las trazas en modo lectura. Los identificadores anonimizados se interpretan como etiquetas de las capturas. La correspondencia de una etiqueta entre días queda limitada por la anonimización diaria. Las frecuencias de puerto describen los registros observados. [Preguntas frecuentes de MAWI](https://mawi.wide.ad.jp/mawi/faq.html).

## Reproducir las campañas

Con el entorno de Python activado, ejecute desde la raíz. Use directorios nuevos y en disco. La segunda campaña usa las observaciones del día 26 de la primera. Para ejecutar solo la Actividad 2.2, omita `--activity21` y se usará el paquete de la Actividad 2.1.

```bash
python3 -B actividad2/run_activity21.py --out "$HOME/actividad2-runs/actividad2_1"
python3 -B actividad2/run_activity22.py --out "$HOME/actividad2-runs/actividad2_2" \
  --activity21 "$HOME/actividad2-runs/actividad2_1"
```

- **2.1.** Día 26, $T \in \{10,30,60,120\}$ s, $k \in \{32,128,512\}$ y semillas 42, 123, 456, 789 y 2026. En la evaluación de precisión se usa $B=4096$. Los benchmarks fijan $T=60$ s, $k=512$ y semilla 42. Comparan $B \in \{0,256,4096,65536\}$ en el primer intervalo y las tres capacidades con caché en todos los intervalos cerrados. La memoria del sketch cuenta dos vectores de `double` y el arreglo de caché. La referencia mide la memoria solicitada por dos mapas hash mediante un asignador instrumentado.
- **2.2.** Días 25/26 y 26/30 con $T=60$ s, $k=512$, $B=4096$, semilla común 42 y semilla alternativa 123 en el día 26. Cada captura usa su primer paquete como origen temporal. Se comparan ventanas cerradas comunes. Para las trazas completas se suman todos los sketches, incluido el último tras vaciar el caché. El análisis de protocolos y puertos cubre las diez etiquetas de mayor aporte en el contraste 26/30. Para las particiones temporales de conteo exacto, reserve al menos 5 GB libres con estas trazas.

**Tiempos medidos.** En 2.1, las pasadas de conteo y memoria sumaron 98,4 s. Cada semilla tardó entre 293,7 y 337,4 s con tres trabajadores concurrentes. Los benchmarks secuenciales sumaron 1.295,0 s. Los tiempos por proceso se guardan en `*.time.json`. En 2.2, el recorrido por intervalos tardó 1.356,57 s, la fusión exacta 18,26 s y la caracterización 19,58 s, según `days_manifest.json`. Los tiempos acumulados por proceso de 2.1 no estiman la duración de la fase paralela.

## Consultar y regenerar resultados sin trazas

```bash
jupyter lab actividad2/analysis.ipynb
```

Seleccione el kernel del entorno y ejecute todas las celdas. Con `RUN_EXPERIMENTS = False`, el cuaderno lee exclusivamente los paquetes de `actividad2/results/`, que conservan mediciones, manifiestos, tiempos, tablas y las 48 figuras en PNG y PDF. Para reproducir una actividad desde el cuaderno, active `RUN_EXPERIMENTS` y solo el indicador de la actividad correspondiente.

Para regenerar las tablas y figuras a partir de los paquetes en directorios separados:

```bash
python3 -B actividad2/analysis_activity21.py actividad2/results/actividad2_1 \
  --out /tmp/actividad2_1_figuras
python3 -B actividad2/analysis_activity22.py actividad2/results/actividad2_2 \
  --out /tmp/actividad2_2_figuras
```

Los análisis también admiten una campaña externa como entrada. Al omitir `--out`, escriben las tablas derivadas y las figuras en el directorio de entrada. Los paquetes incluyen 15 pares PNG/PDF para 2.1 y 33 para 2.2. Los gráficos combinados de 2.2 son `dias_intervalos`, `dias_trazas_completas`, `dias_y_minutos`, `dias_semillas`, `dias_aportes_ip_25_26`, `dias_aportes_ip` (26/30) y `dias_protocolos_puertos`. Los acompañan paneles individuales y los resúmenes gráficos `dias_y_minutos_media`, `dias_semillas_error` y `dias_protocolos_absolutos`.

## Empaquetar una campaña completa

En un repositorio cuyo destino correspondiente todavía esté libre:

```bash
python3 -B actividad2/package_results.py --activity 2.1 "$HOME/actividad2-runs/actividad2_1"
python3 -B actividad2/package_results.py --activity 2.2 "$HOME/actividad2-runs/actividad2_2"
```

El empaquetador copia una lista explícita de mediciones, tablas, figuras y metadatos a `actividad2/results/`. Rechaza un destino existente y excluye trazas, binarios y archivos temporales. Para 2.2, `--derived` permite seleccionar tablas y figuras exportadas por separado a partir de la misma campaña.
