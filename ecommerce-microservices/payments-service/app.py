# Servicio de pagos: simula cobros, rechazos y reembolsos.
import logging
import os
from decimal import Decimal
from functools import wraps

import jwt
import psycopg2
from flask import Flask, g, jsonify, request

from database import get_connection, init_db


# Logs para auditar pagos aprobados, rechazados y reembolsados.
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

# Aplicacion Flask del microservicio de pagos.
app = Flask(__name__)

# Secreto compartido para validar solicitudes firmadas con JWT.
JWT_SECRET = os.getenv("JWT_SECRET")
JWT_ALGORITHM = "HS256"


def json_error(status_code, error, message):
    # Estandariza respuestas de error en JSON.
    response = jsonify({"error": error, "message": message})
    response.status_code = status_code
    return response


def decode_authorization_header():
    # Extrae el token Bearer del header Authorization.
    authorization = request.headers.get("Authorization", "")
    if not authorization.startswith("Bearer "):
        return None

    token = authorization.replace("Bearer ", "", 1).strip()
    if not token:
        return None

    return jwt.decode(token, JWT_SECRET, algorithms=[JWT_ALGORITHM])


def jwt_required(route_handler):
    # Protege todas las rutas de pagos con JWT.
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
    # Convierte order_id/payment_id a entero positivo.
    try:
        parsed_value = int(value)
    except (TypeError, ValueError):
        return None
    return parsed_value if parsed_value > 0 else None


def parse_amount(value):
    # Usa Decimal para representar montos sin errores de punto flotante.
    try:
        return Decimal(str(value))
    except Exception:
        return None


def serialize_payment(payment):
    # Convierte una fila de payments_db al formato JSON de la API.
    return {
        "id": payment["id"],
        "order_id": payment["order_id"],
        "amount": float(payment["amount"]),
        "status": payment["status"],
        "created_at": payment["created_at"].isoformat() if payment.get("created_at") else None,
    }


@app.errorhandler(404)
def handle_not_found(_error):
    # Respuesta uniforme para rutas o pagos inexistentes.
    return json_error(404, "Not Found", "Recurso no encontrado")


@app.errorhandler(500)
def handle_internal_error(_error):
    # Registra errores no controlados sin exponer detalles internos.
    logging.exception("Error inesperado")
    return json_error(500, "Internal Server Error", "Error inesperado")


@app.get("/health")
def health():
    # Endpoint publico de salud para verificar el contenedor.
    return jsonify({"status": "ok", "service": "payments-service"})


@app.post("/payments")
@jwt_required
def create_payment():
    # Simula un pago: montos positivos aprueban salvo que force_reject sea true.
    data = request.get_json(silent=True) or {}
    order_id = parse_positive_int(data.get("order_id"))
    amount = parse_amount(data.get("amount"))
    force_reject = bool(data.get("force_reject", False))

    if not order_id or amount is None:
        return json_error(400, "Bad Request", "Datos inválidos")

    status = "REJECTED" if amount <= 0 or force_reject else "APPROVED"

    try:
        with get_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    INSERT INTO payments (order_id, amount, status)
                    VALUES (%s, %s, %s)
                    RETURNING id, order_id, amount, status, created_at;
                    """,
                    (order_id, amount, status),
                )
                payment = cursor.fetchone()
            connection.commit()
    except psycopg2.Error:
        logging.exception("Error registrando pago")
        return json_error(500, "Internal Server Error", "Error inesperado")

    logging.info("Pago registrado pedido=%s estado=%s", order_id, status)
    return jsonify({"payment": serialize_payment(payment), "status": status}), 201


@app.get("/payments/<int:payment_id>")
@jwt_required
def get_payment(payment_id):
    # Consulta un pago registrado en la base privada del servicio.
    try:
        with get_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    SELECT id, order_id, amount, status, created_at
                    FROM payments
                    WHERE id = %s;
                    """,
                    (payment_id,),
                )
                payment = cursor.fetchone()
    except psycopg2.Error:
        logging.exception("Error consultando pago")
        return json_error(500, "Internal Server Error", "Error inesperado")

    if not payment:
        return json_error(404, "Not Found", "Pago no encontrado")

    return jsonify({"payment": serialize_payment(payment)})


@app.post("/payments/<int:payment_id>/refund")
@jwt_required
def refund_payment(payment_id):
    # Marca el pago como reembolsado para simular refund.
    try:
        with get_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    UPDATE payments
                    SET status = 'REFUNDED'
                    WHERE id = %s
                    RETURNING id, order_id, amount, status, created_at;
                    """,
                    (payment_id,),
                )
                payment = cursor.fetchone()
            connection.commit()
    except psycopg2.Error:
        logging.exception("Error haciendo refund")
        return json_error(500, "Internal Server Error", "Error inesperado")

    if not payment:
        return json_error(404, "Not Found", "Pago no encontrado")

    logging.info("Pago reembolsado id=%s", payment_id)
    return jsonify({"payment": serialize_payment(payment), "status": "REFUNDED"})


if __name__ == "__main__":
    # Sin JWT_SECRET el servicio no puede validar clientes autorizados.
    if not JWT_SECRET:
        raise RuntimeError("JWT_SECRET no configurado")
    init_db()
    app.run(host="0.0.0.0", port=5000)
