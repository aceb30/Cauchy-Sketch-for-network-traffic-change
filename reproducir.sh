#!/usr/bin/env bash
# Reproduce la validación de la Actividad 1 y las dos campañas de la Actividad 2.
# Las tablas, figuras y mediciones de cada ejecución quedan en ACTIVIDAD2_DIR.
set -euo pipefail

# Resolver las rutas de entrada desde el repositorio, aun si se invoca desde otro lugar.
cd -- "$(dirname -- "${BASH_SOURCE[0]}")"
trace="data/201801261400.bin"

# Usar almacenamiento externo al repositorio para las particiones de la referencia
# exacta. Crear una carpeta nueva evita sobrescribir una campaña anterior.
if [[ -n "${ACTIVIDAD2_DIR:-}" ]]; then
    run_dir=$(realpath -m -- "$ACTIVIDAD2_DIR")
else
    run_dir=$(mktemp -d -- "$HOME/cauchy-reproduccion.XXXXXX")
fi
if [[ "$run_dir" == "$PWD" || "$run_dir" == "$PWD/"* ]]; then
    echo "ACTIVIDAD2_DIR debe quedar fuera del repositorio." >&2
    exit 1
fi
mkdir -p -- "$(dirname -- "$run_dir")"
if [[ -n "${ACTIVIDAD2_DIR:-}" ]]; then
    mkdir -- "$run_dir"
fi
echo "Resultados de esta ejecución en $run_dir"

# Las trazas binarias existentes se reutilizan. Las demás se descargan y convierten.
bash preparar_trazas.sh 201801251400 201801261400 201801301400

# Actividad 1. Compilar con los parámetros originales y conservar las salidas.
activity1="$run_dir/resultados"
mkdir -- "$activity1"
g++ -O3 -march=native -std=c++17 cauchy_cli.cpp -o "$activity1/cauchy_cli"
g++ -O3 -march=native -std=c++17 exact_ref.cpp -o "$activity1/exact_ref"
python3 -B validar_sketch.py --cli "$activity1/cauchy_cli" --trace "$trace" \
    --out-dir "$activity1" --k 512 --B 4096 --T 10 --sigma 42
"$activity1/exact_ref" --trace "$trace" --T 10 > "$activity1/referencia_exacta.csv"

# Los ejecutores generan las tablas y figuras de cada actividad. La comparación
# entre días usa la serie de minutos consecutivos obtenida en esta misma ejecución.
python3 -B actividad2/run_activity21.py --out "$run_dir/actividad2_1"
python3 -B actividad2/run_activity22.py --out "$run_dir/actividad2_2" \
    --activity21 "$run_dir/actividad2_1"

# Análisis adicional de protocolos de las capturas IPv4 completas.
python3 -B actividad2/run_activity22.py --global-protocols-only --out "$run_dir/actividad2_2"

echo "Reproducción completa. Resultados en $run_dir"
