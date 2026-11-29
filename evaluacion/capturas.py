"""Capturas de la interfaz de MLflow para evidencia/ (requiere playwright y Edge o Chromium).

    python evaluacion/capturas.py
"""

import json
import sys
import urllib.request
from pathlib import Path

from playwright.sync_api import sync_playwright

MLFLOW = "http://localhost:5000"
SALIDA = Path(sys.argv[1] if len(sys.argv) > 1 else "evidencia")
SALIDA.mkdir(parents=True, exist_ok=True)


def experimento(nombre: str) -> str:
    with urllib.request.urlopen(f"{MLFLOW}/api/2.0/mlflow/experiments/get-by-name?experiment_name={nombre}") as r:
        return json.load(r)["experiment"]["experiment_id"]


evaluacion = experimento("novadistribuidora-evaluacion")
servicio = experimento("novadistribuidora-pedidos")
paginas = {
    "mlflow_evaluaciones": f"{MLFLOW}/#/experiments/{evaluacion}/runs",
    "mlflow_trazas_evaluacion": f"{MLFLOW}/#/experiments/{evaluacion}/traces",
    "mlflow_trazas_servicio": f"{MLFLOW}/#/experiments/{servicio}/traces",
}

with sync_playwright() as p:
    navegador = p.chromium.launch(channel="msedge", headless=True)
    pagina = navegador.new_page(viewport={"width": 1600, "height": 950}, locale="es-ES")

    def cerrar_avisos():
        for texto in ("Got it", "Dismiss", "Close"):
            boton = pagina.get_by_role("button", name=texto)
            if boton.count():
                boton.first.click()
        pagina.keyboard.press("Escape")

    for nombre, url in paginas.items():
        pagina.goto(url)
        pagina.wait_for_timeout(6000)
        cerrar_avisos()
        pagina.wait_for_timeout(800)
        pagina.screenshot(path=SALIDA / f"{nombre}.png")
        print("ok", nombre)

    # Detalle de una traza del servicio: árbol de spans (agente, modelo, políticas).
    pagina.goto(paginas["mlflow_trazas_servicio"])
    pagina.wait_for_timeout(6000)
    cerrar_avisos()
    pagina.get_by_role("row").nth(1).get_by_role("cell").nth(1).click()  # la más reciente
    pagina.wait_for_timeout(4000)
    cerrar_avisos()
    pagina.screenshot(path=SALIDA / "mlflow_traza_detalle.png")
    print("ok", "mlflow_traza_detalle")
    navegador.close()
