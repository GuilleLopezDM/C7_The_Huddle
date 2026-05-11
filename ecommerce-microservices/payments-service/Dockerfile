# Imagen base liviana con Python 3.12 para ejecutar Flask.
FROM python:3.12-slim

# Carpeta de trabajo dentro del contenedor.
WORKDIR /app

# Copiamos primero dependencias para aprovechar cache de Docker.
COPY requirements.txt .
# Instalamos paquetes sin guardar cache para mantener la imagen pequena.
RUN pip install --no-cache-dir -r requirements.txt

# Copiamos el codigo del microservicio.
COPY . .

# Flask escucha dentro del contenedor en el puerto 5000.
EXPOSE 5000

# Comando de arranque del servicio.
CMD ["python", "app.py"]
