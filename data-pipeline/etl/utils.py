import os
import time
from pathlib import Path

import psycopg2
from dotenv import load_dotenv
from sqlalchemy import create_engine, text

# Cargar .env desde la raiz del proyecto
_PROJECT_ROOT = Path(__file__).resolve().parents[2]
load_dotenv(_PROJECT_ROOT / ".env")


class DatabaseConnector:
    """Conexion a PostgreSQL usando credenciales de .env."""

    def __init__(self):
        self.host = os.getenv("PG_HOST", "localhost")
        self.port = os.getenv("PG_PORT", "5432")
        self.user = os.getenv("PG_USER", "postgres")
        self.password = os.getenv("PG_PASSWORD", "")
        self.database = os.getenv("PG_DATABASE", "mercado_automotriz")

    @property
    def _url(self) -> str:
        return (
            f"postgresql+psycopg2://{self.user}:{self.password}"
            f"@{self.host}:{self.port}/{self.database}"
        )

    def get_engine(self):
        """Retorna un SQLAlchemy Engine."""
        return create_engine(self._url)

    def get_connection(self):
        """Retorna una conexion raw psycopg2."""
        return psycopg2.connect(
            host=self.host,
            port=self.port,
            user=self.user,
            password=self.password,
            dbname=self.database,
        )


def log_etl(engine, fuente: str, registros: int, duracion: float,
            status: str = "success", mensaje: str | None = None):
    """Inserta un registro en mercado.etl_log."""
    with engine.connect() as conn:
        conn.execute(
            text("""
                INSERT INTO mercado.etl_log (fuente, registros, duracion_seg, status, mensaje)
                VALUES (:fuente, :registros, :duracion, :status, :mensaje)
            """),
            {
                "fuente": fuente,
                "registros": registros,
                "duracion": round(duracion, 2),
                "status": status,
                "mensaje": mensaje,
            },
        )
        conn.commit()
