# Usar una imagen oficial de Python ligera
FROM python:3.10-slim

# Instalar FFmpeg y dependencias del sistema
RUN apt-get update && \
    apt-get install -y ffmpeg && \
    rm -rf /var/lib/apt/lists/*

# Evitar que los logs del worker se queden retenidos en buffers del contenedor.
ENV PYTHONUNBUFFERED=1

# Establecer el directorio de trabajo
WORKDIR /app

# Copiar primero dependencias para aprovechar la caché de Docker.
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copiar el archivo del bot
COPY bot.py .

# Comando para ejecutar el bot
CMD ["python", "bot.py"]
