#!/bin/bash
# Genera variantes/<cid>.json feed a feed con un techo de memoria.
#
# Por que asi: lanzar los 169 de una tacada en un solo proceso acumula memoria y, en una VM de
# 3,9 GB sin swap, se lleva por delante el gateway y el navegador. Aqui cada feed es un proceso
# nuevo (la memoria se libera al terminar) y el proceso no puede pasar de MEM_MAX.
#
#   ./corre_variantes.sh            # todos los que falten
#   ./corre_variantes.sh 896 933    # solo esos
set -u
cd "$(dirname "$0")" || exit 1

MEM_MAX_KB=1100000      # techo por proceso (1,1 GB de espacio virtual)
MEM_MIN_MB=450          # si queda menos RAM libre que esto, espera
LOG=/tmp/variantes.log

if [ $# -gt 0 ]; then
  CIDS="$*"
else
  CIDS=$(python3 - <<'EOF'
import json, os
m = json.load(open('data/manifiesto.json'))
print(" ".join(str(f["conjunto"]) for f in m
      if not os.path.exists(f"variantes/{f['conjunto']}.json")))
EOF
)
fi

total=$(echo $CIDS | wc -w)
echo "[$(date +%H:%M:%S)] $total feeds por hacer" | tee -a "$LOG"
n=0
for cid in $CIDS; do
  libre=$(awk '/MemAvailable/{print int($2/1024)}' /proc/meminfo)
  while [ "$libre" -lt "$MEM_MIN_MB" ]; do
    echo "[$(date +%H:%M:%S)] RAM libre ${libre} MB, espero 20 s" | tee -a "$LOG"
    sleep 20
    libre=$(awk '/MemAvailable/{print int($2/1024)}' /proc/meminfo)
  done
  n=$((n + 1))
  (
    ulimit -v $MEM_MAX_KB
    nice -n 19 python3 variantes.py "$cid"
  ) >> "$LOG" 2>&1
  rc=$?
  if [ $rc -ne 0 ]; then
    echo "[$(date +%H:%M:%S)] $cid fallo (rc=$rc)" | tee -a "$LOG"
  fi
  if [ $((n % 10)) -eq 0 ]; then
    echo "[$(date +%H:%M:%S)] $n/$total · RAM libre $(awk '/MemAvailable/{print int($2/1024)}' /proc/meminfo) MB" | tee -a "$LOG"
  fi
  sleep 1
done
echo "[$(date +%H:%M:%S)] fin: $(ls variantes | wc -l) feeds" | tee -a "$LOG"
