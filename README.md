# Bot-compress

Bot de Telegram para comprimir vídeos con FFmpeg.

## Configuración

No se guardan credenciales en `bot.py`. Copia `.env.example` a `.env` o configura estas variables en el entorno del contenedor:

- `API_ID`, `API_HASH` y `BOT_TOKEN`: obligatorias.
- `ADMIN_ID` y `EXTRA_ADMIN_IDS`: administración del bot.
- `DOWNLOAD_REQUEST_SIZE`: tamaño de cada solicitud de descarga; el valor recomendado es `524288` (512 KiB), el máximo admitido por Telegram.
- `ACCEPTABLE_OUTPUT_RATIO`: umbral de aceptación de la salida. `0.98` evita repetir una codificación completa cuando el archivo ya se redujo al menos un 2%.
- `SCALE_FLAGS`: `fast_bilinear` prioriza velocidad para vídeos grandes. `bicubic` puede usarse si se prefiere algo más de calidad a cambio de tiempo.

## Rendimiento en vídeos grandes

La descarga usa solicitudes de 512 KiB y escritura con buffer de 1 MiB, reduciendo round-trips y llamadas de disco para archivos de varios GB. La compresión escala con `fast_bilinear` y no vuelve a codificar el vídeo completo por reducciones marginales; sigue reintentando si la salida no reduce suficientemente el tamaño o si FFmpeg genera un archivo inválido.

La velocidad real también depende del límite de la cuenta/servidor de Telegram, la región del contenedor, el disco temporal y la duración/resolución del vídeo. Para 2 GB, el tiempo de compresión depende principalmente de los fotogramas que haya que decodificar y codificar, no solo del tamaño del archivo.

## Ejecución con Docker

```bash
docker build -t bot-compress .
docker run --env-file .env --restart unless-stopped bot-compress
```

No subas `.env` al repositorio. Si las credenciales que estuvieron en una versión anterior del repositorio siguen activas, revócalas y genera unas nuevas en Telegram antes de desplegar esta versión.
