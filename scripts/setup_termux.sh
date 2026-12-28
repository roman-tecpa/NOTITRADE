#!/data/data/com.termux/files/usr/bin/bash
set -e

RAIZ="$(cd "$(dirname "$0")/.." && pwd)"

echo "=== Instalando dependencias del sistema ==="
pkg update -y
pkg install -y python python-pip git sqlite termux-api cronie

echo "=== Creando entorno virtual ==="
cd "$RAIZ"
python -m venv venv
source venv/bin/activate

echo "=== Instalando dependencias Python ==="
pip install --upgrade pip
pip install -r requirements.txt

echo "=== Configurando .env ==="
if [ ! -f .env ]; then
    cp .env.example .env
    echo "Edita .env con tus tokens antes de continuar"
fi

mkdir -p logs data

echo "=== Configurando cron ==="
crontab -l 2>/dev/null | grep -v "market-alerts" | grep -v "$RAIZ" > /tmp/cron.tmp || true
echo "*/5 * * * * cd $RAIZ && source venv/bin/activate && python src/main.py --once >> logs/cron.log 2>&1" >> /tmp/cron.tmp
crontab /tmp/cron.tmp

echo "=== Listo. Ejecuta: bash scripts/start.sh ==="
