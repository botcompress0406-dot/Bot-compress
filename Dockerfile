# Usar una imagen oficial de Python ligera
FROM python:3.10-slim

# Instalar FFmpeg y dependencias del sistema
RUN apt-get update && \
    apt-get install -y ffmpeg && \
    rm -rf /var/lib/apt/lists/*

# Establecer el directorio de trabajo
WORKDIR /app

# Copiar el archivo del bot
COPY bot.py .

# Instalar las librerías de Python necesarias
RUN pip install --no-cache-dir telethon

# Comando para ejecutar el bot
CMD ["python", "bot.py"]