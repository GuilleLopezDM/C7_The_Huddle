# 🛒 E-commerce en microservicios

> Challenge 7 · The Huddle · Python · Flask · PostgreSQL · Docker

Un e-commerce dividido en **5 microservicios Flask** independientes, cada uno con su propia API REST y su propia base **PostgreSQL**, orquestados con **Docker Compose**.

```text
Cliente ── Bearer JWT ──► orders-service ──► products-service  ──► products-db
                                        ├──► inventory-service ──► inventory-db
                                        └──► payments-service  ──► payments-db
auth-service ──► auth-db          orders-service ──► orders-db
```

## 🧩 Servicios

| Servicio | Responsabilidad | Puerto |
|---|---|---|
| `auth-service` | Registro, login y emisión/validación de JWT | 5001 |
| `products-service` | Catálogo de productos | 5002 |
| `inventory-service` | Stock disponible y reservado | 5003 |
| `orders-service` | Orquesta el flujo de compra entre servicios | 5004 |
| `payments-service` | Simula pagos y reembolsos | 5005 |

## 🛡️ Decisiones destacadas

- **Database per service:** ningún servicio lee la base de otro; toda comunicación es por HTTP.
- **Autenticación con JWT** emitido por `auth-service` y validado en cada servicio.
- **Resiliencia en `orders-service`:**
  - timeouts y reintentos en las llamadas HTTP;
  - un **circuit breaker** por servicio dependiente, que solo cuenta fallas técnicas (timeouts, 5xx), no errores de negocio;
  - **compensación:** si el pago falla después de reservar stock, libera la reserva y marca el pedido como `PAYMENT_FAILED`.

## 🚀 Levantar el sistema

```bash
cd ecommerce-microservices
docker compose up --build
```

La documentación completa (endpoints, ejemplos con `curl`, health checks y manejo de errores) está en [`ecommerce-microservices/README.md`](ecommerce-microservices/README.md).

## 📁 Contenido

| Archivo | Qué es |
|---|---|
| [`ecommerce-microservices/`](ecommerce-microservices/) | Código de los 5 servicios, Dockerfiles y `docker-compose.yml` |
| [`challenge7.md`](challenge7.md) | Enunciado del challenge |
| `arquitectura_software_challenge7.html` | Guía de arquitectura de software |
| `presentacion_challenge7_ecommerce_microservicios.html` | Presentación del proyecto |

## 🛠️ Stack

`Python` · `Flask` · `PostgreSQL` · `Docker Compose` · `JWT` · `requests`
