"""Orquestación de una solicitud: extracción con el modelo + políticas con código, con trazas.

Cada solicitud deja una traza en MLflow: el span raíz `interpretar_pedido` (AGENT), la
llamada al modelo (instrumentada por `mlflow.langchain.autolog`) y el span
`aplicar_politicas` con la extracción como entrada y el pedido como salida. La traza se
etiqueta con modelo, cliente, estado, costo y tokens. El envío es asíncrono: si MLflow no
está disponible la respuesta no espera ni falla.
"""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Protocol

import mlflow

from novadist.catalogo import Datos
from novadist.extraccion import Resultado
from novadist.extraccion_esquema import Extraccion
from novadist.negocio import Pedido, armar_pedido

log = logging.getLogger(__name__)


class Extractor(Protocol):
    modelo: str

    def extraer(self, mensajes: list[str]) -> Resultado: ...


class ExtraccionFallida(RuntimeError):
    pass


def aplicar_politicas(datos: Datos, cliente_id: str, recibido: datetime, extraccion: Extraccion) -> dict:
    with mlflow.start_span(name="aplicar_politicas", span_type="CHAIN") as span:
        span.set_inputs({"extraccion": extraccion.model_dump()})
        pedido = armar_pedido(datos, cliente_id, recibido, extraccion).como_dict()
        span.set_outputs(pedido)
        return pedido


def interpretar(datos: Datos, extractor: Extractor, cliente_id: str, recibido: datetime,
                mensajes: list[str], intentos: int = 2) -> dict:
    # La traza registra la solicitud, no el catálogo completo.
    with mlflow.start_span(name="interpretar_pedido", span_type="AGENT") as span:
        span.set_inputs({"cliente_id": cliente_id, "fecha_hora": recibido.isoformat(timespec="minutes"),
                         "mensajes": mensajes})
        ultimo_error: Exception | None = None
        resultado: Resultado | None = None
        for _ in range(intentos):
            try:
                resultado = extractor.extraer(mensajes)
                break
            except Exception as e:  # timeout, error del proveedor o salida que no cumple el esquema
                ultimo_error = e
                log.warning("Extracción fallida (%s): %s", extractor.modelo, e)
        if resultado is None:
            raise ExtraccionFallida(f"No se pudo interpretar el mensaje: {ultimo_error}")

        pedido = aplicar_politicas(datos, cliente_id, recibido, resultado.extraccion)
        span.set_outputs(pedido)
        try:
            mlflow.update_current_trace(tags={
                "modelo": extractor.modelo,
                "cliente_id": cliente_id,
                "estado": pedido["estado"],
                "costo_usd": f"{resultado.costo_usd or 0:.8f}",
                "tokens_entrada": str(resultado.tokens_entrada or 0),
                "tokens_salida": str(resultado.tokens_salida or 0),
                "segundos_modelo": f"{resultado.segundos:.3f}",
            })
        except Exception:  # sin traza activa (p. ej. trazas desactivadas)
            pass
    pedido["_metricas"] = {"costo_usd": resultado.costo_usd, "tokens_entrada": resultado.tokens_entrada,
                           "tokens_salida": resultado.tokens_salida, "segundos_modelo": resultado.segundos}
    return pedido


def pedido_vacio(cliente_id: str) -> Pedido:
    return Pedido(cliente_id, "fuera_de_alcance")
