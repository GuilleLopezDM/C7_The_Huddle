# Capa de datos de auth-service: solo conoce la base auth_db.
import logging
import os
import time

import psycopg2
from psycopg2.extras import RealDictCursor


# URL de conexion inyectada por Docker Compose mediante variables de entorno.
DATABASE_URL = os.getenv("DATABASE_URL")


def get_connection():
    # RealDictCursor permite acceder a columnas por nombre en app.py.
    return psycopg2.connect(DATABASE_URL, cursor_factory=RealDictCursor)


def init_db():
    # Crea la tabla necesaria y espera a PostgreSQL durante el arranque.
    if not DATABASE_URL:
        raise RuntimeError("DATABASE_URL no configurada")

    for attempt in range(1, 11):
        try:
            with get_connection() as connection:
                with connection.cursor() as cursor:
                    # Tabla privada del servicio: usuarios y hashes de password.
                    cursor.execute(
                        """
                        CREATE TABLE IF NOT EXISTS users (
                            id SERIAL PRIMARY KEY,
                            email TEXT UNIQUE NOT NULL,
                            password_hash TEXT NOT NULL,
                            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                        );
                        """
                    )
                connection.commit()
            logging.info("Base auth_db inicializada")
            return
        except psycopg2.OperationalError as error:
            logging.warning("PostgreSQL auth no disponible intento %s: %s", attempt, error)
            time.sleep(2)

    raise RuntimeError("No se pudo conectar a auth_db")
