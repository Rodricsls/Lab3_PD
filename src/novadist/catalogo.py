"""Datos publicados: productos, sinónimos, descuentos, clientes e historial."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import pandas as pd


@dataclass(frozen=True)
class Datos:
    productos: pd.DataFrame  # índice sku, en el orden del catálogo
    sinonimos: pd.DataFrame  # sku, alias
    escala: pd.DataFrame  # categoria, cantidad_minima, descuento_pct
    clientes: pd.DataFrame  # índice cliente_id
    historial: pd.DataFrame  # pedido_id, cliente_id, fecha_entrega (date), sku, cantidad, estado

    @property
    def skus(self) -> list[str]:
        return list(self.productos.index)

    def producto(self, sku: str) -> pd.Series:
        return self.productos.loc[sku]


def cargar_datos(carpeta: Path) -> Datos:
    d = carpeta / "datos"
    productos = pd.read_parquet(d / "productos.parquet")
    productos["sustituto_sku"] = productos["sustituto_sku"].astype(object).where(
        productos["sustituto_sku"].notna(), None
    )
    historial = pd.read_parquet(d / "historial_pedidos.parquet")
    historial["fecha_entrega"] = pd.to_datetime(historial["fecha_entrega"]).dt.date
    return Datos(
        productos=productos.set_index("sku"),
        sinonimos=pd.read_parquet(d / "sinonimos.parquet"),
        escala=pd.read_parquet(d / "precios_escala.parquet"),
        clientes=pd.read_parquet(d / "clientes.parquet").set_index("cliente_id"),
        historial=historial,
    )
