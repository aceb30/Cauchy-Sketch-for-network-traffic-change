# Cauchy-Sketch-for-network-traffic-change

## Reproducción

Desde la raíz del repositorio, con el entorno de Python activado:

```bash
./reproducir.sh
```

El script prepara las trazas MAWI de los días 25, 26 y 30 de enero de 2018 en `data/`.
La validación y la referencia exacta quedan en `resultados/`. Las campañas de la
Actividad 2 generan sus tablas y figuras en `~/actividad2-runs/actividad2_1/`
y `~/actividad2-runs/actividad2_2/`. Si alguno de esos directorios ya existe,
el script se detiene antes de ejecutar la validación. Para otra ejecución,
defina `ACTIVIDAD2_DIR` con una ruta fuera del repositorio.

Consulte las dependencias, los parámetros y el análisis sin trazas en la
[guía de la Actividad 2](actividad2/README.md).
