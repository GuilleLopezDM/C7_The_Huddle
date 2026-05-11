# Modulo principal del servicio de pedidos.
# Este servicio coordina productos, inventario y pagos sin leer bases de datos ajenas.
import logging
import os
import time
from decimal import Decimal
from functools import wraps
from threading import Lock

import jwt
import psycopg2
import requests
from flask import Flask, g, jsonify, request

from database import get_connection, init_db


# Configuracion basica de logs para ver cada decision importante del flujo distribuido.
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

# Instancia Flask que expone la API REST de pedidos.
app = Flask(__name__)

# Secreto compartido para validar JWT emitidos por auth-service.
JWT_SECRET = os.getenv("JWT_SECRET")
JWT_ALGORITHM = "HS256"

# URLs internas de Docker Compose usadas para hablar con otros microservicios.
PRODUCTS_SERVICE_URL = os.getenv("PRODUCTS_SERVICE_URL")
INVENTORY_SERVICE_URL = os.getenv("INVENTORY_SERVICE_URL")
PAYMENTS_SERVICE_URL = os.getenv("PAYMENTS_SERVICE_URL")

# Timeouts y reintentos cortos para no dejar pedidos colgados ante fallas externas.
HTTP_TIMEOUT_SECONDS = 3
MAX_HTTP_ATTEMPTS = 2

# Parametros del circuit breaker: abre tras varias fallas y prueba de nuevo despues.
CIRCUIT_FAILURE_THRESHOLD = 3
CIRCUIT_RESET_SECONDS = 30
CIRCUIT_CLOSED = "CLOSED"
CIRCUIT_OPEN = "OPEN"
CIRCUIT_HALF_OPEN = "HALF_OPEN"

# Estados permitidos para el ciclo de vida de un pedido.
VALID_ORDER_STATUSES = {
    "CREATED",
    "STOCK_RESERVED",
    "PAID",
    "STOCK_FAILED",
    "PAYMENT_FAILED",
    "CANCELLED",
}

# Un circuito independiente por dependencia HTTP evita que un servicio caido arrastre a todos.
CIRCUIT_BREAKERS = {
    "products-service": {"state": CIRCUIT_CLOSED, "failure_count": 0, "opened_at": None},
    "inventory-service": {"state": CIRCUIT_CLOSED, "failure_count": 0, "opened_at": None},
    "payments-service": {"state": CIRCUIT_CLOSED, "failure_count": 0, "opened_at": None},
}

# Lock para que el estado del circuit breaker sea consistente si hay requests simultaneos.
CIRCUIT_LOCK = Lock()


def json_error(status_code, error, message, extra=None):
    # Formato unico para errores JSON, facil de consumir desde Postman o curl.
    payload = {"error": error, "message": message}
    if extra:
        payload.update(extra)
    response = jsonify(payload)
    response.status_code = status_code
    return response


def decode_authorization_header():
    # Lee el header Authorization y extrae el token Bearer.
    authorization = request.headers.get("Authorization", "")
    if not authorization.startswith("Bearer "):
        return None

    token = authorization.replace("Bearer ", "", 1).strip()
    if not token:
        return None

    # Valida firma, algoritmo y expiracion del JWT.
    return jwt.decode(token, JWT_SECRET, algorithms=[JWT_ALGORITHM])


def jwt_required(route_handler):
    # Decorador reutilizable para proteger endpoints del servicio.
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
    # Convierte valores de entrada a entero positivo o devuelve None si no sirven.
    try:
        parsed_value = int(value)
    except (TypeError, ValueError):
        return None
    return parsed_value if parsed_value > 0 else None


def to_decimal(value):
    # Decimal evita errores de redondeo al calcular dinero.
    try:
        return Decimal(str(value))
    except Exception:
        return None


def serialize_order(order):
    # Adapta la fila de PostgreSQL a una respuesta JSON clara.
    return {
        "id": order["id"],
        "user_id": order["user_id"],
        "product_id": order["product_id"],
        "quantity": order["quantity"],
        "total_amount": float(order["total_amount"]) if order.get("total_amount") is not None else None,
        "status": order["status"],
        "created_at": order["created_at"].isoformat() if order.get("created_at") else None,
    }


def service_headers():
    # Reenvia el JWT recibido para que los otros servicios puedan validar la solicitud.
    return {
        "Authorization": request.headers.get("Authorization"),
        "Content-Type": "application/json",
    }


def can_call_service(service_name):
    # Decide si el circuito permite llamar al servicio remoto.
    with CIRCUIT_LOCK:
        circuit = CIRCUIT_BREAKERS[service_name]
        if circuit["state"] != CIRCUIT_OPEN:
            return True

        elapsed_seconds = time.monotonic() - circuit["opened_at"]
        if elapsed_seconds >= CIRCUIT_RESET_SECONDS:
            circuit["state"] = CIRCUIT_HALF_OPEN
            logging.warning("Circuit breaker %s pasa a HALF_OPEN", service_name)
            return True

        logging.warning("Circuit breaker %s abierto; llamada bloqueada", service_name)
        return False


def record_service_success(service_name):
    # Una respuesta exitosa o funcional cierra el circuito y reinicia el contador.
    with CIRCUIT_LOCK:
        circuit = CIRCUIT_BREAKERS[service_name]
        if circuit["state"] != CIRCUIT_CLOSED:
            logging.info("Circuit breaker %s vuelve a CLOSED", service_name)
        circuit["state"] = CIRCUIT_CLOSED
        circuit["failure_count"] = 0
        circuit["opened_at"] = None


def record_service_failure(service_name):
    # Una falla tecnica incrementa el contador y puede abrir el circuito.
    with CIRCUIT_LOCK:
        circuit = CIRCUIT_BREAKERS[service_name]
        circuit["failure_count"] += 1

        if circuit["state"] == CIRCUIT_HALF_OPEN or circuit["failure_count"] >= CIRCUIT_FAILURE_THRESHOLD:
            circuit["state"] = CIRCUIT_OPEN
            circuit["opened_at"] = time.monotonic()
            logging.warning("Circuit breaker %s abierto tras %s falla(s)", service_name, circuit["failure_count"])


def call_service(service_name, method, url, headers, json_body=None):
    # Punto unico de comunicacion HTTP saliente: retry + timeout + circuit breaker.
    if not can_call_service(service_name):
        return None, "CIRCUIT_OPEN"

    for attempt in range(1, MAX_HTTP_ATTEMPTS + 1):
        try:
            response = requests.request(
                method,
                url,
                headers=headers,
                json=json_body,
                timeout=HTTP_TIMEOUT_SECONDS,
            )
            if response.status_code < 500:
                record_service_success(service_name)
                return response, None

            logging.warning("Servicio respondió %s intento=%s url=%s", response.status_code, attempt, url)
        except requests.RequestException as error:
            logging.warning("Error HTTP intento=%s url=%s error=%s", attempt, url, error)

        if attempt < MAX_HTTP_ATTEMPTS:
            time.sleep(0.5)

    record_service_failure(service_name)
    return None, "SERVICE_UNAVAILABLE"


def parse_response_json(response):
    # Protege contra respuestas no JSON de servicios externos.
    try:
        return response.json()
    except ValueError:
        return {}


def create_order_record(user_id, product_id, quantity):
    # Crea el pedido localmente antes de reservar stock.
    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO orders (user_id, product_id, quantity, status)
                VALUES (%s, %s, %s, 'CREATED')
                RETURNING id, user_id, product_id, quantity, total_amount, status, created_at;
                """,
                (user_id, product_id, quantity),
            )
            order = cursor.fetchone()
        connection.commit()
    return order


def update_order_status(order_id, status):
    # Cambia el estado del pedido manteniendo la base de orders como unica fuente local.
    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                UPDATE orders
                SET status = %s
                WHERE id = %s
                RETURNING id, user_id, product_id, quantity, total_amount, status, created_at;
                """,
                (status, order_id),
            )
            order = cursor.fetchone()
        connection.commit()
    return order


def update_order_payment_result(order_id, status, total_amount):
    # Guarda el total calculado y el resultado final de pago.
    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                UPDATE orders
                SET status = %s, total_amount = %s
                WHERE id = %s
                RETURNING id, user_id, product_id, quantity, total_amount, status, created_at;
                """,
                (status, total_amount, order_id),
            )
            order = cursor.fetchone()
        connection.commit()
    return order


def release_reserved_stock(product_id, quantity, order_id, headers):
    # Compensacion: si el pago falla, se intenta devolver el stock reservado.
    payload = {"product_id": product_id, "quantity": quantity, "order_id": order_id}
    response, error = call_service(
        "inventory-service",
        "POST",
        f"{INVENTORY_SERVICE_URL}/inventory/release",
        headers,
        payload,
    )
    if error or not response or response.status_code >= 400:
        if error == "CIRCUIT_OPEN":
            logging.warning("Circuit breaker de inventory-service abierto al liberar stock pedido=%s", order_id)
        logging.warning("No se pudo liberar stock pedido=%s error=%s", order_id, error or response.status_code)
        return False

    return True


@app.errorhandler(404)
def handle_not_found(_error):
    # Respuesta uniforme cuando una ruta o recurso no existe.
    return json_error(404, "Not Found", "Recurso no encontrado")


@app.errorhandler(500)
def handle_internal_error(_error):
    # Cualquier error no controlado queda registrado y se devuelve un JSON generico.
    logging.exception("Error inesperado")
    return json_error(500, "Internal Server Error", "Error inesperado")


@app.get("/health")
def health():
    # Endpoint publico para verificar que el contenedor esta vivo.
    return jsonify({"status": "ok", "service": "orders-service"})


@app.post("/orders")
@jwt_required
def create_order():
    # Flujo principal: valida producto, reserva stock, cobra y compensa si algo falla.
    data = request.get_json(silent=True) or {}
    product_id = parse_positive_int(data.get("product_id"))
    quantity = parse_positive_int(data.get("quantity"))
    force_reject = bool(data.get("force_reject", False))

    if not product_id or not quantity:
        return json_error(400, "Bad Request", "Datos inválidos")

    headers = service_headers()
    product_response, product_error = call_service(
        "products-service",
        "GET",
        f"{PRODUCTS_SERVICE_URL}/products/{product_id}",
        headers,
    )
    if product_error:
        return json_error(503, "Service Unavailable", "products-service no disponible")
    if product_response.status_code == 404:
        return json_error(404, "Not Found", "Producto no encontrado")
    if product_response.status_code >= 400:
        return json_error(502, "Bad Gateway", "Error consultando products-service")

    product_payload = parse_response_json(product_response).get("product", {})
    price = to_decimal(product_payload.get("price"))
    if price is None:
        return json_error(502, "Bad Gateway", "Respuesta inválida de products-service")

    try:
        order = create_order_record(g.current_user["user_id"], product_id, quantity)
    except psycopg2.Error:
        logging.exception("Error creando pedido")
        return json_error(500, "Internal Server Error", "Error inesperado")

    inventory_payload = {"product_id": product_id, "quantity": quantity, "order_id": order["id"]}
    inventory_response, inventory_error = call_service(
        "inventory-service",
        "POST",
        f"{INVENTORY_SERVICE_URL}/inventory/reserve",
        headers,
        inventory_payload,
    )

    if inventory_error:
        failed_order = update_order_status(order["id"], "STOCK_FAILED")
        return json_error(
            503,
            "Service Unavailable",
            "inventory-service no disponible",
            {"order": serialize_order(failed_order)},
        )

    if inventory_response.status_code == 409:
        failed_order = update_order_status(order["id"], "STOCK_FAILED")
        return json_error(
            409,
            "INSUFFICIENT_STOCK",
            "No hay stock suficiente",
            {"order": serialize_order(failed_order)},
        )

    if inventory_response.status_code >= 400:
        failed_order = update_order_status(order["id"], "STOCK_FAILED")
        return json_error(
            502,
            "Bad Gateway",
            "Error reservando stock",
            {"order": serialize_order(failed_order)},
        )

    update_order_status(order["id"], "STOCK_RESERVED")
    total_amount = price * Decimal(quantity)

    payment_payload = {
        "order_id": order["id"],
        "amount": str(total_amount),
        "force_reject": force_reject,
    }
    payment_response, payment_error = call_service(
        "payments-service",
        "POST",
        f"{PAYMENTS_SERVICE_URL}/payments",
        headers,
        payment_payload,
    )

    if payment_error:
        release_reserved_stock(product_id, quantity, order["id"], headers)
        failed_order = update_order_payment_result(order["id"], "PAYMENT_FAILED", total_amount)
        return json_error(
            503,
            "Service Unavailable",
            "payments-service no disponible. Stock liberado y pedido marcado como PAYMENT_FAILED",
            {"order": serialize_order(failed_order)},
        )

    if payment_response.status_code >= 400:
        release_reserved_stock(product_id, quantity, order["id"], headers)
        failed_order = update_order_payment_result(order["id"], "PAYMENT_FAILED", total_amount)
        return json_error(
            502,
            "Bad Gateway",
            "Error solicitando pago",
            {"order": serialize_order(failed_order)},
        )

    payment_payload = parse_response_json(payment_response)
    payment_status = payment_payload.get("status") or payment_payload.get("payment", {}).get("status")

    if payment_status == "APPROVED":
        paid_order = update_order_payment_result(order["id"], "PAID", total_amount)
        logging.info("Pedido pagado id=%s", order["id"])
        return jsonify({"order": serialize_order(paid_order), "payment": payment_payload.get("payment")}), 201

    release_reserved_stock(product_id, quantity, order["id"], headers)
    failed_order = update_order_payment_result(order["id"], "PAYMENT_FAILED", total_amount)
    logging.info("Pedido con pago rechazado id=%s", order["id"])
    return json_error(
        402,
        "Payment Required",
        "Pago rechazado. Stock liberado y pedido marcado como PAYMENT_FAILED",
        {"order": serialize_order(failed_order), "payment": payment_payload.get("payment")},
    )


@app.get("/orders")
@jwt_required
def list_orders():
    # Lista solo pedidos del usuario autenticado.
    try:
        with get_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    SELECT id, user_id, product_id, quantity, total_amount, status, created_at
                    FROM orders
                    WHERE user_id = %s
                    ORDER BY id;
                    """,
                    (g.current_user["user_id"],),
                )
                orders = cursor.fetchall()
    except psycopg2.Error:
        logging.exception("Error listando pedidos")
        return json_error(500, "Internal Server Error", "Error inesperado")

    return jsonify({"orders": [serialize_order(order) for order in orders]})


@app.get("/orders/<int:order_id>")
@jwt_required
def get_order(order_id):
    # Devuelve un pedido si pertenece al usuario del token.
    order = find_user_order(order_id, g.current_user["user_id"])
    if not order:
        return json_error(404, "Not Found", "Pedido no encontrado")

    return jsonify({"order": serialize_order(order)})


@app.patch("/orders/<int:order_id>/status")
@jwt_required
def update_status(order_id):
    # Endpoint manual para cambiar estado dentro de una lista controlada.
    data = request.get_json(silent=True) or {}
    status = data.get("status")

    if status not in VALID_ORDER_STATUSES:
        return json_error(400, "Bad Request", "Estado inválido")

    existing_order = find_user_order(order_id, g.current_user["user_id"])
    if not existing_order:
        return json_error(404, "Not Found", "Pedido no encontrado")

    try:
        updated_order = update_order_status(order_id, status)
    except psycopg2.Error:
        logging.exception("Error actualizando estado de pedido")
        return json_error(500, "Internal Server Error", "Error inesperado")

    logging.info("Pedido actualizado id=%s estado=%s", order_id, status)
    return jsonify({"order": serialize_order(updated_order)})


def find_user_order(order_id, user_id):
    # Consulta aislada a orders_db; no cruza datos con otras bases.
    try:
        with get_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    SELECT id, user_id, product_id, quantity, total_amount, status, created_at
                    FROM orders
                    WHERE id = %s AND user_id = %s;
                    """,
                    (order_id, user_id),
                )
                return cursor.fetchone()
    except psycopg2.Error:
        logging.exception("Error consultando pedido")
        raise


if __name__ == "__main__":
    # Validaciones de configuracion antes de arrancar el servidor Flask.
    if not JWT_SECRET:
        raise RuntimeError("JWT_SECRET no configurado")
    if not PRODUCTS_SERVICE_URL or not INVENTORY_SERVICE_URL or not PAYMENTS_SERVICE_URL:
        raise RuntimeError("URLs de servicios no configuradas")
    init_db()
    app.run(host="0.0.0.0", port=5000)
