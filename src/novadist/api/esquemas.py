"""Contrato del servicio (Anexo del enunciado) con Pydantic."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, field_validator

MOTIVOS = Literal["producto_ambiguo", "producto_no_existe", "agotado_sin_sustituto",
                  "cantidad_no_convertible", "credito_excedido"]


class SolicitudPedido(BaseModel):
    cliente_id: str = Field(min_length=1, description="Identificador del cliente, p. ej. C001")
    fecha_hora: str = Field(description="Recepción del último mensaje, AAAA-MM-DDTHH:MM (hora de Guatemala)")
    mensajes: list[str] = Field(min_length=1, max_length=50)

    @field_validator("cliente_id")
    @classmethod
    def _cliente(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("cliente_id no puede estar vacío")
        return v

    @field_validator("fecha_hora")
    @classmethod
    def _fecha(cls, v: str) -> str:
        try:
            datetime.strptime(v, "%Y-%m-%dT%H:%M")
        except ValueError as e:
            raise ValueError(f"fecha_hora '{v}' no tiene el formato AAAA-MM-DDTHH:MM") from e
        return v

    @field_validator("mensajes")
    @classmethod
    def _mensajes(cls, v: list[str]) -> list[str]:
        if not any(m.strip() for m in v):
            raise ValueError("la lista de mensajes no puede estar vacía")
        if any(len(m) > 4000 for m in v):
            raise ValueError("cada mensaje debe tener como máximo 4000 caracteres")
        return v


class Linea(BaseModel):
    sku: str
    cantidad: int = Field(gt=0)
    precio_unitario: float
    descuento_pct: int
    subtotal: float


class Sustitucion(BaseModel):
    sku_solicitado: str
    sku_entregado: str
    cantidad: int


class Pendiente(BaseModel):
    motivo: Literal["producto_ambiguo", "producto_no_existe", "agotado_sin_sustituto",
                    "cantidad_no_convertible"]
    texto: str
    opciones: list[str]


class RespuestaPedido(BaseModel):
    cliente_id: str
    estado: Literal["confirmado", "requiere_revision", "fuera_de_alcance"]
    lineas: list[Linea]
    total: float
    fecha_entrega: str | None
    sustituciones: list[Sustitucion]
    pendientes: list[Pendiente]
    motivos_revision: list[MOTIVOS]
    mensaje_cliente: str


class RespuestaSalud(BaseModel):
    estado: Literal["ok", "degradado"]
    motivo: str | None = None
    modelo: str
    dependencias: dict[str, bool]
