"""
=============================================================================
   VIDEO COMPRESSOR BOT · VISUAL ESTILO JK DOWN BOT
   - Recuadros futuristas (┎ ┠ ┖), small-caps, progreso idéntico
   - Solo ofrece calidades que REALMENTE reducen el tamaño
   - Marca: COMPRIMIDO · CREADOR NIURCA YA
   - Descarga más rápida (callbacks throttleados)
=============================================================================
"""
import asyncio
import logging
import os
import re
import shutil
import subprocess
import time
from pathlib import Path
from telethon import TelegramClient, Button, events

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
log = logging.getLogger("bot")

API_ID = 37017516
API_HASH = "4d773bfb5761096e374a2c1f9add97a4"
BOT_TOKEN = "9226898275:AAG_BO4w8rO6mw16xKmYJn32tSmhuKdgS6w"

bot = TelegramClient("sesion_bot", API_ID, API_HASH)
videos = {}
EXT = (".mp4", ".mkv", ".mov", ".avi", ".webm", ".m4v")

BITRATE_TARGETS = {360: 400, 480: 800, 720: 1600, 1080: 3000}

INTENTOS = {
    360:  [(400, "ultrafast", 64, True),  (280, "superfast", 48, True),  (180, "superfast", 32, True)],
    480:  [(800, "ultrafast", 96, True),  (550, "superfast", 64, True),  (350, "superfast", 48, True)],
    720:  [(1600, "ultrafast", 96, False),(1100, "superfast", 96, False),(800, "superfast", 64, False)],
    1080: [(3000, "ultrafast", 128, False),(2000, "superfast", 96, False),(1500, "superfast", 96, False)],
}

CREATOR_TAG = "🚀 ᴄʀᴇᴀᴅᴏʀ ɴɪᴜʀᴄᴀ ʏᴀ"

# ═══════════════════════════════════════════════════════════════
#  SISTEMA VISUAL (small-caps + recuadro, idéntico a JK DOWN BOT)
# ═══════════════════════════════════════════════════════════════
_SMALL_CAPS_MAP = {
    "a": "ᴀ", "b": "ʙ", "c": "ᴄ", "d": "ᴅ", "e": "ᴇ", "f": "ꜰ",
    "g": "ɢ", "h": "ʜ", "i": "ɪ", "j": "ᴊ", "k": "ᴋ", "l": "ʟ",
    "m": "ᴍ", "n": "ɴ", "o": "ᴏ", "p": "ᴘ", "q": "q", "r": "ʀ",
    "s": "ꜱ", "t": "ᴛ", "u": "ᴜ", "v": "ᴠ", "w": "ᴡ", "x": "x",
    "y": "ʏ", "z": "ᴢ",
    "á": "ᴀ́", "é": "ᴇ́", "í": "ɪ́", "ó": "ᴏ́", "ú": "ᴜ́",
    "ñ": "ɴ̃", "ü": "ᴜ̈",
}
_SMALL_CAPS_FULL = {}
for _k, _v in _SMALL_CAPS_MAP.items():
    _SMALL_CAPS_FULL[_k] = _v
    _SMALL_CAPS_FULL[_k.upper()] = _v

SMALL_CAPS = str.maketrans(_SMALL_CAPS_FULL)

# Protegemos URLs, menciones, tokens \x00..\x00, bloques <code>...</code>,
# <pre>...</pre>, tags HTML y números (enteros o decimales).
PRESERVED_UI_TOKEN = re.compile(
    r"(https?://[^\s<>]+|@[a-zA-Z0-9_]+|\x00[^\x00]+\x00"
    r"|<code>.*?</code>|<pre>.*?</pre>|<[^>]+>"
    r"|\b\d+(?:\.\d+)?\b)",
    re.DOTALL,
)


def sc(value: str) -> str:
    if not value:
        return value
    chunks = PRESERVED_UI_TOKEN.split(str(value))
    out = []
    for i, ch in enumerate(chunks):
        out.append(ch if i % 2 else ch.translate(SMALL_CAPS))
    return "".join(out)


PROTECTED_PATTERN = re.compile(r"(<[^>]+>|\{mono:[^}]+})")


def card(title: str, lines) -> str:
    """Recuadro futurista cerrado idéntico a JK DOWN BOT."""
    header_title = sc(title) if "<" not in title else title
    flat_lines = []
    for item in lines:
        if item is None:
            flat_lines.append("")
        elif isinstance(item, str) and "\n" in item:
            flat_lines.extend(item.split("\n"))
        else:
            flat_lines.append(str(item))

    raw_items = []
    for line in flat_lines:
        line_str = str(line)
        clean_check = line_str.strip()
        if not clean_check or clean_check in {"┃", "│", "|"}:
            raw_items.append("┃")
            continue

        protected_parts = []

        def _save_protected(match):
            token = match.group(0)
            if token.startswith("{mono:") and token.endswith("}"):
                val = token[6:-1]
                protected_parts.append(f"<code>{val}</code>")
            else:
                protected_parts.append(token)
            return f"\x00__{len(protected_parts) - 1}__\x00"

        protected = PROTECTED_PATTERN.sub(_save_protected, line_str)
        for i_idx, val in enumerate(protected_parts):
            protected = protected.replace(f"\x00__{i_idx}__\x00", val)

        clean_line = protected.strip()
        if not clean_line or clean_line in {"┃", "│", "|"}:
            raw_items.append("┃")
        else:
            if clean_line.startswith("┠ "):
                clean_line = clean_line[2:].strip()
            elif clean_line.startswith("┠"):
                clean_line = clean_line[1:].strip()
            elif clean_line.startswith("┖ "):
                clean_line = clean_line[2:].strip()
            elif clean_line.startswith("┖"):
                clean_line = clean_line[1:].strip()
            raw_items.append(sc(clean_line))

    while raw_items and raw_items[-1] == "┃":
        raw_items.pop()

    last_content_idx = -1
    for i in range(len(raw_items) - 1, -1, -1):
        if raw_items[i] != "┃":
            last_content_idx = i
            break

    out = [f"┎ <b>{header_title}</b>", "┠─────────────────────"]
    for i, it in enumerate(raw_items):
        if it == "┃":
            out.append("┃")
        elif i == last_content_idx:
            out.append(f"┖ {it}")
        else:
            out.append(f"┠ {it}")
    return "\n".join(out)


# ═══════════════════════════════════════════════════════════════
#  HELPERS DE FORMATO
# ═══════════════════════════════════════════════════════════════
def fmt_size(n):
    if not n:
        return "?"
    for u in ["B", "KB", "MB", "GB"]:
        if n < 1024:
            return f"{n:.1f} {u}"
        n /= 1024
    return f"{n:.1f} TB"


def fmt_dur(seg):
    if not seg:
        return "?"
    seg = int(seg)
    h, r = divmod(seg, 3600)
    m, s = divmod(r, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def barra(pct, ancho=15):
    pct = max(0.0, min(100.0, pct))
    llenos = int(ancho * pct / 100)
    return "⬢" * llenos + "⬡" * (ancho - llenos)


def calcular_dims(calidad, dims):
    if not dims:
        return None
    w, h = dims
    escala = calidad / h
    w_out = max(2, int(w * escala) // 2 * 2)
    h_out = max(2, int(h * escala) // 2 * 2)
    return w_out, h_out


def estimar_salida(size_orig, dur_seg, calidad):
    br_total = BITRATE_TARGETS.get(calidad, 1500) + 64
    if dur_seg and dur_seg > 0:
        return int(br_total * 1000 * dur_seg / 8)
    return int(size_orig * 0.3)


def available_qualities(size, dur, dims):
    """Solo calidades que NO hacen upscale y que reducen el tamaño real."""
    options = []
    for q in (360, 480, 720, 1080):
        if dims and q > dims[1]:
            continue  # nunca ofrecer subir resolución
        if not size or not dur:
            options.append(q)
            continue
        if estimar_salida(size, dur, q) < size:
            options.append(q)
    return options


# ═══════════════════════════════════════════════════════════════
#  PROBES (igual que antes)
# ═══════════════════════════════════════════════════════════════
def _probe_ffprobe(entrada):
    try:
        r = subprocess.run(
            ["ffprobe", "-v", "error", "-select_streams", "v:0",
             "-show_entries", "stream=width,height",
             "-of", "csv=s=x:p=0", entrada],
            capture_output=True, text=True, timeout=15,
        )
        if r.returncode == 0 and "x" in r.stdout:
            w, h = map(int, r.stdout.strip().split("x"))
            if w > 0 and h > 0:
                return w, h
    except Exception:
        pass
    return None


def _probe_ffmpeg(entrada):
    try:
        r = subprocess.run(
            ["ffmpeg", "-hide_banner", "-i", entrada],
            capture_output=True, text=True, timeout=15,
        )
        m = re.search(r"(\d{2,5})x(\d{2,5})", r.stderr)
        if m:
            w, h = int(m.group(1)), int(m.group(2))
            if w > 0 and h > 0:
                return w, h
    except Exception:
        pass
    return None


def obtener_dimensiones(entrada):
    return _probe_ffprobe(entrada) or _probe_ffmpeg(entrada)


def duracion_video(entrada):
    try:
        r = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration",
             "-of", "csv=p=0", entrada],
            capture_output=True, text=True, timeout=10,
        )
        return float(r.stdout.strip())
    except Exception:
        return 0.0


# ═══════════════════════════════════════════════════════════════
#  COMPRESIÓN (más rápida: ultrafast primero + progreso tipo JK)
# ═══════════════════════════════════════════════════════════════
async def comprimir(entrada, salida, calidad, dims, event):
    if not os.path.exists(entrada):
        raise FileNotFoundError(f"El archivo no existe: {entrada}")

    dims_out = calcular_dims(calidad, dims)
    size_in = os.path.getsize(entrada)
    dur_total = duracion_video(entrada)

    intentos = INTENTOS.get(calidad, INTENTOS[480])
    size_out = size_in
    br_final = intentos[0][0]

    for i, (br, preset, br_a, mono) in enumerate(intentos):
        cmd = ["ffmpeg", "-y", "-nostdin", "-i", entrada]
        if dims_out:
            cmd += ["-vf", f"scale={dims_out[0]}:{dims_out[1]}"]
        cmd += [
            "-c:v", "libx264", "-preset", preset, "-b:v", f"{br}k",
            "-maxrate", f"{int(br * 1.3)}k", "-bufsize", f"{br * 2}k",
            "-threads", "0", "-c:a", "aac", "-b:a", f"{br_a}k",
        ]
        if mono:
            cmd += ["-ac", "1"]
        cmd += ["-movflags", "+faststart", "-max_muxing_queue_size", "1024",
                "-progress", "pipe:2", salida]

        proc = await asyncio.create_subprocess_exec(
            *cmd, stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE,
        )

        inicio = time.time()
        ultimo = 0.0
        async for linea in proc.stderr:
            t = linea.decode(errors="ignore").strip()
            if t.startswith("out_time_ms="):
                try:
                    ms = int(t.split("=")[1])
                except ValueError:
                    continue
                if dur_total > 0 and (time.time() - ultimo >= 0.9 or i > 0):
                    ultimo = time.time()
                    pct = min(100.0, (ms / 1_000_000) / dur_total * 100)
                    etiqueta = (
                        f"⚙️ COMPRIMIENDO A {calidad}P" if i == 0
                        else f"🔁 APRETANDO MÁS ({i+1}/{len(intentos)})"
                    )
                    elapsed = max(0.001, time.time() - inicio)
                    bytes_proc = size_in * (pct / 100)
                    vel_mbps = bytes_proc / 1024 / 1024 / elapsed
                    restante = size_in - bytes_proc
                    eta_seg = int(restante / (bytes_proc / elapsed)) if bytes_proc > 0 else 0
                    try:
                        await event.edit(
                            card(etiqueta, [
                                f"🎚 Bitrate: {br}kbps",
                                f"🎛 Preset: {preset}",
                                f"{{mono:{barra(pct)}}}  {pct:.1f}%",
                                "",
                                f"📊 Porcentaje: {pct:.2f}%",
                                f"📦 Procesado: {fmt_size(bytes_proc)}/{fmt_size(size_in)}",
                                f"⚡ Velocidad: {vel_mbps:.2f} MB/s",
                                f"⏱ ETA: {eta_seg}s",
                                "",
                                CREATOR_TAG,
                            ]),
                            parse_mode="html",
                        )
                    except Exception:
                        pass
            elif t.startswith("progress=end"):
                break

        await proc.wait()
        if proc.returncode != 0:
            raise RuntimeError(f"ffmpeg código {proc.returncode}")

        size_out = os.path.getsize(salida)
        br_final = br

        if size_out < size_in * 0.85 or i == len(intentos) - 1:
            break

    return size_out, br_final


# ═══════════════════════════════════════════════════════════════
#  HANDLERS
# ═══════════════════════════════════════════════════════════════
@bot.on(events.NewMessage(incoming=True, pattern=r"^/start"))
async def cmd_start(event):
    texto = card("🎬 ᴠɪᴅᴇᴏ ᴄᴏᴍᴘʀᴇꜱꜱᴏʀ", [
        "👋 ¡Hola! Envíame un video y",
        "te lo exprimo al máximo. 🔥",
        "",
        "🎯 Calidades disponibles:",
        "• 📱 360p — máxima compresión",
        "• 📺 480p — balance",
        "• 💻 720p — HD",
        "• 🖥 1080p — Full HD",
        "",
        "📤 Envía el video para empezar.",
        "",
        CREATOR_TAG,
    ])
    await event.respond(texto, parse_mode="html")


@bot.on(events.NewMessage(incoming=True, func=lambda e: e.message and e.message.file is not None))
async def recibir(event):
    archivo = event.message.file
    mime = archivo.mime_type or ""
    nombre = archivo.name or "video.mp4"
    lname = nombre.lower()
    if not mime.startswith("video/") and not lname.endswith(EXT):
        await event.respond("🚫 Ese archivo no parece ser un video.")
        return

    key = (event.chat_id, event.sender_id)
    old = videos.pop(key, None)
    if old and old.get("carpeta"):
        shutil.rmtree(old["carpeta"], ignore_errors=True)

    size = archivo.size or 0
    w = getattr(archivo, "width", None)
    h = getattr(archivo, "height", None)
    dur = getattr(archivo, "duration", None) or 0
    dims = (w, h) if (w and h) else None

    disponibles = available_qualities(size, dur, dims)
    if not disponibles:
        await event.respond(
            card("⚠️ ᴠɪᴅᴇᴏ ʏᴀ ᴄᴏᴍᴘʀɪᴍɪᴅᴏ", [
                "Este video ya está muy comprimido",
                "o su resolución es muy baja.",
                "",
                "No se puede reducir más sin perder",
                "calidad real. Envía otro video.",
                "",
                CREATOR_TAG,
            ]),
            parse_mode="html",
        )
        return

    est = {q: estimar_salida(size, dur, q) for q in disponibles}

    def red_pct(q):
        if not size:
            return "—"
        p = int((1 - est[q] / size) * 100)
        return f"-{p}%" if p > 0 else f"+{abs(p)}%"

    lineas = [
        f"📁 {{mono:{nombre}}}",
        f"📦 {fmt_size(size)}",
        f"📐 {f'{dims[0]}x{dims[1]}' if dims else 'desconocida'}",
        f"⏱ {fmt_dur(dur)}",
        "",
        "📉 Estimación de reducción:",
    ]
    labels = {360: "📱 360ᴘ", 480: "📺 480ᴘ", 720: "💻 720ᴘ", 1080: "🖥 1080ᴘ"}
    for q in disponibles:
        lineas.append(f"• {labels[q]} → {fmt_size(est[q])} ({red_pct(q)})")
    lineas.append("")
    lineas.append("🎯 Elige la calidad. 360ᴘ = mínimo peso.")
    lineas.append(CREATOR_TAG)

    botones = []
    fila = []
    for q in disponibles:
        fila.append(Button.inline(labels[q], str(q).encode()))
        if len(fila) == 2:
            botones.append(fila)
            fila = []
    if fila:
        botones.append(fila)
    botones.append([Button.inline("❌ ᴄᴀɴᴄᴇʟᴀʀ", b"cancel")])

    aviso = await event.respond(card("🎬 ᴠɪᴅᴇᴏ ᴅᴇᴛᴇᴄᴛᴀᴅᴏ", lineas),
                                buttons=botones, parse_mode="html")
    videos[key] = {
        "carpeta": None, "entrada": None, "dims": dims, "size": size,
        "name": nombre, "dur": dur, "msg": event.message,
        "aviso_id": aviso.id, "disponibles": disponibles,
    }


@bot.on(events.CallbackQuery(pattern=rb"^(360|480|720|1080)$"))
async def elegir(event):
    key = (event.chat_id, event.sender_id)
    dato = videos.get(key)
    if not dato:
        await event.answer("Envía un video primero.", alert=True)
        return

    calidad = int(event.data.decode())
    if calidad not in dato.get("disponibles", []):
        await event.answer("Calidad no disponible para este video.", alert=True)
        return

    size = dato["size"]
    est = estimar_salida(size, dato["dur"], calidad)
    if size and est >= size:
        await event.answer("Esta calidad no reduciría el tamaño.", alert=True)
        return

    red = int((1 - est / size) * 100) if size else 0
    aviso = (
        f"🔥 Reducción agresiva: -{red}%"
        if red >= 70
        else f"📉 Reducción estimada: -{red}%"
    )

    await event.answer()
    await event.edit(
        card("⚠️ ᴄᴏɴꜰɪʀᴍᴀʀ", [
            f"📁 {{mono:{dato['name']}}}",
            f"📦 Original: {fmt_size(size)}",
            f"🎯 Calidad: {calidad}ᴘ",
            f"📉 Estimado: ~{fmt_size(est)}",
            "",
            aviso,
            "",
            f"✅ ¿Aceptar la compresión a {calidad}ᴘ?",
            CREATOR_TAG,
        ]),
        buttons=[[Button.inline("✅ ᴀᴄᴇᴘᴛᴀʀ", f"ok:{calidad}".encode()),
                  Button.inline("❌ ʀᴇᴄʜᴀᴢᴀʀ", b"no")]],
        parse_mode="html",
    )


@bot.on(events.CallbackQuery(pattern=rb"^no$|^cancel$"))
async def cancelar(event):
    key = (event.chat_id, event.sender_id)
    dato = videos.pop(key, None)
    if dato and dato.get("carpeta"):
        shutil.rmtree(dato["carpeta"], ignore_errors=True)
    await event.answer()
    await event.edit("❌ ᴄᴀɴᴄᴇʟᴀᴅᴏ. Envía otro video cuando quieras.")


@bot.on(events.CallbackQuery(pattern=rb"^ok:(\d+)$"))
async def aceptar(event):
    calidad = int(re.match(rb"^ok:(\d+)$", event.data).group(1))
    key = (event.chat_id, event.sender_id)
    dato = videos.get(key)
    if not dato:
        await event.answer("Sesión expirada, envía el video de nuevo.", alert=True)
        return

    carpeta = os.path.abspath(f"descargas_{event.sender_id}_{int(time.time())}")
    os.makedirs(carpeta, exist_ok=True)

    nombre_limpio = re.sub(r'[^\w\-_\. ]', '_', dato["name"])
    entrada = os.path.join(carpeta, f"original_{nombre_limpio}")
    dato["carpeta"] = carpeta
    dato["entrada"] = entrada
    nombre = dato["name"]
    size = dato["size"]

    await event.answer()
    await event.edit(
        card("📥 ᴅᴇꜱᴄᴀʀɢᴀɴᴅᴏ", [
            f"📁 {{mono:{nombre}}}",
            f"📦 {fmt_size(size)}",
            f"{{mono:{barra(0)}}}  0%",
            CREATOR_TAG,
        ]),
        parse_mode="html",
    )

    inicio = time.time()
    last_update = [0.0]

    async def cb(current, total):
        now = time.time()
        if now - last_update[0] < 1.0 and current < total:
            return
        last_update[0] = now
        pct = current / total * 100 if total else 0
        elapsed = max(0.001, now - inicio)
        speed_bps = current / elapsed
        speed_mbps = speed_bps / 1024 / 1024
        remaining = max(0, (total or 0) - current)
        eta = int(remaining / speed_bps) if speed_bps > 0 else 0
        try:
            await event.edit(
                card("📥 ᴅᴇꜱᴄᴀʀɢᴀɴᴅᴏ", [
                    f"📁 {{mono:{nombre}}}",
                    "",
                    f"{{mono:{barra(pct)}}}  {pct:.1f}%",
                    "",
                    f"📊 Procesado: {fmt_size(current)}/{fmt_size(total)}",
                    f"⚡ Velocidad: {speed_mbps:.2f} MB/s",
                    f"⏱ ETA: {eta}s",
                    "",
                    CREATOR_TAG,
                ]),
                parse_mode="html",
            )
        except Exception:
            pass

    try:
        ruta_descargada = await bot.download_media(dato["msg"], file=entrada, progress_callback=cb)
        if not ruta_descargada or not os.path.exists(ruta_descargada):
            raise Exception("La descarga falló o el archivo no se encontró.")
        entrada = ruta_descargada
    except Exception as e:
        log.exception("descarga")
        shutil.rmtree(carpeta, ignore_errors=True)
        videos.pop(key, None)
        await event.edit(f"❌ Error al descargar: {e}", parse_mode="html")
        return

    if not dato["dims"]:
        dato["dims"] = await asyncio.to_thread(obtener_dimensiones, entrada)

    salida = os.path.join(carpeta, f"video_{calidad}p.mp4")
    try:
        size_out, br_final = await comprimir(entrada, salida, calidad, dato["dims"], event)
    except Exception as e:
        log.exception("compresión")
        shutil.rmtree(carpeta, ignore_errors=True)
        videos.pop(key, None)
        await event.edit(f"❌ Error al comprimir: {e}", parse_mode="html")
        return

    try:
        red = int((1 - size_out / size) * 100) if size else 0
        tendencia = f"📉 -{red}%" if red > 0 else f"📈 +{abs(red)}%"
        nota = "" if red > 0 else "\n⚠️ El archivo quedó más grande."

        caption = card("✅ ᴠɪᴅᴇᴏ ᴄᴏᴍᴘʀɪᴍɪᴅᴏ", [
            f"🎯 Calidad: {calidad}ᴘ · {br_final}kbps",
            f"📦 Original: {fmt_size(size)}",
            f"📦 Comprimido: {fmt_size(size_out)}",
            f"📊 {tendencia}{nota}",
            "",
            CREATOR_TAG,
        ])

        await bot.send_file(
            event.chat_id, salida,
            caption=caption,
            parse_mode="html",
            supports_streaming=True,
        )
        await event.delete()
    except Exception as e:
        log.exception("envío")
        await event.edit(f"❌ Error al enviar: {e}", parse_mode="html")
    finally:
        shutil.rmtree(carpeta, ignore_errors=True)
        videos.pop(key, None)


@bot.on(events.NewMessage(incoming=True,
    func=lambda e: e.is_private and e.message and e.message.file is None
    and not (e.raw_text or "").startswith("/")))
async def texto(event):
    await event.respond(
        card("📹 ᴇɴᴠɪᴀ ᴜɴ ᴠɪᴅᴇᴏ", [
            "Envíame un video (como archivo o como video).",
            "",
            CREATOR_TAG,
        ]),
        parse_mode="html",
    )


async def main():
    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        raise RuntimeError("Falta ffmpeg/ffprobe. Instálalos con: sudo apt install ffmpeg")
    await bot.start(bot_token=BOT_TOKEN)
    yo = await bot.get_me()
    log.info("✅ Bot @%s funcionando · CREADOR NIURCA YA", yo.username)
    await bot.run_until_disconnected()


if __name__ == "__main__":
    asyncio.run(main())
