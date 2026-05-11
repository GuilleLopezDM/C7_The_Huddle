# Capa de datos de inventory-service: solo conoce inventory_db.
import logging
import os
import time

import psycopg2
from psycopg2.extras import RealDictCursor


# URL de conexion privada configurada por variables de entorno.
DATABASE_URL = os.getenv("DATABASE_URL")


def get_connection():
    # RealDictCursor devuelve filas tipo diccionario.
    return psycopg2.connect(DATABASE_URL, cursor_factory=RealDictCursor)


def init_db():
    # Crea la tabla de stock y tolera que la DB tarde unos segundos en estar lista.
    if not DATABASE_URL:
        raise RuntimeError("DATABASE_URL no configurada")

    for attempt in range(1, 11):
        try:
            with get_connection() as connection:
                with connection.cursor() as cursor:
                    # Tabla local de inventario; product_id no tiene FK para evitar base compartida.
                    cursor.execute(
                        """
                        CREATE TABLE IF NOT EXISTS inventory (
                            id SERIAL PRIMARY KEY,
                            product_id INTEGER UNIQUE NOT NULL,
                            available_stock INTEGER DEFAULT 0,
                            reserved_stock INTEGER DEFAULT 0,
                            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                        );
                        """
                    )
                connection.commit()
            logging.info("Base inventory_db inicializada")
            return
        except psycopg2.OperationalError as error:
            logging.warning("PostgreSQL inventory no disponible intento %s: %s", attempt, error)
            time.sleep(2)

    raise RuntimeError("No se pudo conectar a inventory_db")
