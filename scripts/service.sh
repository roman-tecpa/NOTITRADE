#!/data/data/com.termux/files/usr/bin/bash
set -e

RAIZ="$(cd "$(dirname "$0")/.." && pwd)"
SERVICIO="${PREFIX:-/data/data/com.termux/files/usr}/var/service/market-alerts"

mkdir -p "$SERVICIO"
cat > "$SERVICIO/run" << EOF
#!/data/data/com.termux/files/usr/bin/sh
exec 2>&1
termux-wake-lock
cd $RAIZ
source venv/bin/activate
exec python src/main.py
EOF
chmod +x "$SERVICIO/run"

if command -v sv >/dev/null 2>&1; then
    sv up market-alerts
    echo "Servicio market-alerts iniciado"
else
    echo "Instala termux-services y vuelve a ejecutar este script"
    echo "Archivo run creado en $SERVICIO/run"
fi
