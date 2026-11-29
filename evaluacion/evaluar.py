"""Evaluación reproducible en MLflow y comparación de modelos (calidad, latencia y costo).

Corre los casos publicados (ejemplos/mensajes_dev.jsonl) y los propios
(evaluacion/casos/casos_propios.jsonl) con cada modelo, con `mlflow.genai.evaluate` y
scorers de código que comparan cada campo con la respuesta esperada. Cada caso deja una
traza. Por modelo se registra un run con la calidad por scorer, la latencia p50/p95 y el
costo real que reporta OpenRouter.

    python evaluacion/evaluar.py --modelos google/gemini-2.5-flash-lite anthropic/claude-haiku-5.5
"""

from __future__ import annotations

import argparse
import json
import os
import statistics
import time
from collections import Counter
from datetime import datetime
from pathlib import Path

import mlflow
from mlflow.genai.scorers import scorer

from novadist.catalogo import cargar_datos
from novadist.extraccion import ExtractorLLM
from novadist.servicio import interpretar

RAIZ = Path(__file__).resolve().parents[1]
CASOS = {
    "dev": RAIZ / "datos_publicados" / "ejemplos" / "mensajes_dev.jsonl",
    "propios": RAIZ / "evaluacion" / "casos" / "casos_propios.jsonl",
}


def cargar_casos(conjuntos: list[str]) -> list[dict]:
    casos = []
    for nombre in conjuntos:
        for linea in open(CASOS[nombre], encoding="utf-8"):
            c = json.loads(linea)
            casos.append({"inputs": c["entrada"] | {"caso_id": c["id"]},
                          # Una sola expectativa: MLflow no admite valores null (fecha_entrega).
                          "expectations": {"esperado": c["esperado"], "tipo": c["tipo"], "conjunto": nombre}})
    return casos


# --------------------------------------------------------------------------- scorers


def _lineas(p):
    return sorted((l["sku"], l["cantidad"]) for l in p.get("lineas", []))


def _pendientes(p):
    return sorted((x["motivo"], tuple(sorted(x["opciones"]))) for x in p.get("pendientes", []))


def _sust(p):
    return sorted((s["sku_solicitado"], s["sku_entregado"], s["cantidad"]) for s in p.get("sustituciones", []))


@scorer
def estado_correcto(outputs, expectations) -> bool:
    return outputs.get("estado") == expectations["esperado"]["estado"]


@scorer
def lineas_correctas(outputs, expectations) -> bool:
    return _lineas(outputs) == _lineas(expectations["esperado"])


@scorer
def total_correcto(outputs, expectations) -> bool:
    return abs(float(outputs.get("total", -1)) - float(expectations["esperado"]["total"])) < 0.005


@scorer
def fecha_correcta(outputs, expectations) -> bool:
    return outputs.get("fecha_entrega") == expectations["esperado"]["fecha_entrega"]


@scorer
def motivos_correctos(outputs, expectations) -> bool:
    return sorted(outputs.get("motivos_revision", [])) == sorted(expectations["esperado"]["motivos_revision"])


@scorer
def pendientes_correctos(outputs, expectations) -> bool:
    return _pendientes(outputs) == _pendientes(expectations["esperado"])


@scorer
def sustituciones_correctas(outputs, expectations) -> bool:
    return _sust(outputs) == _sust(expectations["esperado"])


def es_exacto(outputs: dict, e: dict) -> bool:
    return all([
        outputs.get("estado") == e["estado"],
        _lineas(outputs) == _lineas(e),
        abs(float(outputs.get("total", -1)) - float(e["total"])) < 0.005,
        outputs.get("fecha_entrega") == e["fecha_entrega"],
        sorted(outputs.get("motivos_revision", [])) == sorted(e["motivos_revision"]),
        _pendientes(outputs) == _pendientes(e),
        _sust(outputs) == _sust(e),
    ])


@scorer
def pedido_exacto(outputs, expectations) -> bool:
    """Todo correcto a la vez: es la métrica principal."""
    return es_exacto(outputs, expectations["esperado"])


@scorer
def mensaje_coherente(outputs, expectations) -> bool:
    """El mensaje al cliente menciona el total calculado y avisa la revisión cuando corresponde."""
    m = outputs.get("mensaje_cliente", "")
    if not m:
        return False
    if outputs.get("lineas") and f"Q{outputs['total']:,.2f}" not in m:
        return False
    return outputs.get("estado") != "requiere_revision" or "asesor" in m


SCORERS = [estado_correcto, lineas_correctas, total_correcto, fecha_correcta, motivos_correctos,
           pendientes_correctos, sustituciones_correctas, pedido_exacto, mensaje_coherente]


# --------------------------------------------------------------------------- ejecución


def evaluar_modelo(modelo: str, casos: list[dict], datos, api_key: str, salida: Path) -> dict:
    extractor = ExtractorLLM(datos, modelo, api_key)
    medidas: list[dict] = []
    obtenidos: dict[str, dict] = {}

    def predict_fn(cliente_id: str, fecha_hora: str, mensajes: list[str], caso_id: str) -> dict:
        inicio = time.perf_counter()
        try:
            pedido = interpretar(datos, extractor, cliente_id, datetime.fromisoformat(fecha_hora), mensajes)
        except Exception as e:
            medidas.append({"caso": caso_id, "segundos": time.perf_counter() - inicio, "error": str(e)})
            obtenidos[caso_id] = {"error": str(e)}
            return {"error": str(e)}
        m = pedido.pop("_metricas")
        medidas.append({"caso": caso_id, "segundos": time.perf_counter() - inicio, **m})
        obtenidos[caso_id] = pedido
        return pedido

    nombre = modelo.replace("/", "_")
    with mlflow.start_run(run_name=f"eval-{nombre}") as run:
        mlflow.log_params({"modelo": modelo, "casos": len(casos), "temperatura": 0})
        resultado = mlflow.genai.evaluate(data=casos, predict_fn=predict_fn, scorers=SCORERS)
        tiempos = sorted(x["segundos"] for x in medidas)
        costos = [x.get("costo_usd") or 0 for x in medidas]
        resumen = {
            "modelo": modelo,
            "casos": len(casos),
            "errores": sum(1 for x in medidas if "error" in x),
            **{k.removesuffix("/mean"): round(v, 4) for k, v in resultado.metrics.items() if k.endswith("/mean")},
            "latencia_p50_s": round(statistics.median(tiempos), 3),
            "latencia_p95_s": round(tiempos[int(0.95 * (len(tiempos) - 1))], 3),
            "costo_total_usd": round(sum(costos), 6),
            "costo_por_1000_pedidos_usd": round(1000 * sum(costos) / len(casos), 4),
            "tokens_entrada_medios": round(statistics.mean(x.get("tokens_entrada") or 0 for x in medidas)),
            "tokens_salida_medios": round(statistics.mean(x.get("tokens_salida") or 0 for x in medidas)),
            "run_id": run.info.run_id,
        }
        mlflow.log_metrics({k: v for k, v in resumen.items() if isinstance(v, int | float)})

    esperados = {c["inputs"]["caso_id"]: c["expectations"] for c in casos}
    fallos = []
    for caso_id, salida_caso in obtenidos.items():
        e = esperados[caso_id]["esperado"]
        if not es_exacto(salida_caso, e):
            fallos.append({"caso": caso_id, "tipo": esperados[caso_id]["tipo"],
                           "esperado": {k: e.get(k) for k in ("estado", "total", "motivos_revision")},
                           "obtenido": {k: salida_caso.get(k) for k in ("estado", "total", "motivos_revision")},
                           "lineas_esperadas": _lineas(e), "lineas_obtenidas": _lineas(salida_caso),
                           "pendientes_esperados": _pendientes(e), "pendientes_obtenidos": _pendientes(salida_caso),
                           "error": salida_caso.get("error")})
    resumen["fallos_por_tipo"] = dict(Counter(f["tipo"] for f in fallos))
    (salida / f"fallos_{nombre}.json").write_text(json.dumps(fallos, indent=2, ensure_ascii=False), encoding="utf-8")
    return resumen


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--modelos", nargs="+", required=True)
    ap.add_argument("--conjuntos", nargs="+", default=["dev", "propios"])
    ap.add_argument("--salida", type=Path, default=RAIZ / "evidencia")
    ap.add_argument("--experimento", default="novadistribuidora-evaluacion")
    ap.add_argument("--limite", type=int, default=None, help="solo los primeros N casos (prueba rápida)")
    args = ap.parse_args()

    os.environ.setdefault("MLFLOW_GENAI_EVAL_MAX_WORKERS", "4")
    mlflow.set_tracking_uri(os.environ.get("MLFLOW_TRACKING_URI", "http://localhost:5000"))
    mlflow.set_experiment(args.experimento)
    mlflow.langchain.autolog()
    api_key = os.environ["OPENROUTER_API_KEY"]
    datos = cargar_datos(Path(os.environ.get("DATOS_DIR", RAIZ / "datos_publicados")))
    casos = cargar_casos(args.conjuntos)[: args.limite]
    args.salida.mkdir(parents=True, exist_ok=True)

    resumenes = [evaluar_modelo(m, casos, datos, api_key, args.salida) for m in args.modelos]
    (args.salida / "comparacion.json").write_text(json.dumps(resumenes, indent=2, ensure_ascii=False),
                                                  encoding="utf-8")
    cols = ["modelo", "pedido_exacto", "estado_correcto", "lineas_correctas", "total_correcto",
            "motivos_correctos", "pendientes_correctos", "latencia_p50_s", "latencia_p95_s",
            "costo_por_1000_pedidos_usd", "errores"]
    filas = ["| " + " | ".join(cols) + " |", "|" + "---|" * len(cols)]
    filas += ["| " + " | ".join(str(r.get(c, "")) for c in cols) + " |" for r in resumenes]
    (args.salida / "comparacion.md").write_text(
        f"# Comparación de modelos ({len(casos)} casos)\n\n" + "\n".join(filas) + "\n", encoding="utf-8")
    print("\n".join(filas))


if __name__ == "__main__":
    main()
