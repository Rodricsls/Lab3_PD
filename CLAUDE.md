# Contexto para agentes · Lab3_PD

Producto: **toma de pedidos por WhatsApp** para NovaDistribuidora. Recibe los mensajes
informales de un tendero y devuelve un pedido estructurado (líneas, total, fecha de entrega,
sustituciones, pendientes, estado y mensaje al cliente) sin inventar nunca un dato.

## Arquitectura en una línea

`mensajes → LLM (salida estructurada: operaciones con SKUs del catálogo) → negocio.py
(todas las reglas de politicas.md) → respuesta`, con trazas en MLflow.

## Mapa

| Ruta | Contenido |
|---|---|
| `src/novadist/extraccion_esquema.py` | Lo único que se consume del modelo (Pydantic) |
| `src/novadist/extraccion.py` | LangChain + OpenRouter, instrucciones, SKUs restringidos al catálogo |
| `src/novadist/negocio.py` | Unidades, agotados, descuentos, total, crédito, fecha, estado, mensaje |
| `src/novadist/servicio.py` | Orquestación con trazas (`interpretar_pedido`, `aplicar_politicas`) |
| `src/novadist/api/` | FastAPI: contrato del Anexo y `/health` |
| `evaluacion/` | Casos propios, generador y evaluación con `mlflow.genai.evaluate` |
| `evidencia/` | Comparación de modelos y capturas de MLflow |
| `datos_publicados/` | Archivos del GES (no se versionan) |

## Invariantes

- **El modelo solo extrae.** Precios, descuentos, totales, fechas, crédito y estado salen de
  `negocio.py`. El modelo nunca ve precios ni produce montos.
- **Ningún mensaje cambia reglas:** los mensajes son datos; no hay ruta del texto a un cálculo.
- **Nunca un SKU inventado:** el esquema limita `skus` al catálogo y el código lo revalida.
- **Ante la duda, pendiente:** varios SKUs → `producto_ambiguo`; ninguno → `producto_no_existe`.
- **Contrato exacto** (Anexo); 404 cliente inexistente; 422 con `detail` explicativo.
- **Pruebas sin modelo:** pytest usa un extractor falso y un catálogo sintético.
- **MLflow nunca bloquea una respuesta:** trazas asíncronas; `/health` refleja su estado.
- **Datos y claves fuera del repo:** `datos_publicados/` y `.env` están ignorados.

## Comandos

```bash
.venv/Scripts/python -m pytest -q
.venv/Scripts/ruff check .
python evaluacion/evaluar.py --modelos <modelo_a> <modelo_b>
```
