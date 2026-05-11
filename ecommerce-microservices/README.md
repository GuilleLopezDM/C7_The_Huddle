# Challenge 7: Microservicios

Proyecto académico que divide un e-commerce simple en microservicios pequeños, autónomos y funcionales. Cada servicio tiene una responsabilidad clara, una API REST propia y una base de datos PostgreSQL independiente.

> Nota de lectura: el proyecto esta comentado con fines academicos. Los comentarios explican por que cada servicio existe, como se comunican y donde se aplican JWT, retry y circuit breaker.

## Arquitectura elegida

El sistema usa 5 microservicios Flask comunicados por HTTP con `requests`. Cada servicio persiste solamente sus propios datos y no accede a bases de datos externas.

```text
Cliente
  |
  | Authorization: Bearer <JWT>
  v
orders-service
  |--> products-service   -> products-db
  |--> inventory-service  -> inventory-db
  |--> payments-service   -> payments-db

auth-service -> auth-db
orders-service -> orders-db
```

## Responsabilidades

- `auth-service`: registra usuarios, valida credenciales, emite JWT y expone `/auth/me`.
- `products-service`: administra el catálogo de productos activos.
- `inventory-service`: administra stock disponible y reservado.
- `orders-service`: coordina el flujo de compra y comunica servicios por HTTP.
- `payments-service`: simula pagos, registra resultados y permite refund.

## Bases de datos independientes

Cada microservicio tiene su propia base PostgreSQL:

- `auth_db`
- `products_db`
- `inventory_db`
- `orders_db`
- `payments_db`

Esto evita acoplamiento entre servicios. Por ejemplo, `orders-service` no consulta `products_db`; consulta `GET /products/<id>` en `products-service`.

## JWT

El login devuelve un JWT firmado con `JWT_SECRET`. Los endpoints protegidos requieren:

```text
Authorization: Bearer <TOKEN>
```

Cada servicio valida localmente el token con `PyJWT`, maneja expiración y rechaza tokens faltantes o inválidos con `401`.

## Flujo de creación de pedido

1. El cliente llama `POST /orders` con JWT.
2. `orders-service` valida el token y extrae `user_id`.
3. Consulta `products-service` para validar el producto y obtener precio.
4. Crea el pedido con estado `CREATED`.
5. Reserva stock en `inventory-service`.
6. Si no hay stock, marca `STOCK_FAILED` y responde `409`.
7. Si hay stock, marca `STOCK_RESERVED`.
8. Calcula `total_amount`.
9. Solicita pago a `payments-service`.
10. Si el pago aprueba, marca `PAID`.
11. Si el pago se rechaza, libera stock y marca `PAYMENT_FAILED`.
12. Si `payments-service` falla, hace retry simple, libera stock y responde error controlado.

## Configuración

Crear un archivo `.env` a partir del ejemplo:

```bash
cp .env.example .env
```

No se incluye `.env` real en el repositorio. Está ignorado por `.gitignore`.

Variables principales:

```text
JWT_SECRET=change_me
AUTH_SERVICE_URL=http://auth-service:5000
PRODUCTS_SERVICE_URL=http://products-service:5000
INVENTORY_SERVICE_URL=http://inventory-service:5000
PAYMENTS_SERVICE_URL=http://payments-service:5000
```

## Levantar el sistema

Desde la carpeta `ecommerce-microservices/`:

```bash
docker compose up --build
```

Puertos locales:

- `auth-service`: `http://localhost:5001`
- `products-service`: `http://localhost:5002`
- `inventory-service`: `http://localhost:5003`
- `orders-service`: `http://localhost:5004`
- `payments-service`: `http://localhost:5005`

## Health checks

```bash
curl http://localhost:5001/health
curl http://localhost:5002/health
curl http://localhost:5003/health
curl http://localhost:5004/health
curl http://localhost:5005/health
```

## Ejemplos con curl

Registro:

```bash
curl -X POST http://localhost:5001/auth/register \
  -H "Content-Type: application/json" \
  -d '{"email":"vale@example.com","password":"123456"}'
```

Login:

```bash
curl -X POST http://localhost:5001/auth/login \
  -H "Content-Type: application/json" \
  -d '{"email":"vale@example.com","password":"123456"}'
```

Crear producto:

```bash
curl -X POST http://localhost:5002/products \
  -H "Authorization: Bearer <TOKEN>" \
  -H "Content-Type: application/json" \
  -d '{"name":"Auriculares","description":"Auriculares inalámbricos","price":35.99}'
```

Cargar stock:

```bash
curl -X PUT http://localhost:5003/inventory/1 \
  -H "Authorization: Bearer <TOKEN>" \
  -H "Content-Type: application/json" \
  -d '{"available_stock":20}'
```

Crear pedido:

```bash
curl -X POST http://localhost:5004/orders \
  -H "Authorization: Bearer <TOKEN>" \
  -H "Content-Type: application/json" \
  -d '{"product_id":1,"quantity":2}'
```

Consultar pedidos:

```bash
curl -X GET http://localhost:5004/orders \
  -H "Authorization: Bearer <TOKEN>"
```

Probar pago rechazado:

```bash
curl -X POST http://localhost:5004/orders \
  -H "Authorization: Bearer <TOKEN>" \
  -H "Content-Type: application/json" \
  -d '{"product_id":1,"quantity":2,"force_reject":true}'
```

## Endpoints

### auth-service

- `POST /auth/register`: registra usuario.
- `POST /auth/login`: devuelve JWT.
- `GET /auth/me`: requiere JWT y devuelve usuario autenticado.
- `GET /health`: estado del servicio.

### products-service

- `GET /products`: lista productos activos.
- `GET /products/<id>`: consulta producto activo.
- `POST /products`: requiere JWT y crea producto.
- `PUT /products/<id>`: requiere JWT y actualiza producto.
- `DELETE /products/<id>`: requiere JWT y desactiva producto.
- `GET /health`: estado del servicio.

### inventory-service

- `GET /inventory/<product_id>`: requiere JWT y consulta stock.
- `PUT /inventory/<product_id>`: requiere JWT y crea o actualiza stock.
- `POST /inventory/reserve`: requiere JWT y reserva stock.
- `POST /inventory/release`: requiere JWT y libera stock reservado.
- `GET /health`: estado del servicio.

### payments-service

- `POST /payments`: requiere JWT y simula pago.
- `GET /payments/<id>`: requiere JWT y consulta pago.
- `POST /payments/<id>/refund`: requiere JWT y marca `REFUNDED`.
- `GET /health`: estado del servicio.

### orders-service

- `POST /orders`: requiere JWT y coordina compra.
- `GET /orders`: requiere JWT y lista pedidos del usuario.
- `GET /orders/<id>`: requiere JWT y consulta pedido del usuario.
- `PATCH /orders/<id>/status`: requiere JWT y actualiza estado manualmente.
- `GET /health`: estado del servicio.

## Manejo de errores

Todos los servicios responden JSON con status codes adecuados.

```json
{
  "error": "Bad Request",
  "message": "Datos inválidos"
}
```

```json
{
  "error": "Unauthorized",
  "message": "Token faltante o inválido"
}
```

```json
{
  "error": "INSUFFICIENT_STOCK",
  "message": "No hay stock suficiente"
}
```

## Resiliencia

`orders-service` usa timeouts y retry simple de máximo 2 intentos en llamadas HTTP. Si `payments-service` falla después de reservar stock, intenta liberar el stock reservado y marca el pedido como `PAYMENT_FAILED`.

Ademas, `orders-service` incluye circuit breakers independientes para `products-service`, `inventory-service` y `payments-service`. Cada circuito se abre despues de varias fallas tecnicas consecutivas, corta llamadas rapidamente mientras el servicio parece caido y vuelve a probar luego de una ventana de espera.

El circuit breaker solo cuenta fallas de infraestructura, como timeouts, excepciones HTTP o respuestas `5xx`. Errores funcionales como producto inexistente, stock insuficiente o pago rechazado no abren el circuito porque son respuestas esperadas del dominio.

## Decisiones de arquitectura

- Se usa SQL plano con `psycopg2` para que el comportamiento sea visible y fácil de defender.
- Cada microservicio tiene su propio `database.py`, su propio `Dockerfile` y su propio esquema.
- La autenticación se valida localmente en cada servicio con el mismo `JWT_SECRET`.
- `DELETE /products/<id>` desactiva el producto con `active = false`.
- El flujo de compra usa compensación simple: si el pago falla, se libera stock.

## Cumplimiento del challenge

- Python y Flask: implementados en los 5 servicios.
- PostgreSQL: una base independiente por servicio.
- JWT: login, emisión y validación en endpoints protegidos.
- Docker y Docker Compose: todos los servicios y bases levantan con compose.
- Requests: `orders-service` comunica con productos, inventario y pagos por HTTP.
- Sin base compartida: cada servicio usa solo su `DATABASE_URL`.
- Sin secretos hardcodeados: configuración por variables de entorno.
- Errores JSON: implementados con status codes.
- Logs básicos: implementados con `logging`.
- Retry, circuit breaker y resiliencia: implementados en `orders-service`.
- Clean Code: funciones pequeñas, nombres descriptivos y responsabilidades separadas.
- Sin frontend, carrito, reviews, notificaciones ni envíos.
