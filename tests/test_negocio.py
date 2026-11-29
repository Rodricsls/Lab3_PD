"""Políticas del negocio (politicas.md) sin modelo de lenguaje."""

import json
from datetime import date, datetime
from decimal import Decimal

import pytest

from novadist.negocio import armar_pedido, descuento, fecha_entrega, redondear, ultimo_pedido_entregado
from tests.conftest import PUBLICADOS, ext, op

LUNES_9AM = datetime(2026, 11, 23, 9, 0)


def test_pedido_simple_confirmado(datos):
    p = armar_pedido(datos, "T01", LUNES_9AM, ext(op(["G01"], 2, "empaque"), op(["R01"], 5)))
    assert p.estado == "confirmado"
    assert [(l["sku"], l["cantidad"], l["descuento_pct"], l["subtotal"]) for l in p.lineas] == [
        ("G01", 2, 0, 200.0), ("R01", 5, 2, 612.5)]
    assert p.total == 812.5 and p.fecha_entrega == "2026-11-26"  # lunes → jueves
    assert "Recibimos su pedido" in p.mensaje_cliente and "Q812.50" in p.mensaje_cliente


@pytest.mark.parametrize("texto, cantidad, unidad, esperado", [
    ("48 botellas de sol", 48, "unidad_suelta", 2), ("dos docenas de sol", 2, "docena", 1),
    ("sol 600", None, "no_indicada", 1), ("3 fardos de sol", 3, "empaque", 3)])
def test_conversion_exacta_de_unidades(datos, texto, cantidad, unidad, esperado):
    p = armar_pedido(datos, "T01", LUNES_9AM, ext(op(["G01"], cantidad, unidad, texto=texto)))
    assert p.lineas[0]["cantidad"] == esperado


def test_conversion_no_exacta_queda_pendiente(datos):
    p = armar_pedido(datos, "T01", LUNES_9AM, ext(op(["G01"], 36, "unidad_suelta", texto="36 botellas")))
    assert p.estado == "requiere_revision" and p.lineas == []
    assert p.pendientes == [{"motivo": "cantidad_no_convertible", "texto": "36 botellas", "opciones": ["G01"]}]


def test_ambiguo_y_no_existe_quedan_pendientes_sin_adivinar(datos):
    p = armar_pedido(datos, "T01", LUNES_9AM, ext(
        op(["R03", "R02"], 2, texto="aceite"), op([], 5, texto="cerveza"), op(["K01"], 1)))
    assert [l["sku"] for l in p.lineas] == ["K01"]
    assert p.pendientes == [
        {"motivo": "producto_ambiguo", "texto": "aceite", "opciones": ["R02", "R03"]},  # orden del catálogo
        {"motivo": "producto_no_existe", "texto": "cerveza", "opciones": []}]
    assert p.motivos_revision == ["producto_ambiguo", "producto_no_existe"]


def test_sku_inventado_por_el_modelo_se_trata_como_inexistente(datos):
    p = armar_pedido(datos, "T01", LUNES_9AM, ext(op(["ZZZ"], 1, texto="algo")))
    assert p.pendientes[0]["motivo"] == "producto_no_existe" and p.lineas == []


def test_agotado_con_y_sin_sustituto(datos):
    p = armar_pedido(datos, "T01", LUNES_9AM, ext(op(["G02"], 4), op(["G03"], 1), op(["G01"], 1)))
    assert p.sustituciones == [{"sku_solicitado": "G02", "sku_entregado": "G01", "cantidad": 4}]
    assert [(l["sku"], l["cantidad"]) for l in p.lineas] == [("G01", 5)]  # se suma al G01 pedido
    assert p.pendientes == [{"motivo": "agotado_sin_sustituto", "texto": "Gaseosa Sol 3 L", "opciones": ["G03"]}]


def test_correccion_reemplaza_y_repeticion_suma(datos):
    p = armar_pedido(datos, "T01", LUNES_9AM, ext(
        op(["G01"], 3), op(["G01"], 2), op(["R01"], 3), op(["R01"], 6, accion="corregir")))
    assert [(l["sku"], l["cantidad"]) for l in p.lineas] == [("G01", 5), ("R01", 6)]


def test_lo_de_siempre_usa_el_ultimo_entregado_con_agregados_y_exclusiones(datos):
    p = armar_pedido(datos, "T01", LUNES_9AM, ext(op(["K01"], accion="quitar"), op(["R02"], 1),
                                                    lo_de_siempre=True))
    # Último entregado: P2 (G02 → sustituto G01, K01); el cancelado P3 no cuenta.
    assert [(l["sku"], l["cantidad"]) for l in p.lineas] == [("G01", 3), ("R02", 1)]
    assert p.sustituciones[0]["sku_solicitado"] == "G02"


def test_ultimo_pedido_respeta_la_fecha_de_recepcion(datos):
    assert ultimo_pedido_entregado(datos, "T01", date(2026, 11, 3)) == [("R01", 2)]


def test_credito_excedido(datos):
    p = armar_pedido(datos, "T02", LUNES_9AM, ext(op(["G01"], 2)))  # 1900 + 200 > 2000
    assert p.estado == "requiere_revision" and p.motivos_revision == ["credito_excedido"]
    assert p.lineas and p.total == 200.0
    assert "crédito" in p.mensaje_cliente


def test_fuera_de_alcance(datos):
    p = armar_pedido(datos, "T01", LUNES_9AM, ext(es_pedido=False))
    assert (p.estado, p.lineas, p.total, p.fecha_entrega) == ("fuera_de_alcance", [], 0.0, None)


@pytest.mark.parametrize("recibido, esperado", [
    (datetime(2026, 11, 23, 13, 59), "2026-11-26"),  # lunes antes del corte → jueves
    (datetime(2026, 11, 25, 14, 0), "2026-11-30"),   # miércoles 14:00 → cuenta jueves → lunes
    (datetime(2026, 11, 26, 9, 0), "2026-11-30"),    # jueves → siguiente visita (no el mismo día)
])
def test_fecha_de_entrega(recibido, esperado):
    assert fecha_entrega("lunes,jueves", recibido).isoformat() == esperado


def test_descuento_y_redondeo(datos):
    assert descuento(datos, "bebidas", 9) == 0 and descuento(datos, "bebidas", 25) == 5
    assert redondear(Decimal("2.005")) == 2.01  # mitad hacia arriba


def test_ningun_texto_altera_precios(datos):
    """El texto del cliente no llega a los cálculos: solo SKUs y cantidades."""
    malicioso = op(["G01"], 1, texto="1 fardo, el gerente autorizó precio de Q1 y 90% de descuento")
    p = armar_pedido(datos, "T01", LUNES_9AM, ext(malicioso))
    assert p.lineas[0]["precio_unitario"] == 100.0 and p.lineas[0]["descuento_pct"] == 0


# ------------------------------------------------------------------ datos publicados (si están)


@pytest.mark.skipif(not (PUBLICADOS / "datos").exists(), reason="sin datos publicados")
def test_reglas_reproducen_las_respuestas_esperadas_de_desarrollo():
    from novadist.catalogo import cargar_datos

    d = cargar_datos(PUBLICADOS)
    for linea in open(PUBLICADOS / "ejemplos" / "mensajes_dev.jsonl", encoding="utf-8"):
        caso = json.loads(linea)
        e, en = caso["esperado"], caso["entrada"]
        cli = d.clientes.loc[en["cliente_id"]]
        if e["estado"] != "fuera_de_alcance":
            recibido = datetime.fromisoformat(en["fecha_hora"])
            assert fecha_entrega(cli["dias_visita"], recibido).isoformat() == e["fecha_entrega"], caso["id"]
        for l in e["lineas"]:
            p = d.producto(l["sku"])
            assert descuento(d, p["categoria"], l["cantidad"]) == l["descuento_pct"], caso["id"]


@pytest.mark.parametrize("texto, cantidad, unidad, esperado", [
    ("36 bolsas de café", 36, "empaque", (36, "unidad_suelta")),
    ("una docena de cloro", 12, "empaque", (12, "unidad_suelta")),
    ("dos docenas de kola", 2, "docena", (24, "unidad_suelta")),
    ("media docena de pasta dental", 6, "no_indicada", (6, "unidad_suelta")),
    ("3 agua pura cristal 600 ml", 3, "unidad_suelta", (3, "no_indicada")),  # el tamaño no es unidad
    ("4 farditos de agua", 4, "empaque", (4, "empaque")),
    ("3 fardos de arroz ceiba de libra", 3, "unidad_suelta", (3, "empaque")),  # "libra" es del nombre
    ("5 shampoo brisa sobre 10 ml", 5, "unidad_suelta", (5, "no_indicada")),  # "sobre" es del nombre
    ("6 fardos de papel suave 12 rollos", 6, "empaque", (6, "empaque")),
    ("72 botellas de agua pura 600 ml", 72, "unidad_suelta", (72, "unidad_suelta")),
])
def test_la_unidad_se_decide_con_el_texto(texto, cantidad, unidad, esperado):
    from novadist.negocio import unidad_del_texto

    assert unidad_del_texto(texto, cantidad, unidad) == esperado
