"""Datos sintéticos: las pruebas no dependen del modelo ni de los datos publicados."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pandas as pd
import pytest

from novadist.catalogo import Datos
from novadist.extraccion_esquema import Extraccion, Operacion

PUBLICADOS = Path(__file__).resolve().parents[1] / "datos_publicados"


@pytest.fixture(scope="session")
def datos() -> Datos:
    productos = pd.DataFrame(
        [
            # sku, nombre, categoria, unidad_venta, por_empaque, precio, disponible, sustituto
            ("G01", "Gaseosa Sol 600 ml", "bebidas", "fardo", 24, 100.0, True, None),
            ("G02", "Gaseosa Sol 2 L", "bebidas", "fardo", 6, 90.0, False, "G01"),
            ("G03", "Gaseosa Sol 3 L", "bebidas", "fardo", 6, 95.0, False, None),
            ("R01", "Arroz Grano 1 lb", "abarrotes", "fardo", 25, 125.0, True, None),
            ("R02", "Aceite Oro 750 ml", "abarrotes", "caja", 12, 228.0, True, None),
            ("R03", "Aceite Sur 750 ml", "abarrotes", "caja", 12, 192.0, True, None),
            ("K01", "Galleta Luna", "snacks", "display", 12, 42.0, True, None),
            ("C01", "Cloro Limpio 1 L", "limpieza", "caja", 12, 108.0, True, None),
        ],
        columns=["sku", "nombre", "categoria", "unidad_venta", "unidades_por_empaque", "precio",
                 "disponible", "sustituto_sku"],
    )
    productos["marca"] = "x"
    productos["presentacion"] = "x"
    escala = pd.DataFrame(
        [("bebidas", 10, 3), ("bebidas", 20, 5), ("abarrotes", 5, 2), ("abarrotes", 10, 4)],
        columns=["categoria", "cantidad_minima", "descuento_pct"],
    )
    clientes = pd.DataFrame(
        [("T01", "Tienda Uno", "Ana", "Mixco", "lunes,jueves", 8000, 1000),
         ("T02", "Tienda Dos", "Beto", "Mixco", "sábado", 2000, 1900)],
        columns=["cliente_id", "nombre_tienda", "propietario", "municipio", "dias_visita",
                 "limite_credito", "saldo_pendiente"],
    )
    historial = pd.DataFrame(
        [("P1", "T01", date(2026, 11, 2), "R01", 2, "entregado"),
         ("P2", "T01", date(2026, 11, 5), "G02", 3, "entregado"),
         ("P2", "T01", date(2026, 11, 5), "K01", 1, "entregado"),
         ("P3", "T01", date(2026, 11, 9), "C01", 9, "cancelado")],
        columns=["pedido_id", "cliente_id", "fecha_entrega", "sku", "cantidad", "estado"],
    )
    return Datos(productos.set_index("sku"), pd.DataFrame({"sku": ["G01"], "alias": ["sol 600"]}),
                 escala, clientes.set_index("cliente_id"), historial)


def op(skus, cantidad=None, unidad="no_indicada", accion="agregar", texto="x") -> Operacion:
    return Operacion(accion=accion, texto=texto, skus=list(skus), cantidad=cantidad, unidad=unidad)


def ext(*ops, es_pedido=True, lo_de_siempre=False) -> Extraccion:
    return Extraccion(es_pedido=es_pedido, lo_de_siempre=lo_de_siempre, operaciones=list(ops))
