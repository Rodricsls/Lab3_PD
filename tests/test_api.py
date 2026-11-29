"""Contrato de la API con un extractor falso: sin modelo, sin MLflow."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from novadist.api.main import Contexto, crear_app
from novadist.extraccion import Resultado, esquema_restringido
from tests.conftest import ext, op

VALIDA = {"cliente_id": "T01", "fecha_hora": "2026-11-23T15:20", "mensajes": ["mándeme 2 fardos de sol 600"]}


class ExtractorFalso:
    modelo = "falso/modelo"

    def __init__(self, extraccion=None, falla=False):
        self.extraccion = extraccion or ext(op(["G01"], 2, "empaque", texto="2 fardos de sol 600"))
        self.falla, self.llamadas = falla, 0

    def extraer(self, mensajes):
        self.llamadas += 1
        if self.falla:
            raise TimeoutError("proveedor sin respuesta")
        return Resultado(self.extraccion, 0.0001, 100, 20, 0.01)


@pytest.fixture
def cliente(datos):
    estado = {"mlflow": True, "clave_openrouter": True}
    ctx = Contexto(datos, ExtractorFalso(), {k: (lambda k=k: estado[k]) for k in estado})
    with TestClient(crear_app(lambda: ctx, monitorear=False)) as c:
        yield c, ctx, estado


def test_respuesta_cumple_el_contrato(cliente):
    c, _, _ = cliente
    r = c.post("/v1/pedidos/interpretar", json=VALIDA)
    assert r.status_code == 200
    cuerpo = r.json()
    assert list(cuerpo) == ["cliente_id", "estado", "lineas", "total", "fecha_entrega", "sustituciones",
                            "pendientes", "motivos_revision", "mensaje_cliente"]
    assert cuerpo["estado"] == "confirmado" and cuerpo["total"] == 200.0
    assert cuerpo["lineas"] == [{"sku": "G01", "cantidad": 2, "precio_unitario": 100.0,
                                 "descuento_pct": 0, "subtotal": 200.0}]
    assert cuerpo["fecha_entrega"] == "2026-11-26"  # lunes 15:20 → cuenta martes → jueves


@pytest.mark.parametrize("cambio, texto", [
    ({"mensajes": []}, "mensajes"),
    ({"mensajes": ["   "]}, "vacía"),
    ({"fecha_hora": "23/11/2026 15:20"}, "AAAA-MM-DDTHH:MM"),
    ({"fecha_hora": "2026-13-40T10:00"}, "AAAA-MM-DDTHH:MM"),
    ({"cliente_id": ""}, "cliente_id"),
])
def test_solicitud_invalida_responde_422_explicando(cliente, cambio, texto):
    c, _, _ = cliente
    r = c.post("/v1/pedidos/interpretar", json=VALIDA | cambio)
    assert r.status_code == 422 and texto in r.json()["detail"]


@pytest.mark.parametrize("campo", ["cliente_id", "fecha_hora", "mensajes"])
def test_campo_faltante_responde_422(cliente, campo):
    c, _, _ = cliente
    cuerpo = {k: v for k, v in VALIDA.items() if k != campo}
    r = c.post("/v1/pedidos/interpretar", json=cuerpo)
    assert r.status_code == 422 and campo in r.json()["detail"]


def test_cliente_inexistente_responde_404(cliente):
    c, ctx, _ = cliente
    r = c.post("/v1/pedidos/interpretar", json=VALIDA | {"cliente_id": "X999"})
    assert r.status_code == 404 and "X999" in r.json()["detail"]
    assert ctx.extractor.llamadas == 0  # no se gasta una llamada al modelo


def test_fuera_de_alcance_sin_lineas_ni_fecha(cliente):
    c, ctx, _ = cliente
    ctx.extractor = ExtractorFalso(ext(es_pedido=False))
    cuerpo = c.post("/v1/pedidos/interpretar", json=VALIDA).json()
    assert (cuerpo["estado"], cuerpo["lineas"], cuerpo["total"], cuerpo["fecha_entrega"]) == (
        "fuera_de_alcance", [], 0.0, None)


def test_modelo_caido_responde_503_tras_reintentar(cliente):
    c, ctx, _ = cliente
    ctx.extractor = ExtractorFalso(falla=True)
    r = c.post("/v1/pedidos/interpretar", json=VALIDA)
    assert r.status_code == 503 and ctx.extractor.llamadas == 2


def test_health_ok_y_degradado(cliente):
    c, ctx, estado = cliente
    assert c.get("/health").json()["estado"] == "ok"
    estado["mlflow"] = False
    ctx.revisar()
    r = c.get("/health")
    assert r.status_code == 200 and r.json()["estado"] == "degradado" and "mlflow" in r.json()["motivo"]


def test_esquema_del_modelo_solo_admite_skus_del_catalogo(datos):
    esquema = esquema_restringido(datos)
    bueno = {"es_pedido": True, "lo_de_siempre": False, "operaciones": [
        {"accion": "agregar", "texto": "x", "skus": ["G01"], "cantidad": 1, "unidad": "empaque"}]}
    esquema.model_validate(bueno)
    malo = bueno | {"operaciones": [bueno["operaciones"][0] | {"skus": ["INVENTADO"]}]}
    with pytest.raises(ValidationError):
        esquema.model_validate(malo)
