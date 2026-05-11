# Servicio de productos: administra el catalogo y deja publicas las consultas GET.
import logging
import os
from decimal import Decimal
from functools import wraps

import jwt
import psycopg2
from flask import Flask, g, jsonify, request

from database import get_connection, init_db


# Logs basicos para operaciones CRUD y errores inesperados.
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

# Aplicacion Flask del microservicio de catalogo.
app = Flask(__name__)

# Secreto compartido para validar JWT en operaciones de escritura.
JWT_SECRET = os.getenv("JWT_SECRET")
JWT_ALGORITHM = "HS256"


def json_error(status_code, error, message):
    # Respuesta de error consistente en formato JSON.
    response = jsonify({"error": error, "message": message})
    response.status_code = status_code
    return response


def decode_authorization_header():
    # Extrae el token Bearer cuando una ruta protegida lo necesita.
    authorization = request.headers.get("Authorization", "")
    if not authorization.startswith("Bearer "):
        return None

    token = authorization.replace("Bearer ", "", 1).strip()
    if not token:
        return None

    return jwt.decode(token, JWT_SECRET, algorithms=[JWT_ALGORITHM])


def jwt_required(route_handler):
    # Protege POST, PUT y DELETE sin cerrar los GET publicos del catalogo.
    @wraps(route_handler)
    def wrapper(*args, **kwargs):
        try:
            payload = decode_authorization_header()
            if not payload:
                return json_error(401, "Unauthorized", "Token faltante o inválido")
            g.current_user = payload
        except jwt.ExpiredSignatureError:
            return json_error(401, "Unauthorized", "Token expirado")
        except jwt.InvalidTokenError:
            return json_error(401, "Unauthorized", "Token faltante o inválido")

        return route_handler(*args, **kwargs)

    return wrapper


def to_float(value):
    # Convierte Decimal a float para que jsonify pueda serializar el precio.
    if isinstance(value, Decimal):
        return float(value)
    return value


def serialize_product(product):
    # Traduce una fila de products_db a JSON de API.
    return {
        "id": product["id"],
        "name": product["name"],
        "description": product["description"],
        "price": to_float(product["price"]),
        "active": product["active"],
        "created_at": product["created_at"].isoformat() if product.get("created_at") else None,
    }


def validate_product_payload(data, require_all_fields):
    # Valida datos requeridos al crear y datos parciales al actualizar.
    name = data.get("name")
    price = data.get("price")

    if require_all_fields and (not isinstance(name, str) or not name.strip()):
        return False
    if require_all_fields and price is None:
        return False
    if "name" in data and (not isinstance(name, str) or not name.strip()):
        return False
    if "price" in data:
        try:
            return float(price) > 0
        except (TypeError, ValueError):
            return False

    return True


@app.errorhandler(404)
def handle_not_found(_error):
    # Error uniforme para rutas o productos inexistentes.
    return json_error(404, "Not Found", "Recurso no encontrado")


@app.errorhandler(500)
def handle_internal_error(_error):
    # Loguea excepciones inesperadas y evita filtrar detalles internos.
    logging.exception("Error inesperado")
    return json_error(500, "Internal Server Error", "Error inesperado")


@app.get("/health")
def health():
    # Endpoint publico para health checks de Docker o curl.
    return jsonify({"status": "ok", "service": "products-service"})


@app.get("/products")
def list_products():
    # GET publico: el catalogo puede consultarse sin token.
    try:
        with get_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    SELECT id, name, description, price, active, created_at
                    FROM products
                    WHERE active = TRUE
                    ORDER BY id;
                    """
                )
                products = cursor.fetchall()
    except psycopg2.Error:
        logging.exception("Error listando productos")
        return json_error(500, "Internal Server Error", "Error inesperado")

    return jsonify({"products": [serialize_product(product) for product in products]})


@app.get("/products/<int:product_id>")
def get_product(product_id):
    # GET publico para validar productos desde orders-service.
    product = find_active_product(product_id)
    if not product:
        return json_error(404, "Not Found", "Producto no encontrado")

    return jsonify({"product": serialize_product(product)})


@app.post("/products")
@jwt_required
def create_product():
    # Crea productos solo si el cliente presenta un JWT valido.
    data = request.get_json(silent=True) or {}
    if not validate_product_payload(data, require_all_fields=True):
        return json_error(400, "Bad Request", "Datos inválidos")

    try:
        with get_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    INSERT INTO products (name, description, price)
                    VALUES (%s, %s, %s)
                    RETURNING id, name, description, price, active, created_at;
                    """,
                    (data["name"].strip(), data.get("description"), data["price"]),
                )
                product = cursor.fetchone()
            connection.commit()
    except psycopg2.Error:
        logging.exception("Error creando producto")
        return json_error(500, "Internal Server Error", "Error inesperado")

    logging.info("Producto creado: %s", product["id"])
    return jsonify({"product": serialize_product(product)}), 201


@app.put("/products/<int:product_id>")
@jwt_required
def update_product(product_id):
    # Actualiza campos permitidos sin tocar columnas internas.
    data = request.get_json(silent=True) or {}
    if not data or not validate_product_payload(data, require_all_fields=False):
        return json_error(400, "Bad Request", "Datos inválidos")

    allowed_fields = {
        "name": data.get("name").strip() if isinstance(data.get("name"), str) else None,
        "description": data.get("description"),
        "price": data.get("price"),
    }
    updates = []
    values = []
    for field_name, field_value in allowed_fields.items():
        if field_name in data:
            updates.append(f"{field_name} = %s")
            values.append(field_value)

    if not updates:
        return json_error(400, "Bad Request", "Datos inválidos")

    values.append(product_id)

    try:
        with get_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    f"""
                    UPDATE products
                    SET {", ".join(updates)}
                    WHERE id = %s AND active = TRUE
                    RETURNING id, name, description, price, active, created_at;
                    """,
                    values,
                )
                product = cursor.fetchone()
            connection.commit()
    except psycopg2.Error:
        logging.exception("Error actualizando producto")
        return json_error(500, "Internal Server Error", "Error inesperado")

    if not product:
        return json_error(404, "Not Found", "Producto no encontrado")

    logging.info("Producto actualizado: %s", product_id)
    return jsonify({"product": serialize_product(product)})


@app.delete("/products/<int:product_id>")
@jwt_required
def delete_product(product_id):
    # Baja logica: mantiene historial y oculta el producto del catalogo publico.
    try:
        with get_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    UPDATE products
                    SET active = FALSE
                    WHERE id = %s AND active = TRUE
                    RETURNING id, name, description, price, active, created_at;
                    """,
                    (product_id,),
                )
                product = cursor.fetchone()
            connection.commit()
    except psycopg2.Error:
        logging.exception("Error desactivando producto")
        return json_error(500, "Internal Server Error", "Error inesperado")

    if not product:
        return json_error(404, "Not Found", "Producto no encontrado")

    logging.info("Producto desactivado: %s", product_id)
    return jsonify({"product": serialize_product(product)})


def find_active_product(product_id):
    # Busca solo productos activos para no exponer eliminados logicamente.
    try:
        with get_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    SELECT id, name, description, price, active, created_at
                    FROM products
                    WHERE id = %s AND active = TRUE;
                    """,
                    (product_id,),
                )
                return cursor.fetchone()
    except psycopg2.Error:
        logging.exception("Error consultando producto")
        raise


if __name__ == "__main__":
    # Sin JWT_SECRET no se pueden proteger escrituras.
    if not JWT_SECRET:
        raise RuntimeError("JWT_SECRET no configurado")
    init_db()
    app.run(host="0.0.0.0", port=5000)
