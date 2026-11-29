"""Configuración desde variables de entorno (archivo .env en Docker Compose)."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]


@dataclass(frozen=True)
class Config:
    datos: Path
    openrouter_api_key: str
    modelo: str
    mlflow_uri: str
    experimento: str
    timeout_modelo_s: float
    segundos_chequeo_salud: float


def cargar() -> Config:
    return Config(
        datos=Path(os.environ.get("DATOS_DIR", RAIZ / "datos_publicados")),
        openrouter_api_key=os.environ.get("OPENROUTER_API_KEY", ""),
        modelo=os.environ.get("OPENROUTER_MODEL", "google/gemini-2.5-flash-lite"),
        mlflow_uri=os.environ.get("MLFLOW_TRACKING_URI", "http://localhost:5000"),
        experimento=os.environ.get("MLFLOW_EXPERIMENTO", "novadistribuidora-pedidos"),
        timeout_modelo_s=float(os.environ.get("TIMEOUT_MODELO_S", "30")),
        segundos_chequeo_salud=float(os.environ.get("SEGUNDOS_CHEQUEO_SALUD", "10")),
    )
