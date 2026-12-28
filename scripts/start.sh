#!/data/data/com.termux/files/usr/bin/bash

RAIZ="$(cd "$(dirname "$0")/.." && pwd)"

if command -v termux-wake-lock >/dev/null 2>&1; then
    termux-wake-lock
fi

cd "$RAIZ"
source venv/bin/activate
mkdir -p logs data

nohup python src/main.py >> logs/system.log 2>&1 &

echo "Sistema iniciado en background. PID: $!"
echo "Ver logs: tail -f logs/system.log"
