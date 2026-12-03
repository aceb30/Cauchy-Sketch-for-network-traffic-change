# Sketch de Cauchy para cambios de tráfico en MAWI

Proyecto de Tópicos en Grandes Volúmenes de Datos. Los experimentos comparan frecuencias de paquetes por IP de destino.

## Entorno

Las campañas requieren Linux little-endian, GNU C++ con soporte C++20 y util-linux (`findmnt`, `lscpu`). El script usa Bash y herramientas compatibles con coreutils (`realpath`, `mktemp`). La descarga y conversión usan `curl` y `zcat` (gzip). Las versiones registradas para las campañas son GCC 15.2.0, Python 3.14.4, NumPy 2.5.5, pandas 3.1.1, SciPy 1.18.1 y Matplotlib 3.11.2. Las versiones comprobadas para las herramientas son Bash 5.3.9, curl 8.18.0, gzip 1.14, util-linux 2.41.3 y uutils coreutils 0.10.0. Son versiones de referencia del entorno usado.

```bash
python3 -m venv .venv
source .venv/bin/activate
python3 -m pip install numpy==2.5.5 pandas==3.1.1 scipy==1.18.1 matplotlib==3.11.2
# Dependencias para abrir el cuaderno y mostrar las tablas
python3 -m pip install jupyterlab==4.6.6 ipykernel==7.4.0 Jinja2==3.1.6
```

## Trazas

Las tres capturas corresponden a las 14:00 JST (05:00 UTC) en samplepoint-F. Cada binario contiene registros IPv4 little-endian de 24 bytes. Mantenga las trazas fuera de Git.

| Captura MAWI | Ubicación del binario |
|---|---|
| [25 de enero de 2018](https://mawi.wide.ad.jp/mawi/samplepoint-F/2018/201801251400.pcap.gz) | `data/201801251400.bin` |
| [26 de enero de 2018](https://mawi.wide.ad.jp/mawi/samplepoint-F/2018/201801261400.pcap.gz) | `data/201801261400.bin` |
| [30 de enero de 2018](https://mawi.wide.ad.jp/mawi/samplepoint-F/2018/201801301400.pcap.gz) | `data/201801301400.bin` |

Desde la raíz, el siguiente comando compila el conversor, descarga y convierte las capturas que falten. Si dispone del binario en la ruta indicada, lo reutiliza.

```bash
bash preparar_trazas.sh 201801251400 201801261400 201801301400
```

Los destinos anonimizados se tratan como etiquetas de cada captura. La correspondencia entre días queda limitada por la anonimización diaria. [Preguntas frecuentes de MAWI](https://mawi.wide.ad.jp/mawi/faq.html).

## Reproducción completa

Desde la raíz, con el entorno de Python activado:

```bash
./reproducir.sh
```

El script prepara los binarios MAWI y compila los programas de la Actividad 1 con `g++ -O3 -march=native -std=c++17`. Genera `resultados/validacion.txt`, `resultados/validacion.json` y `resultados/referencia_exacta.csv` dentro de la carpeta de la ejecución. Usa el día 26, `T=10` s, `k=512`, semilla 42 y `B=4096` frente a `B=0`. En el entorno verificado, la validación tomó unos 50 s y la referencia exacta unos 25 s. Después compila con C++20 y ejecuta las campañas, incluidas sus tablas y figuras, en `actividad2_1/` y `actividad2_2/`.

La carpeta de ejecución se imprime al inicio y, por defecto, queda en `~/cauchy-reproduccion.XXXXXX` con un sufijo generado. Para elegirla, defina `ACTIVIDAD2_DIR` con una ruta nueva fuera del repositorio, en un disco con al menos 5 GB libres para las particiones temporales de 2.2, además del espacio de las trazas. Ejemplo:

```bash
ACTIVIDAD2_DIR="$HOME/actividad2-runs/entrega" ./reproducir.sh
```

## Programas y scripts

| Archivo | Función |
|---|---|
| `pcap2bin.cpp`, `preparar_trazas.sh` | Convierten capturas a registros IPv4 binarios y preparan las trazas que falten. |
| `cauchySketch.hpp`, `cache.hpp` | Implementan el sketch y el caché de reemplazo directo. |
| `cauchy_cli.cpp`, `validar_sketch.py` | Verifican pesos, determinismo, una IP contra un sketch vacío y equivalencia con y sin caché. |
| `exact_ref.cpp` | Calcula por conteo hash `N_q`, `L_q` y el cambio normalizado de intervalos consecutivos. |
| `test_ref.cpp`, `test_cache.cpp` | Muestran los valores de referencia del enunciado y la equivalencia por coordenada con un caché pequeño. |
| `reproducir.sh` | Ejecuta la validación, la referencia, ambas campañas y la extensión de protocolos globales. |
| `actividad2/consecutive_intervals.cpp` | Calcula sketches por intervalo, mide la memoria de la referencia hash y ejecuta los benchmarks de caché. |
| `actividad2/day_trace.hpp`, `actividad2/global_protocols.cpp` | Comparten el lector de registros con la comparación entre días y cuentan protocolos en las trazas completas. |
| `actividad2/compare_days.cpp` | Guarda los sketches, calcula distancias exactas y caracteriza los destinos principales por protocolo y puerto. |
| `actividad2/run_activity21.py`, `actividad2/run_activity22.py` | Compilan, ejecutan y registran las campañas, luego generan las tablas y figuras. |
| `actividad2/analysis_activity21.py`, `actividad2/analysis_activity22.py` | Validan mediciones guardadas y regeneran tablas y figuras sin leer trazas. |
| `actividad2/analysis.ipynb`, `actividad2/package_results.py` | Presentan ambas actividades y preparan los resultados portátiles. |

## Campañas por separado

Con el entorno de Python activado, ejecute desde la raíz. Use directorios nuevos y en disco. La segunda campaña usa las observaciones del día 26 de la primera. Para ejecutar solo la Actividad 2.2, omita `--activity21` y se usará el paquete de la Actividad 2.1.

```bash
python3 -B actividad2/run_activity21.py --out "$HOME/actividad2-runs/actividad2_1"
python3 -B actividad2/run_activity22.py --out "$HOME/actividad2-runs/actividad2_2" \
  --activity21 "$HOME/actividad2-runs/actividad2_1"
```

- **2.1.** Día 26, $T \in \{10,30,60,120\}$ s, $k \in \{32,128,512\}$ y semillas 42, 123, 456, 789 y 2026. En la evaluación de precisión se usa $B=4096$. Los benchmarks fijan $T=60$ s, $k=512$ y semilla 42. Comparan $B \in \{0,256,4096,65536\}$ en el primer intervalo y las tres capacidades con caché en todos los intervalos cerrados. La memoria del sketch cuenta dos vectores de `double` y el arreglo de caché. La referencia mide la memoria solicitada por dos mapas hash mediante un asignador instrumentado.
- **2.2.** Días 25/26 y 26/30 con $T=60$ s, $k=512$, $B=4096$, semilla común 42 y semilla alternativa 123 en el día 26. Cada captura usa su primer paquete como origen temporal. Se comparan ventanas cerradas comunes. Para las trazas completas se suman todos los sketches, incluido el último tras vaciar el caché. El análisis de protocolos y puertos cubre las diez etiquetas de mayor aporte en el contraste 26/30. Para las particiones temporales de conteo exacto, reserve al menos 5 GB libres con estas trazas.

**Tiempos medidos.** Reserve del orden de una hora para ambas campañas, más descarga y conversión si faltan binarios. En 2.1, las pasadas de conteo y memoria sumaron 98,4 s. Cada semilla tardó entre 293,7 y 337,4 s con tres trabajadores concurrentes. Los benchmarks secuenciales sumaron 1.295,0 s. Los tiempos por proceso se guardan en `*.time.json`. En 2.2, el recorrido por intervalos tardó 1.356,57 s, la fusión exacta 18,26 s y la caracterización 19,58 s, según `days_manifest.json`. Los tiempos acumulados por proceso de 2.1 no estiman la duración de la fase paralela.

## Cuaderno y resultados guardados

```bash
jupyter lab actividad2/analysis.ipynb
```

Abra el cuaderno con el kernel del entorno y ejecute todas las celdas. Con `RUN_EXPERIMENTS = False` y `RUN_GLOBAL_PROTOCOLS = False`, el cuaderno carga tablas y figuras de `actividad2/results/` sin trazas ni compilador. El paquete conserva mediciones, manifiestos, tiempos y 48 figuras en PNG y PDF.

Para volver a medir desde el cuaderno, active `RUN_EXPERIMENTS` y seleccione `RUN_ACTIVITY_21`, `RUN_ACTIVITY_22` o ambas. Revise las rutas externas de salida en la celda de configuración. Si ejecuta solo 2.2, usa 2.1 guardada como referencia. Para repetir solo el conteo global, deje `RUN_EXPERIMENTS = False` y active `RUN_GLOBAL_PROTOCOLS`. Las tablas nuevas se escriben en `GLOBAL_RESULTS_DIR`.

## Reproducir solo el conteo global de protocolos IPv4

Desde la raíz, con las tres trazas binarias ya preparadas:

```bash
python3 -B actividad2/run_activity22.py --global-protocols-only --out "$HOME/actividad2-runs/protocolos_globales"
```

Este modo requiere Python y GNU C++20. Lee cada traza hasta el fin, incluido el intervalo abierto final, y valida los totales de los días 25, 26 y 30. Escribe `protocolos_globales.csv` y `proporcion_protocolos_globales.csv` con seis decimales en los porcentajes. Una división por cero se indica como `Indefinido`. El comando imprime el tiempo del recorrido y el tiempo total. También admite `--trace-dir` para ubicar las trazas en otro directorio.

## Regenerar tablas y figuras sin trazas

Para regenerar las tablas y figuras a partir de los paquetes en directorios separados:

```bash
python3 -B actividad2/analysis_activity21.py actividad2/results/actividad2_1 \
  --out /tmp/actividad2_1_figuras
python3 -B actividad2/analysis_activity22.py actividad2/results/actividad2_2 \
  --out /tmp/actividad2_2_figuras
```

Los análisis también admiten una campaña externa como entrada. Al omitir `--out`, escriben las tablas derivadas y las figuras en el directorio de entrada. Los paquetes incluyen 15 pares PNG/PDF para 2.1 y 33 para 2.2. Los resultados globales se regeneran con su comando específico.

## Empaquetar una campaña completa

En un repositorio cuyo destino correspondiente todavía esté libre:

```bash
python3 -B actividad2/package_results.py --activity 2.1 "$HOME/actividad2-runs/actividad2_1"
python3 -B actividad2/package_results.py --activity 2.2 "$HOME/actividad2-runs/actividad2_2"
```

El empaquetador copia una lista explícita de mediciones, tablas, figuras y metadatos a `actividad2/results/`. Rechaza un destino existente y excluye trazas, binarios y archivos temporales. Para 2.2, `--derived` permite seleccionar tablas y figuras exportadas por separado a partir de la misma campaña.
