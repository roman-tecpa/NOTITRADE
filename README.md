# README.md — Sistema de Alertas de Mercado con Sentimiento Social (Despliegue en Termux)

## 1. Objetivo del sistema

Construir un sistema que monitoree **tres fuentes de información** —calendario económico, noticias de empresas y sentimiento social— y envíe **alertas accionables por Telegram** cuando detecte eventos que puedan afectar el precio o la volatilidad de activos de interés.

El sistema **no predice precios con certeza**. Su función es avisar: *"esto está pasando, esto significa, este es el riesgo"*. La decisión de operar la toma el usuario.

---

## 2. Qué hace el sistema (las tres preguntas que responde)

El sistema trata de avisar de tres cosas, en orden de confiabilidad decreciente:

### 2.1 ¿Qué precios probablemente suban?
**Señal:** evento positivo confirmado + sentimiento social positivo + sin eventos negativos en ventana reciente.
- Lanzamiento de nuevo producto con buena recepción
- Resultados financieros mejores de lo esperado
- Alianzas, expansiones, inversión anunciada
- Sentimiento social positivo sostenido (no solo un pico)

**Nivel de confianza:** medio. El sistema avisa *"hay catalizador positivo"*, no *"va a subir"*.

### 2.2 ¿Qué empresas probablemente caigan?
**Señal:** evento negativo + sentimiento social negativo + volumen de discusión anómalo.
- Escándalos, despidos, boicots, demandas
- Restricciones de uso, cambios de política controvertidos (caso Anthropic/DeClaude)
- Controversias de marca (caso Ferrero/Farmacias Guadalajara)
- Resultados financieros malos o guidance débil

**Nivel de confianza:** medio-alto para volatilidad, bajo para dirección. El sistema avisa *"hay riesgo de caída a corto plazo"*.

### 2.3 ¿Qué empresas, después de caer y estar bajas, van a volver a subir?
**Señal:** empresa en watchlist + caída reciente + sentimiento social negativo **que empieza a revertirse** + ausencia de eventos negativos nuevos + noticias de fondo positivas.
- El sistema compara el sentimiento actual contra el promedio histórico de la empresa
- Detecta "piso" cuando el volumen de discusión negativa baja y aparecen menciones positivas
- Avisa *"posible reversión"*, no *"compra ahora"*

**Nivel de confianza:** bajo. Esta es la señal más especulativa. El sistema solo avisa *"las condiciones para una reversión empiezan a darse"*, nunca *"va a subir"*.

> **Nota importante:** estas tres señales son **alertas de contexto**, no recomendaciones de inversión. El sistema nunca dice "compra" ni "vende". Dice "esto está pasando" y "esto es lo que la gente está diciendo al respecto".

---

## 3. Alcance

### Lo que el sistema SÍ hace
- Captura eventos macroeconómicos de alta importancia (Fed, CPI, nóminas no agrícolas)
- Captura noticias de empresas en una watchlist (lanzamientos, resultados, escándalos, despidos, boicots)
- Monitorea sentimiento social (Reddit, foros, RSS de noticias) con palabras clave por empresa
- Detecta **anomalías**: aumento repentino de volumen de discusión + sentimiento negativo
- Detecta **posibles reversiones**: caída reciente + sentimiento negativo que se desacelera
- Envía un resumen diario por Telegram a las 07:00, 15:00 y 19:00 (hora de Ciudad de México)
- Evita señales duplicadas dentro del resumen

### Lo que el sistema NO hace
- No predice dirección de precios con certeza
- No genera señales de compra/venta
- No ejecuta operaciones
- No garantiza rentabilidad

---

## 4. Arquitectura (diseñada para Termux en celular viejo)

```
┌─────────────────────────────────────────────────────────────┐
│                     CAPA DE DATOS                            │
│  ┌──────────────┐  ┌──────────────┐  ┌──────────────────┐  │
│  │ Calendario   │  │ Noticias de  │  │ Sentimiento      │  │
│  │ económico    │  │ empresas     │  │ social (Reddit)  │  │
│  └──────┬───────┘  └──────┬───────┘  └────────┬─────────┘  │
└─────────┼─────────────────┼───────────────────┼────────────┘
          │                 │                   │
          ▼                 ▼                   ▼
┌─────────────────────────────────────────────────────────────┐
│                  CAPA DE NORMALIZACIÓN                       │
│  Esquema común: {id, tipo, empresa, titulo, descripcion,    │
│  hora, importancia, sentimiento, fuente, url}               │
└─────────────────────────┬───────────────────────────────────┘
                          ▼
┌─────────────────────────────────────────────────────────────┐
│                    MOTOR DE REGLAS                           │
│  Regla 1: Macro alta importancia → agenda del resumen       │
│  Regla 2: Evento de empresa futuro → agenda del resumen     │
│  Regla 3: Evento negro → se guarda para el resumen          │
│  Regla 4: Anomalía social → se guarda para el resumen       │
│  Regla 5: Posible reversión → se guarda para el resumen     │
│  Regla 6: Deduplicación por identificador                   │
└─────────────────────────┬───────────────────────────────────┘
                          ▼
┌─────────────────────────────────────────────────────────────┐
│                   CAPA DE NOTIFICACIÓN                       │
│              Telegram Bot API (sendMessage)                  │
│         Resumen 07:00, 15:00 y 19:00 (hora México)          │
│         Formato HTML · Prioridad · disable_notification     │
└─────────────────────────────────────────────────────────────┘
```

### Consideraciones específicas para Termux (celular viejo)

| Restricción | Implicación | Mitigación |
|---|---|---|
| RAM limitada (1–2 GB) | No cargar modelos de sentimiento pesados | Usar VADER (ligero) + reglas por palabras clave; `pysentimiento` solo si hay RAM |
| CPU lenta | Evitar transformers, evitar scraping pesado | Usar RSS en lugar de scraping HTML cuando sea posible |
| Batería | No correr cada minuto | Ciclo cada 5–10 minutos; usar `termux-wake-lock` |
| Almacenamiento | No guardar históricos enormes | SQLite con limpieza automática (borrar > 30 días) |
| Red inestable | Fallos de conexión frecuentes | Reintentos con backoff; logs de error |
| Android mata procesos | El scheduler muere | `termux-wake-lock` + `sv` (runit) o `crond` |
| Sin root | No se puede instalar todo | Usar paquetes de Termux (`pkg install`) |

---

## 5. Estructura de archivos del proyecto

```
TRADING/
├── README.md
├── requirements.txt
├── .env.example
├── .gitignore
├── config/
│   ├── watchlist.yaml
│   ├── keywords.yaml
│   ├── rules.yaml
│   └── sources.yaml
├── src/
│   ├── main.py
│   ├── config_loader.py
│   ├── models.py
│   ├── collectors/
│   │   ├── calendar.py
│   │   ├── company_news.py
│   │   └── social.py
│   ├── sentiment/
│   │   ├── analyzer.py
│   │   ├── anomaly.py
│   │   └── reversal.py
│   ├── rules/
│   │   └── engine.py
│   ├── notifier/
│   │   ├── resumen.py
│   │   └── telegram.py
│   └── storage/
│       ├── dedup.py
│       ├── resumen.py
│       └── history.py
├── scripts/
│   ├── setup_termux.sh
│   ├── start.sh
│   └── service.sh
├── logs/
│   └── .gitkeep
└── tests/
    ├── test_rules.py
    ├── test_sentiment.py
    ├── test_reversal.py
    ├── test_resumen.py
    └── test_telegram.py
```

---

## 6. Esquema común de eventos (`models.py`)

```python
from dataclasses import dataclass
from datetime import datetime
from typing import Optional, Literal

@dataclass
class Event:
    id: str
    tipo: Literal["macro", "empresa", "social"]
    empresa: Optional[str]
    titulo: str
    descripcion: str
    hora_evento: datetime
    importancia: Literal["alta", "media", "baja"]
    sentimiento: Optional[float]
    fuente: str
    url: Optional[str]
    metadata: dict
```

---

## 7. Configuración (YAML)

Los archivos por defecto están en `config/`:

- `watchlist.yaml`: empresas, aliases y seguimiento de reversión
- `keywords.yaml`: palabras clave globales y por empresa
- `rules.yaml`: umbrales, horarios del resumen y retención
- `sources.yaml`: calendario, RSS y Reddit

Twitter/X y TikTok quedan deshabilitados: requieren API de pago o scraping frágil, poco adecuados para Termux.

---

## 8. Lógica del motor de reglas (`rules/engine.py`)

1. **Macro alta importancia:** aviso si faltan entre 25 y 35 minutos.
2. **Evento de empresa:** aviso si faltan entre 20 y 28 horas.
3. **Evento negro:** aviso inmediato si el texto contiene palabras clave negativas.
4. **Anomalía social:** volumen ≥ 3× el promedio histórico y sentimiento promedio < -0.3.
5. **Posible reversión:** sentimiento de 7 días < -0.2, mejora ≥ 0.15 en 24 h y sin eventos negros nuevos.
6. **Deduplicación:** cada señal se guarda una sola vez por identificador. Las señales detectadas de noche también entran al siguiente resumen.

---

## 9. Análisis de sentimiento (`sentiment/analyzer.py`)

En Termux se usa **VADER** más ajuste por palabras clave en español. `pysentimiento` solo se contempla si hay más de 2 GB de RAM libre; no forma parte de `requirements.txt`.

---

## 10. Detección de anomalías y reversiones

- `sentiment/anomaly.py`: compara el volumen de la ventana actual contra el promedio histórico.
- `sentiment/reversal.py`: exige caída de sentimiento, mejora reciente y ausencia de eventos negros.

---

## 11. Notificador de Telegram (`notifier/telegram.py`)

Usa `TELEGRAM_BOT_TOKEN` y `TELEGRAM_CHAT_ID`. Los mensajes van en HTML. Con `DRY_RUN=true` o `--dry-run` se imprimen en consola y no se envían.

`notifier/resumen.py` arma un único mensaje con las señales acumuladas desde el último resumen del día anterior (19:00 de ayer). Incluye la agenda de las próximas 24 horas, eventos negativos, catalizadores positivos, anomalías sociales, posibles reversiones y las empresas más comentadas. Los horarios se configuran en la sección `resumen` de `config/rules.yaml`, con zona `America/Mexico_City`.

---

## 12. Deduplicación e histórico (`storage/`)

- `resumen.db`: señales guardadas y resúmenes ya enviados.
- `history.db`: eventos de los últimos 30 días para anomalías y reversiones.

---

## 13. Scheduler (`main.py`)

Cada ciclo recolecta las tres fuentes, guarda el histórico y registra las señales detectadas sin enviarlas. El intervalo por defecto es 5 minutos.

Cuando llega uno de los horarios del resumen, el siguiente ciclo lo envía. Si el sistema estuvo apagado o falló el envío, se intenta de nuevo durante los 60 minutos posteriores al horario.

```bash
python src/main.py
python src/main.py --once
python src/main.py --dry-run --once
python src/main.py --resumen
python src/main.py --test-telegram
```

---

## 14. Variables de entorno (`.env.example`)

Copia `.env.example` a `.env` y completa tokens. Nunca subas `.env` al repositorio.

---

## 15. Dependencias (`requirements.txt`)

```
requests>=2.31
python-dotenv>=1.0
schedule>=1.2
pyyaml>=6.0
vaderSentiment>=3.3
praw>=7.7
feedparser>=6.0
beautifulsoup4>=4.12
lxml>=4.9
tzdata>=2024.1
pytest>=8.0
```

`pysentimiento` y `transformers` no están incluidos: consumen demasiada RAM en un celular viejo.

---

## 16. Despliegue en Termux (paso a paso)

### 16.1 Instalación base en Termux

```bash
pkg update && pkg upgrade -y
pkg install -y python python-pip git sqlite termux-api cronie

# Copia este proyecto a ~/market-alerts o clónalo ahí
mkdir -p ~/market-alerts
# (copiar los archivos del proyecto aquí)
cd ~/market-alerts

python -m venv venv
source venv/bin/activate
pip install --upgrade pip
pip install -r requirements.txt

cp .env.example .env
nano .env
```

### 16.2 Script de instalación

```bash
bash scripts/setup_termux.sh
```

### 16.3 Arranque con wake-lock

```bash
bash scripts/start.sh
```

### 16.4 Servicio runit (opcional)

```bash
pkg install termux-services
bash scripts/service.sh
```

### 16.5 Verificación

```bash
ps aux | grep main.py
tail -f logs/system.log
python src/main.py --test-telegram
python src/main.py --dry-run --once
pytest
```

En Windows, para desarrollo:

```powershell
python -m venv venv
.\venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
copy .env.example .env
python src/main.py --dry-run --once
python -m pytest
```

---

## 17. Pruebas (`tests/`)

- `test_rules.py`: cada regla dispara en su ventana y no dispara fuera de ella
- `test_sentiment.py`: textos negativos devuelven score < -0.3
- `test_reversal.py`: la reversión exige caída, mejora y ausencia de eventos negros
- `test_telegram.py`: `requests.post` se mockea y se verifica el payload
- `test_resumen.py`: horarios en hora de México, un solo envío por horario y tamaño del mensaje

```bash
python -m pytest
```

---

## 18. Criterios de aceptación

- [ ] Envía un único resumen por Telegram alrededor de las 07:00, 15:00 y 19:00 (hora de México)
- [ ] Incluye los próximos eventos macro de alta importancia y eventos futuros de empresas
- [ ] Detecta un aumento de volumen social + sentimiento negativo y lo incluye en el resumen
- [ ] Detecta posible reversión (caída + mejora de sentimiento) y la incluye en el resumen
- [ ] No repite la misma señal ni el mismo resumen
- [ ] No envía mensajes fuera de los horarios programados
- [ ] Los mensajes de Telegram son legibles con formato HTML
- [ ] El sistema corre cada 5 minutos sin intervención manual en Termux
- [ ] `termux-wake-lock` evita que Android mate el proceso
- [ ] Los logs se escriben en `logs/system.log`
- [ ] El histórico se limpia automáticamente a los 30 días
- [ ] Las pruebas unitarias pasan (`pytest`)

---

## 19. Uso local rápido

1. Completa `.env` con el token del bot y el chat id.
2. Ajusta `config/watchlist.yaml` y `config/keywords.yaml`.
3. Ejecuta `python src/main.py --dry-run --once` para ver el resumen sin enviarlo.
4. Cuando el formato sea correcto, deja el scheduler activo. Usa `python src/main.py --resumen` si quieres recibir uno en el momento.

Reddit puede leerse sin credenciales mediante el JSON público o el RSS. Algunas redes bloquean esas rutas con 403/429. Si configuras `REDDIT_CLIENT_ID` y `REDDIT_CLIENT_SECRET`, el collector usa PRAW, que es la vía más estable.

---

## 20. Limitaciones conocidas

1. **No predice precios**: el sistema avisa de eventos y sentimiento, no de direcciones.
2. **Scraping frágil**: TikTok y Twitter/X cambian su estructura frecuentemente; Reddit es más estable.
3. **Sentimiento en español**: VADER es inglés; las reglas por palabras clave son aproximadas.
4. **Cobertura limitada**: el monitoreo social depende de las fuentes configuradas; no cubre todos los foros.
5. **Falsos positivos**: palabras clave pueden activar alertas en contextos no relacionados; requiere ajuste manual.
6. **Rate limits**: Telegram permite ~30 msg/seg; con alertas personales es suficiente.
7. **Calendario económico**: Investing.com no tiene API oficial; el scraping puede romperse. Hay un respaldo con el JSON semanal de Forex Factory.
8. **Termux**: Android puede matar el proceso aunque haya `wake-lock`; el servicio runit es más robusto pero requiere `termux-services`.
9. **Batería**: el ciclo cada 5 minutos consume batería; considerar ciclo cada 10–15 minutos si el celular está en uso.
10. **La señal de "posible reversión" es especulativa**: requiere caída + mejora de sentimiento + ausencia de eventos negros, pero no garantiza que la reversión ocurra.
11. **RAM, procesos y red en Termux**: un celular viejo puede quedarse sin memoria, perder Wi-Fi o que Android cierre Python en segundo plano. Revisa `logs/system.log` si dejan de llegar los resúmenes.

---

## 21. Advertencia final

Este sistema es una **herramienta de monitoreo y recordatorio**, no un asesor financiero. Las alertas de sentimiento social indican **riesgo de volatilidad**, no dirección de precios. El caso Ferrero (boicot por despido) y el caso Anthropic (restricción de uso de modelos) muestran que el sentimiento negativo puede afectar la reputación y el precio a corto plazo, pero **no determina el resultado de la inversión**. La señal de "posible reversión" es la más especulativa de todas: el sistema avisa *"las condiciones para una reversión empiezan a darse"*, nunca *"va a subir"*. La decisión final de operar es responsabilidad del usuario.

---

**Versión:** 1.0
**Fecha:** 2026-12-28
**Plataforma objetivo:** Termux en Android (celular viejo como miniservidor)
**Licencia:** Uso personal
