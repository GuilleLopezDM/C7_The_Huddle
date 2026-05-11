# 🐧 Challenge 7: Microservicios

## 1. Escenario y Desafío

El cuartel general de **Penguin Academy** está al borde del colapso. Un antiguo servidor monolítico, apodado **"EL MAMUT"**, ha alcanzado temperaturas internas similares a las del sol. Cada vez que un participante intenta hacer login, el sistema entero se reinicia en *slow motion*.

El caos es real:

- Los pedidos se mezclan con los pagos.
- Los productos aparecen en idiomas que no existen.
- Un pingüino dice haber visto a una factura hablarle.

Necesitamos una solución. Rápido. Elegante. Modular.

Tu misión, y sí, ya sabés que no podés negarte, es dividir al Mamut en partes pequeñas, autónomas y funcionales. En otras palabras: **microservicios**.

---

## 2. ¿Qué tenés que construir?

### ✨ Paso 1: Dividir para vencer

Elegí un sistema sencillo pero funcional, por ejemplo:

- Tienda online.
- Gestor de tareas.
- App de delivery de hielo.
- Sistema de reservas.

Luego:

- Listá todas las funcionalidades principales.
- Agrupalas en microservicios lógicamente separados.
- Asegurate de que cada microservicio tenga una única responsabilidad.

#### Ejemplo

| Microservicio | Responsabilidad |
| --- | --- |
| Servicio de Productos | Agregar y actualizar productos. |
| Servicio de Inventario | Verificar stock. |
| Servicio de Pedidos | Crear y modificar pedidos. |
| Servicio de Pagos | Procesar transacciones falsas con éxito emocional. |

### 🕸️ Paso 2: APIs RESTful

Cada microservicio debe exponer endpoints REST.

- Usá métodos HTTP correctos: `GET`, `POST`, `PUT`, `DELETE`.
- Documentá todo claramente, como si lo fueran a leer tus enemigos.
- Simulá que los servicios se hablan entre ellos como ex compañeros de trabajo que solo se saludan por mail.

#### Ejemplo de request

```http
POST /pedido HTTP/1.1
Authorization: Bearer token123
Content-Type: application/json

{
  "producto_id": 7,
  "cantidad": 3
}
```

### 🛡️ Paso 3: Seguridad Pingüina

Cada microservicio debe autenticarse con **JWT** o tokens secretos.

- Incluí el token en el header de las solicitudes:

```http
Authorization: Bearer tu_token
```

- Rechazá a quienes no tengan permiso. Sin piedad.

### 💽 Paso 4: Base de datos privada

Cada microservicio debe tener su propia base de datos, privada como el corazón de un pingüino.

- Cada microservicio con su propia base de datos.
- Nada de compartir tablas. Este no es un asado.
- Si los servicios necesitan hablar, que lo hagan por eventos o APIs.

---

## 3. Requisitos Obligatorios

Tu solución debe cumplir con lo siguiente:

- Crear al menos **3 microservicios** con responsabilidades distintas.
- Cada microservicio debe tener su propia **API REST**.
- Implementar autenticación entre servicios.
- Usar bases de datos independientes.
- Gestionar errores con gracia y resiliencia:
  - Circuit Breaker.
  - Retry.
  - Logs.
  - Llorar, pero con estrategia.
- Usar Docker de forma obligatoria para cada microservicio.
- Cada servicio debe tener su propio `Dockerfile`.
- El sistema completo debe levantarse con:

```bash
docker compose up
```

- Las bases de datos también deben correr en contenedores.
- La configuración debe manejarse mediante variables de entorno. No hardcodear.

---

## 4. Consideraciones

- Aplicá principios **SOLID** y **Clean Code**.
- Usá nombres descriptivos. No más funciones llamadas `doStuff()`.
- Diseñá para fallar elegantemente, como un pingüino resbalando con estilo.
- Documentá bien. Que lo pueda leer tu "yo" del futuro sin odiarte.
- Dividí el sistema en microservicios basados en dominios de negocio claros.

---

## 5. Final Words

Los sistemas monolíticos tuvieron su época. Como los CD-ROM.

Ahora, el futuro es modular, distribuido, escalable y lleno de pingüinos con laptops.

**Dividí el Mamut. Salvá el sistema. Convertite en leyenda.**
