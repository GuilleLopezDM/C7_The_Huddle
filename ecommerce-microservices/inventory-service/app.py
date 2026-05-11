# Servicio de inventario: administra stock disponible y reservado por producto.
import logging
import os
from functools import wraps

import jwt
import psycopg2
from flask import Flask, g, jsonify, request

from database import get_connection, init_db


# Logs para ver reservas, liberaciones y errores de stock.
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

# Aplicacion Flask del microservicio de inventario.
app = Flask(__name__)

# Secreto compartido para validar JWT en todas las operaciones de inventario.
JWT_SECRET = os.getenv("JWT_SECRET")
JWT_ALGORITHM = "HS256"


def json_error(status_code, error, message):
    # Estandariza errores JSON.
    response = jsonify({"error": error, "message": message})
    response.status_code = status_code
    return response


def decode_authorization_header():
    # Extrae token Bearer del header Authorization.
    authorization = request.headers.get("Authorization", "")
    if not authorization.startswith("Bearer "):
        return None

    token = authorization.replace("Bearer ", "", 1).strip()
    if not token:
        return None

    return jwt.decode(token, JWT_SECRET, algorithms=[JWT_ALGORITHM])


def jwt_required(route_handler):
    # Todo endpoint de inventario esta protegido porque altera o revela stock.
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


def parse_positive_int(value):
    # Convierte valores a entero positivo para ids y cantidades.
    try:
        parsed_value = int(value)
    except (TypeError, ValueError):
        return None
    return parsed_value if parsed_value > 0 else None


def parse_non_negative_int(value):
    # Permite cero para stock disponible, pero rechaza numeros negativos.
    try:
        parsed_value = int(value)
    except (TypeError, ValueError):
        return None
    return parsed_value if parsed_value >= 0 else None


def serialize_inventory(item):
    # Convierte una fila de inventory_db a contrato JSON.
    return {
        "id": item["id"],
        "product_id": item["product_id"],
        "available_stock": item["available_stock"],
        "reserved_stock": item["reserved_stock"],
        "updated_at": item["updated_at"].isoformat() if item.get("updated_at") else None,
    }


@app.errorhandler(404)
def handle_not_found(_error):
    # Respuesta uniforme para recursos no encontrados.
    return json_error(404, "Not Found", "Recurso no encontrado")


@app.errorhandler(500)
def handle_internal_error(_error):
    # Loguea errores inesperados para diagnostico.
    logging.exception("Error inesperado")
    return json_error(500, "Internal Server Error", "Error inesperado")


@app.get("/health")
def health():
    # Endpoint publico de salud del servicio.
    return jsonify({"status": "ok", "service": "inventory-service"})


@app.get("/inventory/<int:product_id>")
@jwt_required
def get_inventory(product_id):
    # Consulta stock de un producto para clientes autorizados.
    try:
        with get_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    SELECT id, product_id, available_stock, reserved_stock, updated_at
                    FROM inventory
                    WHERE product_id = %s;
                    """,
                    (product_id,),
                )
                item = cursor.fetchone()
    except psycopg2.Error:
        logging.exception("Error consultando inventario")
        return json_error(500, "Internal Server Error", "Error inesperado")

    if not item:
        return json_error(404, "Not Found", "Inventario no encontrado")

    return jsonify({"inventory": serialize_inventory(item)})


@app.put("/inventory/<int:product_id>")
@jwt_required
def update_inventory(product_id):
    # Crea o actualiza stock usando upsert sobre product_id.
    data = request.get_json(silent=True) or {}
    available_stock = parse_non_negative_int(data.get("available_stock"))
    if available_stock is None:
        return json_error(400, "Bad Request", "Datos inválidos")

    try:
        with get_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    INSERT INTO inventory (product_id, available_stock, reserved_stock, updated_at)
                    VALUES (%s, %s, 0, CURRENT_TIMESTAMP)
                    ON CONFLICT (product_id)
                    DO UPDATE SET
                        available_stock = EXCLUDED.available_stock,
                        updated_at = CURRENT_TIMESTAMP
                    RETURNING id, product_id, available_stock, reserved_stock, updated_at;
                    """,
                    (product_id, available_stock),
                )
                item = cursor.fetchone()
            connection.commit()
    except psycopg2.Error:
        logging.exception("Error actualizando inventario")
        return json_error(500, "Internal Server Error", "Error inesperado")

    logging.info("Stock actualizado producto=%s disponible=%s", product_id, available_stock)
    return jsonify({"inventory": serialize_inventory(item)})


@app.post("/inventory/reserve")
@jwt_required
def reserve_stock():
    # Reserva stock de forma transaccional para evitar sobreventa.
    data = request.get_json(silent=True) or {}
    product_id = parse_positive_int(data.get("product_id"))
    quantity = parse_positive_int(data.get("quantity"))
    order_id = parse_positive_int(data.get("order_id"))

    if not product_id or not quantity or not order_id:
        return json_error(400, "Bad Request", "Datos inválidos")

    try:
        with get_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    SELECT id, product_id, available_stock, reserved_stock, updated_at
                    FROM inventory
                    WHERE product_id = %s
                    FOR UPDATE;
                    """,
                    (product_id,),
                )
                item = cursor.fetchone()

                if not item or item["available_stock"] < quantity:
                    connection.rollback()
                    return json_error(409, "INSUFFICIENT_STOCK", "No hay stock suficiente")

                cursor.execute(
                    """
                    UPDATE inventory
                    SET available_stock = available_stock - %s,
                        reserved_stock = reserved_stock + %s,
                        updated_at = CURRENT_TIMESTAMP
                    WHERE product_id = %s
                    RETURNING id, product_id, available_stock, reserved_stock, updated_at;
                    """,
                    (quantity, quantity, product_id),
                )
                updated_item = cursor.fetchone()
            connection.commit()
    except psycopg2.Error:
        logging.exception("Error reservando stock")
        return json_error(500, "Internal Server Error", "Error inesperado")

    logging.info("Stock reservado producto=%s cantidad=%s pedido=%s", product_id, quantity, order_id)
    return jsonify({"message": "Stock reservado", "inventory": serialize_inventory(updated_item)})


@app.post("/inventory/release")
@jwt_required
def release_stock():
    # Libera stock reservado cuando un pedido o pago falla.
    data = request.get_json(silent=True) or {}
    product_id = parse_positive_int(data.get("product_id"))
    quantity = parse_positive_int(data.get("quantity"))
    order_id = parse_positive_int(data.get("order_id"))

    if not product_id or not quantity or not order_id:
        return json_error(400, "Bad Request", "Datos inválidos")

    try:
        with get_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    SELECT id, product_id, available_stock, reserved_stock, updated_at
                    FROM inventory
                    WHERE product_id = %s
                    FOR UPDATE;
                    """,
                    (product_id,),
                )
                item = cursor.fetchone()

                if not item:
                    connection.rollback()
                    return json_error(404, "Not Found", "Inventario no encontrado")

                released_quantity = min(quantity, item["reserved_stock"])
                cursor.execute(
                    """
                    UPDATE inventory
                    SET available_stock = available_stock + %s,
                        reserved_stock = reserved_stock - %s,
                        updated_at = CURRENT_TIMESTAMP
                    WHERE product_id = %s
                    RETURNING id, product_id, available_stock, reserved_stock, updated_at;
                    """,
                    (released_quantity, released_quantity, product_id),
                )
                updated_item = cursor.fetchone()
            connection.commit()
    except psycopg2.Error:
        logging.exception("Error liberando stock")
        return json_error(500, "Internal Server Error", "Error inesperado")

    logging.info("Stock liberado producto=%s cantidad=%s pedido=%s", product_id, released_quantity, order_id)
    return jsonify({"message": "Stock liberado", "inventory": serialize_inventory(updated_item)})


if __name__ == "__main__":
    # Sin secreto JWT no se puede validar ninguna operacion protegida.
    if not JWT_SECRET:
        raise RuntimeError("JWT_SECRET no configurado")
    init_db()
    app.run(host="0.0.0.0", port=5000)
