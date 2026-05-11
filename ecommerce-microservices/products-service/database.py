# Capa de datos de products-service: solo conoce products_db.
import logging
import os
import time

import psycopg2
from psycopg2.extras import RealDictCursor


# URL privada de PostgreSQL recibida desde Docker Compose.
DATABASE_URL = os.getenv("DATABASE_URL")


def get_connection():
    # RealDictCursor simplifica serializar productos por nombre de columna.
    return psycopg2.connect(DATABASE_URL, cursor_factory=RealDictCursor)


def init_db():
    # Inicializa el esquema y reintenta mientras PostgreSQL termina de arrancar.
    if not DATABASE_URL:
        raise RuntimeError("DATABASE_URL no configurada")

    for attempt in range(1, 11):
        try:
            with get_connection() as connection:
                with connection.cursor() as cursor:
                    # Tabla local de catalogo; active permite baja logica.
                    cursor.execute(
                        """
                        CREATE TABLE IF NOT EXISTS products (
                            id SERIAL PRIMARY KEY,
                            name TEXT NOT NULL,
                            description TEXT,
                            price NUMERIC NOT NULL,
                            active BOOLEAN DEFAULT TRUE,
                            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                        );
                        """
                    )
                connection.commit()
            logging.info("Base products_db inicializada")
            return
        except psycopg2.OperationalError as error:
            logging.warning("PostgreSQL products no disponible intento %s: %s", attempt, error)
            time.sleep(2)

    raise RuntimeError("No se pudo conectar a products_db")
