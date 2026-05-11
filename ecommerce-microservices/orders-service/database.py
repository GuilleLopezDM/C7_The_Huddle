# Capa de datos de orders-service: solo conoce orders_db.
import logging
import os
import time

import psycopg2
from psycopg2.extras import RealDictCursor


# URL privada a PostgreSQL, armada desde variables de entorno.
DATABASE_URL = os.getenv("DATABASE_URL")


def get_connection():
    # RealDictCursor permite usar order["status"] y nombres de columna.
    return psycopg2.connect(DATABASE_URL, cursor_factory=RealDictCursor)


def init_db():
    # Inicializa tabla de pedidos y reintenta si PostgreSQL aun esta levantando.
    if not DATABASE_URL:
        raise RuntimeError("DATABASE_URL no configurada")

    for attempt in range(1, 11):
        try:
            with get_connection() as connection:
                with connection.cursor() as cursor:
                    # Tabla local de pedidos; product_id y user_id son referencias logicas, no FKs.
                    cursor.execute(
                        """
                        CREATE TABLE IF NOT EXISTS orders (
                            id SERIAL PRIMARY KEY,
                            user_id INTEGER NOT NULL,
                            product_id INTEGER NOT NULL,
                            quantity INTEGER NOT NULL,
                            total_amount NUMERIC,
                            status TEXT NOT NULL,
                            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                        );
                        """
                    )
                connection.commit()
            logging.info("Base orders_db inicializada")
            return
        except psycopg2.OperationalError as error:
            logging.warning("PostgreSQL orders no disponible intento %s: %s", attempt, error)
            time.sleep(2)

    raise RuntimeError("No se pudo conectar a orders_db")
