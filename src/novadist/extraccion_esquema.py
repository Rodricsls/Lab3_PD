"""Lo único que el código consume del modelo: una lista de operaciones sobre productos.

El modelo no calcula precios, descuentos, totales, fechas ni crédito, y no decide el estado.
Solo dice qué productos menciona el cliente (como SKUs del catálogo), con qué cantidad y en
qué unidad, y si corrige o quita algo.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class Operacion(BaseModel):
    accion: Literal["agregar", "corregir", "quitar"] = Field(
        description="agregar: el cliente pide un producto (si lo vuelve a pedir, se suma). "
        "corregir: el cliente cambia la cantidad de algo que ya pidió ('no, mejor 5', "
        "'corrijo: son 8'). quitar: el cliente pide eliminar un producto ('sin las papitas').",
    )
    texto: str = Field(description="Fragmento del mensaje que menciona el producto, tal como lo escribió.")
    skus: list[str] = Field(
        description="SKUs del catálogo a los que puede referirse el texto. Uno solo si no hay "
        "duda; todos los posibles si el texto no permite distinguir (p. ej. 'aceite' sin marca); "
        "lista vacía si la distribuidora no vende ese producto.",
    )
    cantidad: int | None = Field(
        description="El número que dijo el cliente para este producto (convertir palabras a "
        "número: 'cinco' = 5, 'una' = 1). null si no dijo cantidad.",
    )
    unidad: Literal["empaque", "unidad_suelta", "docena", "no_indicada"] = Field(
        description="empaque: fardo, caja, display, quintal o similar (incluye 'farditos', "
        "'cajitas'). unidad_suelta: botellas, latas, bolsas, sobres, unidades sueltas. "
        "docena: 'una docena', 'dos docenas'. no_indicada: no dijo unidad.",
    )


class Extraccion(BaseModel):
    es_pedido: bool = Field(
        description="true si los mensajes contienen un pedido de productos; false si son "
        "consultas, saludos, agradecimientos o reclamos sin pedido.",
    )
    lo_de_siempre: bool = Field(
        description="true si el cliente pide 'lo de siempre', 'lo mismo de la otra vez', "
        "'lo del último pedido', 'lo de cada semana' o equivalente.",
    )
    operaciones: list[Operacion] = Field(
        description="Operaciones en el orden en que aparecen en los mensajes.",
    )
