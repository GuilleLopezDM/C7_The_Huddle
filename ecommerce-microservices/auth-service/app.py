# Servicio de autenticacion: registra usuarios, valida credenciales y emite JWT.
import logging
import os
import re
from datetime import datetime, timedelta, timezone
from functools import wraps

import jwt
import psycopg2
from flask import Flask, g, jsonify, request
from werkzeug.security import check_password_hash, generate_password_hash

from database import get_connection, init_db


# Logs simples para observar registros, logins y errores de base de datos.
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

# Aplicacion Flask del microservicio de autenticacion.
app = Flask(__name__)

# El JWT_SECRET viene del entorno para evitar secretos hardcodeados.
JWT_SECRET = os.getenv("JWT_SECRET")
JWT_ALGORITHM = "HS256"
TOKEN_EXPIRATION_HOURS = 1


def json_error(status_code, error, message):
    # Mantiene el mismo formato de error en todos los endpoints.
    response = jsonify({"error": error, "message": message})
    response.status_code = status_code
    return response


def validate_email(email):
    # Validacion minima de email para rechazar entradas claramente invalidas.
    return isinstance(email, str) and re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", email)


def validate_password(password):
    # Regla academica simple: password como texto y al menos 6 caracteres.
    return isinstance(password, str) and len(password) >= 6


def serialize_user(user):
    # Oculta password_hash y devuelve solo datos seguros del usuario.
    return {
        "id": user["id"],
        "email": user["email"],
        "created_at": user["created_at"].isoformat() if user.get("created_at") else None,
    }


def create_token(user):
    # Crea un JWT firmado que los demas servicios podran validar localmente.
    payload = {
        "user_id": user["id"],
        "email": user["email"],
        "exp": datetime.now(timezone.utc) + timedelta(hours=TOKEN_EXPIRATION_HOURS),
    }
    return jwt.encode(payload, JWT_SECRET, algorithm=JWT_ALGORITHM)


def decode_authorization_header():
    # Extrae y valida el token Bearer de una solicitud protegida.
    authorization = request.headers.get("Authorization", "")
    if not authorization.startswith("Bearer "):
        return None

    token = authorization.replace("Bearer ", "", 1).strip()
    if not token:
        return None

    return jwt.decode(token, JWT_SECRET, algorithms=[JWT_ALGORITHM])


def jwt_required(route_handler):
    # Decorador para endpoints que necesitan un usuario autenticado.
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


@app.errorhandler(404)
def handle_not_found(_error):
    # Respuesta uniforme para rutas inexistentes.
    return json_error(404, "Not Found", "Recurso no encontrado")


@app.errorhandler(500)
def handle_internal_error(_error):
    # Registra errores inesperados sin exponer detalles internos al cliente.
    logging.exception("Error inesperado")
    return json_error(500, "Internal Server Error", "Error inesperado")


@app.get("/health")
def health():
    # Endpoint publico usado para revisar que el servicio vive.
    return jsonify({"status": "ok", "service": "auth-service"})


@app.post("/auth/register")
def register():
    # Crea un usuario nuevo y guarda solo el hash de la password.
    data = request.get_json(silent=True) or {}
    email = data.get("email")
    password = data.get("password")

    if not validate_email(email) or not validate_password(password):
        return json_error(400, "Bad Request", "Email o password inválidos")

    password_hash = generate_password_hash(password)

    try:
        with get_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute("SELECT id FROM users WHERE email = %s;", (email,))
                if cursor.fetchone():
                    return json_error(409, "Conflict", "El email ya está registrado")

                cursor.execute(
                    """
                    INSERT INTO users (email, password_hash)
                    VALUES (%s, %s)
                    RETURNING id, email, created_at;
                    """,
                    (email, password_hash),
                )
                user = cursor.fetchone()
            connection.commit()

        logging.info("Usuario registrado: %s", email)
        return jsonify({"user": serialize_user(user)}), 201
    except psycopg2.Error:
        logging.exception("Error registrando usuario")
        return json_error(500, "Internal Server Error", "Error inesperado")


@app.post("/auth/login")
def login():
    # Valida credenciales y devuelve token JWT si son correctas.
    data = request.get_json(silent=True) or {}
    email = data.get("email")
    password = data.get("password")

    if not validate_email(email) or not isinstance(password, str):
        return json_error(400, "Bad Request", "Email o password inválidos")

    try:
        with get_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    "SELECT id, email, password_hash, created_at FROM users WHERE email = %s;",
                    (email,),
                )
                user = cursor.fetchone()
    except psycopg2.Error:
        logging.exception("Error consultando usuario")
        return json_error(500, "Internal Server Error", "Error inesperado")

    if not user or not check_password_hash(user["password_hash"], password):
        return json_error(401, "Unauthorized", "Credenciales inválidas")

    logging.info("Login exitoso: %s", email)
    return jsonify({"token": create_token(user), "user": serialize_user(user)})


@app.get("/auth/me")
@jwt_required
def me():
    # Devuelve el perfil asociado al token recibido.
    user_id = g.current_user.get("user_id")

    try:
        with get_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute("SELECT id, email, created_at FROM users WHERE id = %s;", (user_id,))
                user = cursor.fetchone()
    except psycopg2.Error:
        logging.exception("Error consultando perfil")
        return json_error(500, "Internal Server Error", "Error inesperado")

    if not user:
        return json_error(404, "Not Found", "Usuario no encontrado")

    return jsonify({"user": serialize_user(user)})


if __name__ == "__main__":
    # El servicio no arranca sin secreto JWT porque no podria firmar ni validar tokens.
    if not JWT_SECRET:
        raise RuntimeError("JWT_SECRET no configurado")
    init_db()
    app.run(host="0.0.0.0", port=5000)
