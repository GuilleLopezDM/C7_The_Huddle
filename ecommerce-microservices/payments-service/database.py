# Capa de datos de payments-service: solo conoce payments_db.
import logging
import os
import time

import psycopg2
from psycopg2.extras import RealDictCursor


# URL de conexion privada recibida desde Docker Compose.
DATABASE_URL = os.getenv("DATABASE_URL")


def get_connection():
    # RealDictCursor facilita serializar pagos a JSON.
    return psycopg2.connect(DATABASE_URL, cursor_factory=RealDictCursor)


def init_db():
    # Crea la tabla y espera a que PostgreSQL este listo.
    if not DATABASE_URL:
        raise RuntimeError("DATABASE_URL no configurada")

    for attempt in range(1, 11):
        try:
            with get_connection() as connection:
                with connection.cursor() as cursor:
                    # Tabla local de pagos; order_id es una referencia logica al pedido.
                    cursor.execute(
                        """
                        CREATE TABLE IF NOT EXISTS payments (
                            id SERIAL PRIMARY KEY,
                            order_id INTEGER NOT NULL,
                            amount NUMERIC NOT NULL,
                            status TEXT NOT NULL,
                            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                        );
                        """
                    )
                connection.commit()
            logging.info("Base payments_db inicializada")
            return
        except psycopg2.OperationalError as error:
            logging.warning("PostgreSQL payments no disponible intento %s: %s", attempt, error)
            time.sleep(2)

    raise RuntimeError("No se pudo conectar a payments_db")
