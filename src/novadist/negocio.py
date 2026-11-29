"""Reglas del negocio (politicas.md) aplicadas con código probado, nunca con el modelo.

Recibe la extracción del modelo (operaciones con SKUs candidatos) y calcula: líneas,
conversión de unidades, sustituciones, pendientes, descuentos, total, crédito, fecha de
entrega, estado y mensaje al cliente. Ningún texto del cliente llega a estos cálculos: los
precios y condiciones salen solo de los datos publicados.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal

from novadist.catalogo import Datos
from novadist.extraccion_esquema import Extraccion

DIAS = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]
MESES = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto",
         "septiembre", "octubre", "noviembre", "diciembre"]
HORA_CORTE = 14
PLURAL = {"fardo": "fardos", "caja": "cajas", "display": "displays", "quintal": "quintales"}


@dataclass
class Pedido:
    cliente_id: str
    estado: str
    lineas: list[dict] = field(default_factory=list)
    total: float = 0.0
    fecha_entrega: str | None = None
    sustituciones: list[dict] = field(default_factory=list)
    pendientes: list[dict] = field(default_factory=list)
    motivos_revision: list[str] = field(default_factory=list)
    mensaje_cliente: str = ""

    def como_dict(self) -> dict:
        return self.__dict__.copy()


def redondear(valor: Decimal) -> float:
    return float(valor.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def descuento(datos: Datos, categoria: str, cantidad: int) -> int:
    """El mayor porcentaje de la escala de la categoría cuyo mínimo se alcanza."""
    escala = datos.escala[(datos.escala["categoria"] == categoria)
                          & (datos.escala["cantidad_minima"] <= cantidad)]
    return int(escala["descuento_pct"].max()) if len(escala) else 0


def fecha_entrega(dias_visita: str, recibido: datetime) -> date:
    """Primera visita de la ruta posterior a la recepción; desde las 14:00 cuenta como el día siguiente."""
    efectiva = recibido.date() + timedelta(days=1 if recibido.hour >= HORA_CORTE else 0)
    visitas = {DIAS.index(d.strip()) for d in dias_visita.split(",")}
    d = efectiva + timedelta(days=1)
    while d.weekday() not in visitas:
        d += timedelta(days=1)
    return d


def ultimo_pedido_entregado(datos: Datos, cliente_id: str, hasta: date) -> list[tuple[str, int]]:
    """Líneas del último pedido entregado del cliente (los cancelados no cuentan)."""
    h = datos.historial
    h = h[(h["cliente_id"] == cliente_id) & (h["estado"] == "entregado") & (h["fecha_entrega"] <= hasta)]
    if h.empty:
        return []
    ultimo = h.sort_values(["fecha_entrega", "pedido_id"]).iloc[-1]["pedido_id"]
    filas = h[h["pedido_id"] == ultimo]
    return list(zip(filas["sku"], filas["cantidad"].astype(int), strict=True))


NUMERO = (r"\d+|un|una|dos|tres|cuatro|cinco|seis|siete|ocho|nueve|diez|once|doce|quince|veinte|"
          r"veinticuatro|treinta|media|medio")
CANTIDAD_Y_UNIDAD = re.compile(rf"\b({NUMERO})\s+(\w+)", re.IGNORECASE)
SUELTAS = re.compile(r"^(botell|lat|bols|sobre|unidad|libra|paquet|rollo|bote|pieza)", re.IGNORECASE)
EMPAQUES = re.compile(r"^(fard|caj|display|quintal|paca|bulto|case)", re.IGNORECASE)
NUMEROS = {"un": 1, "una": 1, "dos": 2, "tres": 3, "cuatro": 4, "cinco": 5, "seis": 6}


def unidad_del_texto(texto: str, cantidad: int | None, unidad: str) -> tuple[int | None, str]:
    """La unidad se decide con el texto del cliente, no con el modelo.

    Es la palabra que sigue a la primera cantidad del fragmento: "36 bolsas de café" es
    suelta; "3 fardos de arroz ceiba de libra" o "6 fardos de papel suave 12 rollos" no, porque
    "libra" y "rollos" son parte del nombre del producto. El tamaño de la presentación
    ("600 ml") tampoco es unidad. "Docena" se cuenta en unidades sueltas (media docena = 6).
    """
    m = CANTIDAD_Y_UNIDAD.search(texto)
    if m:
        numero, palabra = m.group(1).lower(), m.group(2).lower()
        if palabra.startswith("docena"):
            if numero in ("media", "medio"):
                return 6, "unidad_suelta"
            docenas = int(numero) if numero.isdigit() else NUMEROS.get(numero, 1)
            return docenas * 12, "unidad_suelta"
        if SUELTAS.match(palabra):
            return cantidad, "unidad_suelta"
        if EMPAQUES.match(palabra):
            return cantidad, "empaque"
    elif re.search(r"\b(media|una)?\s*docena\b", texto, re.IGNORECASE):
        return (6 if re.search(r"\bmedia\b", texto, re.IGNORECASE) else 12), "unidad_suelta"
    return cantidad, ("empaque" if unidad == "empaque" else "no_indicada")


def _cantidad_en_empaques(cantidad: int | None, unidad: str, por_empaque: int) -> int | None:
    """Unidades de venta; None si las unidades sueltas no forman empaques completos."""
    if cantidad is None:
        return 1
    if unidad in ("empaque", "no_indicada"):
        return cantidad
    sueltas = cantidad * 12 if unidad == "docena" else cantidad
    return sueltas // por_empaque if sueltas % por_empaque == 0 else None


def armar_pedido(datos: Datos, cliente_id: str, recibido: datetime, ext: Extraccion) -> Pedido:
    cliente = datos.clientes.loc[cliente_id]
    if not ext.es_pedido and not ext.operaciones and not ext.lo_de_siempre:
        return Pedido(cliente_id, "fuera_de_alcance",
                      mensaje_cliente=mensaje_fuera_de_alcance(recibido))

    pendientes: list[dict] = []
    pedidos: dict[str, int] = {}  # sku solicitado → unidades de venta, en orden de aparición
    texto_de: dict[str, str] = {}

    if ext.lo_de_siempre:
        for sku, cantidad in ultimo_pedido_entregado(datos, cliente_id, recibido.date()):
            pedidos[sku] = pedidos.get(sku, 0) + cantidad
            texto_de.setdefault(sku, datos.producto(sku)["nombre"])

    for op in ext.operaciones:
        validos = [s for s in datos.skus if s in set(op.skus)]  # nunca un SKU inventado
        if op.accion == "quitar":
            for sku in validos:
                pedidos.pop(sku, None)
            continue
        if not validos:
            pendientes.append({"motivo": "producto_no_existe", "texto": op.texto, "opciones": []})
            continue
        if len(validos) > 1:
            pendientes.append({"motivo": "producto_ambiguo", "texto": op.texto, "opciones": validos})
            continue
        sku = validos[0]
        cantidad_cliente, unidad = unidad_del_texto(op.texto, op.cantidad, op.unidad)
        cantidad = _cantidad_en_empaques(cantidad_cliente, unidad,
                                         int(datos.producto(sku)["unidades_por_empaque"]))
        if cantidad is None:
            pendientes.append({"motivo": "cantidad_no_convertible", "texto": op.texto, "opciones": [sku]})
            continue
        if cantidad <= 0:
            continue
        if op.accion == "corregir":
            pedidos[sku] = cantidad
        else:
            pedidos[sku] = pedidos.get(sku, 0) + cantidad
        texto_de.setdefault(sku, op.texto)

    entregas: dict[str, int] = {}
    sustituciones: list[dict] = []
    for sku, cantidad in pedidos.items():
        prod = datos.producto(sku)
        if bool(prod["disponible"]):
            entregas[sku] = entregas.get(sku, 0) + cantidad
            continue
        sustituto = prod["sustituto_sku"]
        sustituto = sustituto if isinstance(sustituto, str) and sustituto in datos.productos.index else None
        if sustituto and bool(datos.producto(sustituto)["disponible"]):
            entregas[sustituto] = entregas.get(sustituto, 0) + cantidad
            sustituciones.append({"sku_solicitado": sku, "sku_entregado": sustituto, "cantidad": cantidad})
        else:
            pendientes.append({"motivo": "agotado_sin_sustituto", "texto": prod["nombre"], "opciones": [sku]})

    lineas, total = [], Decimal("0")
    for sku, cantidad in entregas.items():
        prod = datos.producto(sku)
        pct = descuento(datos, prod["categoria"], cantidad)
        precio = Decimal(str(prod["precio"]))
        subtotal = redondear(Decimal(cantidad) * precio * (Decimal(1) - Decimal(pct) / 100))
        total += Decimal(str(subtotal))
        lineas.append({"sku": sku, "cantidad": int(cantidad), "precio_unitario": float(precio),
                       "descuento_pct": pct, "subtotal": subtotal})
    total_f = redondear(total)

    motivos = list(dict.fromkeys(p["motivo"] for p in pendientes))
    if lineas and cliente["saldo_pendiente"] + total_f > cliente["limite_credito"]:
        motivos.append("credito_excedido")
    estado = "confirmado" if lineas and not motivos else "requiere_revision"
    entrega = fecha_entrega(cliente["dias_visita"], recibido)
    pedido = Pedido(cliente_id, estado, lineas, total_f, entrega.isoformat(), sustituciones,
                    pendientes, motivos)
    pedido.mensaje_cliente = mensaje_pedido(datos, pedido, recibido, entrega)
    return pedido


# --------------------------------------------------------------------------- mensaje


def saludo(recibido: datetime) -> str:
    if recibido.hour < 12:
        return "¡Buenos días!"
    return "¡Buenas tardes!" if recibido.hour < 19 else "¡Buenas noches!"


def _cantidad_texto(datos: Datos, sku: str, cantidad: int) -> str:
    prod = datos.producto(sku)
    unidad = prod["unidad_venta"] if cantidad == 1 else PLURAL.get(prod["unidad_venta"], prod["unidad_venta"] + "s")
    return f"{cantidad} {unidad} de {prod['nombre']}"


def _enumerar(partes: list[str]) -> str:
    return partes[0] if len(partes) == 1 else ", ".join(partes[:-1]) + " y " + partes[-1]


def mensaje_pedido(datos: Datos, pedido: Pedido, recibido: datetime, entrega: date) -> str:
    """Confirmación breve generada con plantilla: coherente con el cálculo por construcción."""
    partes = [saludo(recibido)]
    if pedido.lineas:
        detalle = _enumerar([_cantidad_texto(datos, l["sku"], l["cantidad"]) for l in pedido.lineas])
        partes.append(f"Recibimos su pedido: {detalle}, por un total de Q{pedido.total:,.2f}.")
    else:
        partes.append("Recibimos su mensaje.")
    for s in pedido.sustituciones:
        partes.append(f"{datos.producto(s['sku_solicitado'])['nombre']} está agotado; en su lugar le "
                      f"enviamos {datos.producto(s['sku_entregado'])['nombre']}.")
    if pedido.pendientes:
        textos = _enumerar([f"«{p['texto']}»" for p in pedido.pendientes])
        partes.append(f"Sobre {textos}, un asesor le confirmará.")
    if "credito_excedido" in pedido.motivos_revision:
        partes.append("Un asesor revisará su crédito antes de despachar el pedido.")
    elif pedido.estado == "requiere_revision" and not pedido.pendientes:
        partes.append("Un asesor lo confirmará.")
    if pedido.lineas:
        dia = f"{DIAS[entrega.weekday()]} {entrega.day} de {MESES[entrega.month - 1]}"
        verbo = "Entrega prevista para el" if pedido.estado == "requiere_revision" else "Entrega el"
        partes.append(f"{verbo} {dia}.")
    partes.append("¡Gracias!")
    return " ".join(partes)


def mensaje_fuera_de_alcance(recibido: datetime) -> str:
    return (f"{saludo(recibido)} Gracias por escribirnos. Su mensaje no incluye un pedido; "
            "un asesor le responderá pronto.")
