# Lab3_PD · Toma de pedidos por WhatsApp · NovaDistribuidora

Aplicación con modelos de lenguaje que convierte los mensajes informales de los tenderos en
pedidos estructurados y verificables: líneas con precio, descuento y subtotal, total, fecha
de entrega, sustituciones, pendientes, estado y un mensaje de confirmación, sin inventar
productos, precios ni condiciones. LangChain + OpenRouter, FastAPI, MLflow y Docker.

```
mensajes ─► LLM (salida estructurada: operaciones con SKUs del catálogo)
         ─► negocio.py (todas las reglas de politicas.md, con código probado) ─► pedido
         └─ trazas de cada solicitud en MLflow
```

Decisiones, alternativas y la elección del modelo: [DECISIONES.md](DECISIONES.md).

## Levantar el producto

Requisitos: Docker Desktop y una clave de [OpenRouter](https://openrouter.ai).

```bash
git clone https://github.com/Rodricsls/Lab3_PD.git && cd Lab3_PD
cp .env.example .env        # poner OPENROUTER_API_KEY; el modelo entregado ya está indicado
```

1. Colocar los **archivos publicados en el GES** en **`datos_publicados/`**, conservando su
   estructura: `datos_publicados/datos/*.parquet`, `datos_publicados/politicas.md`,
   `datos_publicados/catalogo_problemas.md` y `datos_publicados/ejemplos/mensajes_dev.jsonl`.
2. Levantar:

   ```bash
   docker compose up -d --build
   ```

| Servicio | URL |
|---|---|
| API (documentación interactiva) | <http://localhost:8000/docs> |
| MLflow (trazas y evaluaciones) | <http://localhost:5000> |

`GET /health` responde `ok` cuando todo funciona y `degradado` con el `motivo` si MLflow no
está disponible (la API sigue respondiendo).

```bash
curl -X POST localhost:8000/v1/pedidos/interpretar -H "content-type: application/json" -d '{
  "cliente_id": "C001", "fecha_hora": "2026-11-23T15:20",
  "mensajes": ["Buenas, mándeme 2 fardos de kola 600, una caja de aceite", "y 48 latas de energía max"]}'
```

```json
{"cliente_id": "C001", "estado": "requiere_revision",
 "lineas": [{"sku": "B01", "cantidad": 2, "precio_unitario": 120.0, "descuento_pct": 0, "subtotal": 240.0},
            {"sku": "B11", "cantidad": 4, "precio_unitario": 150.0, "descuento_pct": 0, "subtotal": 600.0}],
 "total": 840.0, "fecha_entrega": "2026-11-26", "sustituciones": [],
 "pendientes": [{"motivo": "producto_ambiguo", "texto": "una caja de aceite", "opciones": ["A06", "A07"]}],
 "motivos_revision": ["producto_ambiguo"],
 "mensaje_cliente": "¡Buenas tardes! Recibimos su pedido: 2 fardos de Kola Norte 600 ml y 4 fardos de Energía Max 473 ml, por un total de Q840.00. Sobre «una caja de aceite», un asesor le confirmará. Entrega prevista para el jueves 26 de noviembre. ¡Gracias!"}
```

## Reproducir la evaluación

Con el producto levantado (MLflow en `localhost:5000`) y un entorno de Python:

```bash
python -m venv .venv
.venv/Scripts/pip install mlflow==3.18.0 langchain-openrouter==0.3.0 pandas pyarrow fastapi httpx   # Linux/macOS: .venv/bin/pip
set -a && . ./.env && set +a
PYTHONPATH="src;." .venv/Scripts/python evaluacion/evaluar.py \
  --modelos google/gemini-2.5-flash-lite anthropic/claude-haiku-5.5 openai/gpt-4.1-mini
```

(En Linux/macOS: `PYTHONPATH=src:.` y `.venv/bin/python`.) Corre los 84 casos publicados y los
30 propios con cada modelo usando `mlflow.genai.evaluate`, deja una traza por caso y un run
por modelo en el experimento `novadistribuidora-evaluacion`, y escribe
`evidencia/comparacion.md`, `comparacion.json` y `fallos_<modelo>.json`.

Los casos propios están en [evaluacion/casos/casos_propios.jsonl](evaluacion/casos/casos_propios.jsonl)
(mismo formato que `mensajes_dev.jsonl`); se regeneran con
`python evaluacion/generar_casos_propios.py`.

## Resultados (114 casos)

| Modelo | Pedido exacto | Latencia p50 | p95 | Costo / 1 000 pedidos |
|---|---|---|---|---|
| **google/gemini-2.5-flash-lite** (entregado) | **98.2 %** | **1.98 s** | **2.35 s** | **USD 0.16** |
| anthropic/claude-haiku-5.5 | 98.2 % | 2.35 s | 3.70 s | USD 0.57 |
| openai/gpt-4.1-mini | 96.5 % | 2.79 s | 3.49 s | USD 0.47 |

"Pedido exacto" exige estado, líneas, total, fecha, motivos, pendientes y sustituciones
correctos a la vez. Detalle por scorer en [evidencia/comparacion.md](evidencia/comparacion.md);
análisis y justificación en [DECISIONES.md · D6](DECISIONES.md#d6--evaluación-y-elección-del-modelo).

## Evidencia

Carpeta [evidencia/](evidencia/):

| Archivo | Contenido |
|---|---|
| `comparacion.md`, `comparacion.json` | Calidad por scorer, latencia, tokens y costo de cada modelo |
| `fallos_<modelo>.json` | Casos que no salieron exactos, con lo esperado y lo obtenido |
| `ejemplos_api.json` | Respuestas reales de la API: pedido del Anexo, "lo de siempre", manipulación de precios, crédito, fuera de alcance, solicitudes inválidas (422) y cliente inexistente (404) |
| `mlflow_evaluaciones.png` | Runs de evaluación de los tres modelos |
| `mlflow_trazas_evaluacion.png`, `mlflow_trazas_servicio.png` | Trazas de la evaluación y de solicitudes a la API |
| `mlflow_traza_detalle.png` | Una traza: spans, tokens, costo, entrada y salida |

![Detalle de una traza](evidencia/mlflow_traza_detalle.png)

## Pruebas

```bash
.venv/Scripts/pip install -r docker/requirements-api.txt pytest
.venv/Scripts/python -m pytest -q
```

Las pruebas no dependen del modelo: usan un extractor falso y un catálogo sintético
(contrato de la API, 404, 422, reglas del negocio, unidades, crédito, fechas, manipulación de
precios). Si los datos publicados están en `datos_publicados/`, una prueba adicional verifica
las reglas contra las respuestas esperadas de los 84 casos. Corren en GitHub Actions en cada
Pull Request.

## Estructura

```
src/novadist/
  extraccion_esquema.py  lo que se consume del modelo (Pydantic)
  extraccion.py          LangChain + OpenRouter, instrucciones, SKUs restringidos al catálogo
  negocio.py             reglas de politicas.md
  servicio.py            orquestación con trazas de MLflow
  api/                   FastAPI (contrato y /health)
evaluacion/              casos propios, evaluación, ejemplos y capturas
evidencia/               resultados de la comparación y capturas de MLflow
docker/                  Dockerfile y dependencias con versiones fijas
tests/                   pytest sin modelo
```
