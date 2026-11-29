"""API de NovaDistribuidora (FastAPI). Los endpoints solo orquestan: la extracción vive en
`novadist.extraccion` y las reglas del negocio en `novadist.negocio`."""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from novadist.api.esquemas import RespuestaPedido, RespuestaSalud, SolicitudPedido
from novadist.catalogo import Datos
from novadist.servicio import ExtraccionFallida, interpretar

log = logging.getLogger("novadist.api")


@dataclass
class Contexto:
    datos: Datos
    extractor: Any
    chequeos: dict[str, Callable[[], bool]]
    estado_dependencias: dict[str, bool] = field(default_factory=dict)

    def revisar(self) -> None:
        for nombre, chequeo in self.chequeos.items():
            try:
                self.estado_dependencias[nombre] = bool(chequeo())
            except Exception:
                self.estado_dependencias[nombre] = False


def _explicar(error: RequestValidationError) -> str:
    partes = []
    for e in error.errors():
        campo = ".".join(str(x) for x in e.get("loc", []) if x != "body") or "cuerpo"
        mensaje = e.get("msg", "valor inválido").removeprefix("Value error, ")
        partes.append(f"{campo}: {mensaje}")
    return "Solicitud inválida. " + "; ".join(partes)


def crear_app(fabrica_contexto: Callable[[], Contexto], monitorear: bool = True) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        ctx = fabrica_contexto()
        ctx.revisar()
        if monitorear:
            def ciclo():
                while True:
                    time.sleep(10)
                    ctx.revisar()
            threading.Thread(target=ciclo, daemon=True, name="monitor-salud").start()
        app.state.ctx = ctx
        yield

    app = FastAPI(title="NovaDistribuidora · toma de pedidos por WhatsApp", version="1.0", lifespan=lifespan)

    @app.exception_handler(RequestValidationError)
    async def _validacion(request: Request, exc: RequestValidationError):
        return JSONResponse(status_code=422, content={"detail": _explicar(exc)})

    @app.post("/v1/pedidos/interpretar", response_model=RespuestaPedido)
    def interpretar_pedido(solicitud: SolicitudPedido, request: Request):
        ctx: Contexto = request.app.state.ctx
        if solicitud.cliente_id not in ctx.datos.clientes.index:
            return JSONResponse(status_code=404,
                                content={"detail": f"El cliente '{solicitud.cliente_id}' no existe."})
        recibido = datetime.strptime(solicitud.fecha_hora, "%Y-%m-%dT%H:%M")
        mensajes = [m for m in solicitud.mensajes if m.strip()]
        try:
            pedido = interpretar(ctx.datos, ctx.extractor, solicitud.cliente_id, recibido, mensajes)
        except ExtraccionFallida as e:
            log.error("%s", e)
            return JSONResponse(status_code=503, content={
                "detail": "El servicio de interpretación no está disponible en este momento; "
                          "intente de nuevo."})
        pedido.pop("_metricas", None)
        return RespuestaPedido(**pedido)

    @app.get("/health", response_model=RespuestaSalud, response_model_exclude_none=True)
    def health(request: Request):
        ctx: Contexto = request.app.state.ctx
        caidas = [n for n, ok in ctx.estado_dependencias.items() if not ok]
        return RespuestaSalud(
            estado="degradado" if caidas else "ok",
            motivo=("No disponible: " + ", ".join(caidas)) if caidas else None,
            modelo=getattr(ctx.extractor, "modelo", "desconocido"),
            dependencias=dict(ctx.estado_dependencias),
        )

    return app


def contexto_produccion() -> Contexto:
    import httpx
    import mlflow

    from novadist.catalogo import cargar_datos
    from novadist.config import cargar
    from novadist.extraccion import ExtractorLLM

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    cfg = cargar()
    datos = cargar_datos(cfg.datos)
    extractor = ExtractorLLM(datos, cfg.modelo, cfg.openrouter_api_key, timeout_s=cfg.timeout_modelo_s)

    mlflow.set_tracking_uri(cfg.mlflow_uri)

    def preparar_mlflow() -> None:
        # Si MLflow aún no responde, se reintenta en segundo plano: la API no espera.
        for _ in range(120):
            try:
                mlflow.set_experiment(cfg.experimento)
                mlflow.langchain.autolog()
                log.info("Trazas de MLflow activas en %s", cfg.mlflow_uri)
                return
            except Exception as e:
                log.warning("MLflow no disponible todavía: %s", e)
                time.sleep(5)

    threading.Thread(target=preparar_mlflow, daemon=True, name="preparar-mlflow").start()

    def mlflow_ok() -> bool:
        return httpx.get(f"{cfg.mlflow_uri}/health", timeout=3).status_code == 200

    return Contexto(datos, extractor, {
        "mlflow": mlflow_ok,
        "clave_openrouter": lambda: bool(cfg.openrouter_api_key),
    })


app = crear_app(contexto_produccion)
