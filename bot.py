"""
=============================================================================
   VIDEO COMPRESSOR BOT · VISUAL ESTILO JK DOWN BOT (VERSIÓN RÁPIDA)
   - Descarga paralela acelerada (24/16/10 workers)
   - Compresión con -tune zerolatency + x264-params
   - Cola ilimitada por usuario (varios videos a la vez)
   - Anti-duplicados ROBUSTO (ID + contenido + callbacks)
   - Soporte integrado · Historial 100% personal · Admin panel
   - Creador: NIURCA
=============================================================================
"""
import asyncio
import json
import logging
import os
import re
import shutil
import time
import urllib.request
from pathlib import Path
from telethon import TelegramClient, Button, events
from telethon.errors import FloodWaitError
from telethon.tl.types import DocumentAttributeVideo

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
log = logging.getLogger("bot")

API_ID = 37017516
API_HASH = "4d773bfb5761096e374a2c1f9add97a4"
BOT_TOKEN = "9133951187:AAEk_AObuHrYqfEm3aq06ssnn4ZWsDOra9k"

ADMIN_ID = 7935796405
EXTRA_ADMIN_IDS = (8935843354,)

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
CREATOR_TAG = "ᴄʀᴇᴀᴅᴏʀ ɴɪᴜʀᴄᴀ"

DOWNLOAD_REQUEST_SIZE = 512 * 1024
ACCEPTABLE_OUTPUT_RATIO = 0.98
SCALE_FLAGS = "fast_bilinear"
X264_TUNE_PARAMS = "ref=1:bframes=0:rc-lookahead=0:sync-lookahead=0:aq-mode=0"


class JobSkipped(Exception):
    pass


# ═══════════════════════════════════════════════════════════════
#  ESTADÍSTICAS + ADMINS + MANTENIMIENTO
# ═══════════════════════════════════════════════════════════════
STATS_FILE = Path("stats.json")
_stats_lock = asyncio.Lock()
_stats = {"users": {}, "historial": [], "admins": [], "baneados": {}, "mantenimiento": False}


def _load_stats():
    if STATS_FILE.exists():
        try:
            data = json.loads(STATS_FILE.read_text(encoding="utf-8"))
            data.setdefault("users", {})
            data.setdefault("historial", [])
            data.setdefault("admins", [])
            data.setdefault("baneados", {})
            data.setdefault("mantenimiento", False)
            return data
        except Exception as e:
            log.warning(f"No se pudo leer stats.json: {e}")
    return {"users": {}, "historial": [], "admins": [], "baneados": {}, "mantenimiento": False}


_stats = _load_stats()


def save_stats():
    try:
        STATS_FILE.write_text(json.dumps(_stats, ensure_ascii=False), encoding="utf-8")
    except Exception as e:
        log.warning(f"save_stats: {e}")


def admin_ids():
    ids = {int(a) for a in EXTRA_ADMIN_IDS if a}
    ids.update(int(a) for a in _stats.get("admins", []) if a)
    if ADMIN_ID:
        ids.add(int(ADMIN_ID))
    return sorted(ids)


def es_admin(user_id):
    if not user_id:
        return False
    try:
        return int(user_id) in admin_ids()
    except (TypeError, ValueError):
        return False


def esta_bloqueado(user_id):
    if not user_id or es_admin(user_id):
        return False
    return str(user_id) in _stats.get("baneados", {})


async def resolver_usuario(identificador):
    valor = (identificador or "").strip()
    if valor.startswith("@"):
        valor = valor[1:]
    if valor.isdigit():
        uid = int(valor)
        dato = _stats.get("users", {}).get(str(uid), {})
        return uid, dato.get("name", ""), dato.get("username", "")
    if not re.fullmatch(r"[A-Za-z0-9_]{4,32}", valor):
        return None
    try:
        entidad = await bot.get_entity("@" + valor)
        uid = int(entidad.id)
        nombre = " ".join(filter(None, [getattr(entidad, "first_name", ""),
                                         getattr(entidad, "last_name", "")]))
        return uid, nombre, getattr(entidad, "username", "") or valor
    except Exception:
        for uid, dato in _stats.get("users", {}).items():
            if (dato.get("username") or "").lstrip("@").lower() == valor.lower():
                return int(uid), dato.get("name", ""), dato.get("username", "")
    return None


def en_mantenimiento():
    return bool(_stats.get("mantenimiento"))


async def registrar_usuario(user_id, nombre, username):
    async with _stats_lock:
        key = str(user_id)
        u = _stats["users"].get(key)
        if u is None:
            _stats["users"][key] = {
                "name": nombre or "", "username": username or "",
                "total_original": 0, "total_comprimido": 0, "count": 0,
                "first_seen": time.time(), "last_seen": time.time(),
            }
        else:
            if nombre:
                u["name"] = nombre
            if username:
                u["username"] = username
            u["last_seen"] = time.time()
        save_stats()


async def registrar_uso(user_id, nombre, username, size_in, size_out, calidad,
                        chat_id=None, msg_id=None, filename=None):
    async with _stats_lock:
        key = str(user_id)
        u = _stats["users"].setdefault(key, {
            "name": nombre, "username": username,
            "total_original": 0, "total_comprimido": 0, "count": 0,
            "first_seen": time.time(), "last_seen": time.time(),
        })
        u["name"] = nombre or u.get("name") or ""
        u["username"] = username or u.get("username") or ""
        u["total_original"] += size_in
        u["total_comprimido"] += size_out
        u["count"] += 1
        u["last_seen"] = time.time()
        _stats["historial"].insert(0, {
            "user_id": user_id, "name": nombre or "", "username": username or "",
            "original": size_in, "comprimido": size_out,
            "calidad": calidad, "ts": time.time(),
            "chat_id": chat_id, "msg_id": msg_id, "filename": filename or "",
        })
        _stats["historial"] = _stats["historial"][:2000]
        save_stats()


# ═══════════════════════════════════════════════════════════════
#  SISTEMA VISUAL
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

_BOLD_UI_MAP = str.maketrans(
    "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz",
    "𝗔𝗕𝗖𝗗𝗘𝗙𝗚𝗛𝗜𝗝𝗞𝗟𝗠𝗡𝗢𝗣𝗤𝗥𝗦𝗧𝗨𝗩𝗪𝗫𝗬𝗭"
    "𝗮𝗯𝗰𝗱𝗲𝗳𝗴𝗵𝗶𝗷𝗸𝗹𝗺𝗻𝗼𝗽𝗾𝗿𝘀𝘁𝘂𝘃𝘄𝘅𝘆𝘇",
)
_BOLD_UI_MAP.update(str.maketrans({
    "á": "𝗮́", "é": "𝗲́", "í": "𝗶́", "ó": "𝗼́", "ú": "𝘂́",
    "Á": "𝗔́", "É": "𝗘́", "Í": "𝗜́", "Ó": "𝗢́", "Ú": "𝗨́",
    "ñ": "𝗻̃", "Ñ": "𝗡̃", "ü": "𝘂̈", "Ü": "𝗨̈",
}))


def titulo_ui(value: str) -> str:
    return str(value).translate(_BOLD_UI_MAP)


_SMALL_CAPS_TO_PLAIN = sorted(
    ((value, key) for key, value in _SMALL_CAPS_MAP.items()),
    key=lambda pair: len(pair[0]), reverse=True,
)


def boton_ui(value: str) -> str:
    plain = str(value)
    for small_caps, normal in _SMALL_CAPS_TO_PLAIN:
        plain = plain.replace(small_caps, normal)
    return titulo_ui(plain)


def inline_button(label, data):
    return Button.inline(boton_ui(label), data)


def texto_ui(value: str) -> str:
    chunks = PRESERVED_UI_TOKEN.split(str(value))
    return "".join(
        chunk if index % 2 else boton_ui(chunk)
        for index, chunk in enumerate(chunks)
    )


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
    header_title = boton_ui(title) if "<" not in title else title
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
            raw_items.append(texto_ui(clean_line))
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
#  HELPERS
# ═══════════════════════════════════════════════════════════════
def fmt_size(n):
    if n is None:
        return "?"
    if n == 0:
        return "0 B"
    n = float(n)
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


def hace(seg):
    seg = int(seg)
    if seg < 60:
        return f"{seg}s"
    m, s = divmod(seg, 60)
    if m < 60:
        return f"{m}m {s}s"
    h, m = divmod(m, 60)
    return f"{h}h {m}m"


def barra(pct, ancho=15):
    pct = max(0.0, min(100.0, pct))
    llenos = int(ancho * pct / 100)
    return "⬢" * llenos + "⬡" * (ancho - llenos)


def calcular_dims(calidad, dims):
    if not dims:
        return None
    w, h = dims
    escala = calidad / h
    return max(2, int(w * escala) // 2 * 2), max(2, int(h * escala) // 2 * 2)


def estimar_salida(size_orig, dur_seg, calidad):
    br_total = BITRATE_TARGETS.get(calidad, 1500) + 64
    if dur_seg and dur_seg > 0:
        return int(br_total * 1000 * dur_seg / 8)
    return int(size_orig * 0.3)


def available_qualities(size, dur, dims):
    options = []
    for q in (360, 480, 720, 1080):
        if dims and q > dims[1]:
            continue
        if not size or not dur:
            options.append(q)
            continue
        if estimar_salida(size, dur, q) < size:
            options.append(q)
    return options


# ═══════════════════════════════════════════════════════════════
#  PROBES / VALIDACIÓN
# ═══════════════════════════════════════════════════════════════
def _probe_ffprobe(entrada):
    try:
        import subprocess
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
        import subprocess
        r = subprocess.run(["ffmpeg", "-hide_banner", "-i", entrada],
                           capture_output=True, text=True, timeout=15)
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
        import subprocess
        r = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration",
             "-of", "csv=p=0", entrada],
            capture_output=True, text=True, timeout=10,
        )
        return float(r.stdout.strip())
    except Exception:
        return 0.0


def validar_video(path):
    try:
        import subprocess
        r = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration",
             "-of", "csv=p=0", path],
            capture_output=True, text=True, timeout=15,
        )
        if r.returncode != 0:
            return False
        try:
            dur = float(r.stdout.strip() or 0)
        except ValueError:
            return False
        if dur <= 0:
            return False
        with open(path, "rb") as f:
            if b"moov" not in f.read(1024 * 1024):
                return False
        return True
    except Exception:
        return False


def crear_miniatura(video, thumb):
    try:
        import subprocess
        r = subprocess.run(
            ["ffmpeg", "-y", "-nostdin", "-hide_banner", "-loglevel", "error",
             "-ss", "1", "-i", video, "-frames:v", "1",
             "-vf", "scale=320:-2", "-q:v", "2", thumb],
            capture_output=True, text=True, timeout=30,
        )
        return r.returncode == 0 and os.path.exists(thumb) and os.path.getsize(thumb) > 0
    except Exception as e:
        log.warning("No se pudo crear miniatura: %s", e)
        return False


async def remux_seguro(entrada, salida):
    tmp = salida + ".remux.mp4"
    try:
        proc = await asyncio.create_subprocess_exec(
            "ffmpeg", "-y", "-nostdin", "-hide_banner",
            "-i", entrada, "-map", "0:v:0", "-map", "0:a:0?",
            "-c", "copy", "-movflags", "+faststart",
            "-max_muxing_queue_size", "4096", tmp,
            stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL,
        )
        await asyncio.wait_for(proc.wait(), timeout=300)
        if proc.returncode == 0 and os.path.exists(tmp) and os.path.getsize(tmp) > 0:
            os.replace(tmp, salida)
            return True
    except Exception as e:
        log.warning(f"remux falló: {e}")
    finally:
        if os.path.exists(tmp):
            try:
                os.remove(tmp)
            except Exception:
                pass
    return False


# ═══════════════════════════════════════════════════════════════
#  COLA GLOBAL
# ═══════════════════════════════════════════════════════════════
class ColaGlobal:
    def __init__(self):
        self.lock = asyncio.Lock()
        self.items = []
        self.paused_items = {}
        self.procesando = None
        self.observers = {}
        self._refresh_tasks = {}

    async def posicion(self, user_id):
        async with self.lock:
            for i, it in enumerate(self.items):
                if it["user_id"] == user_id:
                    total = len(self.items) + (1 if self.procesando else 0)
                    return i + 1 + (1 if self.procesando else 0), total
        return None, 0

    async def esta_procesando(self, user_id):
        async with self.lock:
            return self.procesando is not None and self.procesando["user_id"] == user_id

    async def agregar(self, item):
        async with self.lock:
            self.items.append(item)
        await self._broadcast()

    async def cancelar_item_por_msg(self, user_id, msg_id):
        """Cancela SOLO el item del usuario cuyo mensaje coincide con msg_id."""
        async with self.lock:
            self.items = [i for i in self.items
                          if not (i["user_id"] == user_id and i.get("msg_id") == msg_id)]
        await self._broadcast()

    async def cancelar_silencioso(self, user_id):
        async with self.lock:
            self.items = [i for i in self.items if i["user_id"] != user_id]
        await self._broadcast()

    async def pop_next(self):
        async with self.lock:
            if not self.items:
                self.procesando = None
                return None
            self.procesando = self.items.pop(0)
        await self._broadcast()
        return self.procesando

    async def terminar(self):
        async with self.lock:
            self.procesando = None
        await self._broadcast()

    def add_observer(self, chat_id, msg_id, event):
        self.observers[(chat_id, msg_id)] = event
        viejo = self._refresh_tasks.pop((chat_id, msg_id), None)
        if viejo:
            viejo.cancel()
        self._refresh_tasks[(chat_id, msg_id)] = asyncio.create_task(
            self._auto_refresh(chat_id, msg_id)
        )

    def remove_observer(self, chat_id, msg_id):
        self.observers.pop((chat_id, msg_id), None)
        t = self._refresh_tasks.pop((chat_id, msg_id), None)
        if t:
            t.cancel()

    async def _auto_refresh(self, chat_id, msg_id):
        ultimo_texto = None
        fallos = 0
        inicio = time.time()
        try:
            while (chat_id, msg_id) in self.observers:
                await asyncio.sleep(3)
                if time.time() - inicio > 1800:
                    break
                ev = self.observers.get((chat_id, msg_id))
                if not ev:
                    break
                items_snap, proc = await self.snapshot()
                texto = self._texto_cola(items_snap, proc)
                if texto == ultimo_texto:
                    continue
                try:
                    await ev.edit(
                        texto,
                        buttons=[[inline_button("✖ ᴄᴇʀʀᴀʀ", b"cerrar")]],
                        parse_mode="html",
                    )
                    ultimo_texto = texto
                    fallos = 0
                except Exception:
                    fallos += 1
                    if fallos >= 3:
                        break
        except asyncio.CancelledError:
            pass
        finally:
            self.remove_observer(chat_id, msg_id)

    async def snapshot(self):
        async with self.lock:
            return list(self.items), self.procesando

    async def _broadcast(self):
        items_snap, proc = await self.snapshot()
        obs_snap = dict(self.observers)
        tasks = []
        total = len(items_snap) + (1 if proc else 0)
        offset = 1 if proc else 0
        for i, it in enumerate(items_snap):
            ev = it.get("event")
            if ev:
                tasks.append(self._render_pos(ev, it, i + 1 + offset, total))
        for _, ev in obs_snap.items():
            tasks.append(self._render_cola(ev))
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)

    async def _render_pos(self, event, item, pos, total):
        try:
            await event.edit(
                card("⏳ ᴇɴ ᴄᴏʟᴀ", [
                    f"📁 {{mono:{item['name']}}}",
                    f"🎯 {item['calidad']}ᴘ · {fmt_size(item['size'])}",
                    "",
                    f"📍 Tu video está en la cola #{pos} de {total}",
                    "",
                    "🎛 Se actualiza en tiempo real.",
                    "",
                    CREATOR_TAG,
                ]),
                buttons=[[inline_button("❌ ᴄᴀɴᴄᴇʟᴀʀ ᴇꜱᴛᴇ", b"cancel:queue")]],
                parse_mode="html",
            )
        except Exception:
            pass

    async def _render_cola(self, event):
        items_snap, proc = await self.snapshot()
        try:
            await event.edit(
                self._texto_cola(items_snap, proc),
                buttons=[[inline_button("✖ ᴄᴇʀʀᴀʀ", b"cerrar")]],
                parse_mode="html",
            )
        except Exception:
            pass

    def _texto_cola(self, items_snap, proc):
        if not items_snap and not proc:
            return card("⏳ ᴄᴏʟᴀ", [
                "No hay operaciones en curso.",
                "🔄 Se actualiza sola cada 3s.",
                "",
                CREATOR_TAG,
            ])
        ahora = time.time()
        lineas = []
        if proc:
            nm = proc.get("name") or str(proc.get("user_id"))
            lineas.append("⚙️ ᴘʀᴏᴄᴇꜱᴀɴᴅᴏ ᴀʜᴏʀᴀ:")
            lineas.append(f"• {nm} · {proc['calidad']}ᴘ")
            lineas.append(f"   ⏱ hace {hace(int(ahora - proc['added_at']))}")
            lineas.append("")
        if items_snap:
            lineas.append(f"👥 ᴇꜱᴘᴇʀᴀɴᴅᴏ ({len(items_snap)}):")
            for i, it in enumerate(items_snap, 1):
                nm = it.get("name") or str(it.get("user_id"))
                lineas.append(f"#{i} {nm} · {it['calidad']}ᴘ")
                lineas.append(f"   ⏱ hace {hace(int(ahora - it['added_at']))}")
        lineas += ["", "🔄 Auto-actualización activa", CREATOR_TAG]
        return card("⏳ ᴄᴏʟᴀ", lineas)


cola = ColaGlobal()


# ═══════════════════════════════════════════════════════════════
#  JOB / RENDER DE PROGRESO
# ═══════════════════════════════════════════════════════════════
class Job:
    def __init__(self, item):
        self.item = item
        self.user_id = item["user_id"]
        self.chat_id = item["chat_id"]
        self.name = item["name"]
        self.size = item["size"]
        self.calidad = item["calidad"]
        self.paused = False
        self.skipped = False
        self.cancelled = False
        self.pause_evt = asyncio.Event()
        self.pause_evt.set()
        self.ffmpeg_proc = None
        self.stage = "descargando"
        self.msg = None
        self.stats = {"pct": 0, "done": 0, "total": self.size,
                      "speed": 0, "eta": 0, "br": 0, "done_bytes": 0}


current_job: Job = None


def _botones_progreso(paused: bool):
    if paused:
        return [[inline_button("▶️ ʀᴇᴀɴᴜᴅᴀʀ (ɪʀ ᴀʟ ᴠᴀʟʟᴀ)", b"job_resume"),
                 inline_button("❌ ᴄᴀɴᴄᴇʟᴀʀ", b"job_cancel")]]
    return [[inline_button("⏸ ᴘᴀᴜꜱᴀʀ", b"job_pause"),
             inline_button("❌ ᴄᴀɴᴄᴇʟᴀʀ", b"job_cancel")]]


async def _render_progress(job: Job):
    if job.stage in ("descargando", "enviando"):
        s = job.stats
        uploading = job.stage == "enviando"
        title = "📤 ᴇɴᴠɪᴀɴᴅᴏ" if uploading else (
            "⏸ ᴘᴀᴜꜱᴀᴅᴏ" if job.paused else "📥 ᴅᴇꜱᴄᴀʀɢᴀɴᴅᴏ"
        )
        lineas = [
            f"📁 {{mono:{job.name}}}",
            f"🎯 Calidad final: {job.calidad}ᴘ",
            "",
            f"{{mono:{barra(s.get('pct', 0))}}}  {s.get('pct', 0):.1f}%",
            "",
            f"📦 {fmt_size(s.get('done', 0))} / {fmt_size(s.get('total', 0))}",
            f"⚡ {s.get('speed', 0):.2f} MB/s · ⏱ {s.get('eta', 0)}s",
        ]
        if job.paused and not uploading:
            lineas.insert(-1, "⏸ ᴘᴀᴜꜱᴀᴅᴏ. Has perdido tu turno.")
        lineas += ["", CREATOR_TAG]
        try:
            await job.msg.edit(card(title, lineas), parse_mode="html",
                               buttons=None if uploading else _botones_progreso(job.paused))
        except Exception as e:
            log.debug("No se pudo actualizar el progreso de %s: %s", job.stage, e)

    elif job.stage == "comprimiendo":
        s = job.stats
        title = "⏸ ᴘᴀᴜꜱᴀᴅᴏ" if job.paused else f"⚙️ COMPRIMIENDO A {job.calidad}P"
        lineas = [
            f"📁 {{mono:{job.name}}}",
            f"🎚 Bitrate: {s.get('br', 0)}kbps",
            f"{{mono:{barra(s.get('pct', 0))}}}  {s.get('pct', 0):.1f}%",
            "",
            f"📦 Salida: {fmt_size(s.get('done_bytes', 0))}",
            f"📁 Original: {fmt_size(job.size)}",
            f"🎞 {fmt_dur(s.get('processed', 0))} / {fmt_dur(s.get('duration', 0))}",
            f"⚡ {s.get('speed', 0):.2f} MB/s · ⏱ Restante: {s.get('eta', 0)}s",
            f"🔁 Intento {s.get('attempt', 1)} / {s.get('attempts', 1)}",
        ]
        if job.paused:
            lineas.insert(-1, "⏸ ᴘᴀᴜꜱᴀᴅᴏ. Has perdido tu turno.")
        lineas += ["", CREATOR_TAG]
        try:
            await job.msg.edit(card(title, lineas), parse_mode="html",
                               buttons=_botones_progreso(job.paused))
        except Exception as e:
            log.debug("No se pudo actualizar el progreso de compresión: %s", e)


# ═══════════════════════════════════════════════════════════════
#  DESCARGA / COMPRESIÓN
# ═══════════════════════════════════════════════════════════════
async def descargar_con_pausa(job: Job, message, path):
    total = message.file.size or 0
    if not total:
        raise RuntimeError("Telegram no informó el tamaño del vídeo")

    request_size = DOWNLOAD_REQUEST_SIZE
    range_size = 4 * 1024 * 1024
    if total >= 128 * 1024 * 1024:
        workers_count = 24
    elif total >= 32 * 1024 * 1024:
        workers_count = 16
    else:
        workers_count = 10

    ranges = [(start, min(total, start + range_size))
              for start in range(0, total, range_size)]
    state_path = path + ".parts.json"
    completed = set()
    try:
        saved = json.loads(Path(state_path).read_text(encoding="utf-8"))
        if (saved.get("total") == total and saved.get("range_size") == range_size):
            valid_starts = {start for start, _ in ranges}
            completed = {int(start) for start in saved.get("completed", [])
                         if int(start) in valid_starts}
    except (OSError, ValueError, TypeError, KeyError):
        completed = set()
    resume_existing = bool(completed)
    try:
        resume_existing = resume_existing and os.path.getsize(path) == total
    except OSError:
        resume_existing = False
    if not resume_existing:
        completed.clear()

    queue = asyncio.Queue()
    for item in ranges:
        if item[0] in completed:
            continue
        queue.put_nowait(item)

    flags = os.O_CREAT | os.O_RDWR
    if not resume_existing:
        flags |= os.O_TRUNC
    fd = os.open(path, flags, 0o600)
    if not resume_existing:
        os.ftruncate(fd, total)
    done = sum(end - start for start, end in ranges if start in completed)
    inicio = time.monotonic()
    ultimo = [0.0]
    progress_lock = asyncio.Lock()
    state_lock = asyncio.Lock()

    if done:
        job.stats = {"pct": done / total * 100, "done": done,
                     "total": total, "speed": 0, "eta": 0}
        await _render_progress(job)

    async def report(bytes_done):
        nonlocal done
        async with progress_lock:
            done += bytes_done
            now = time.monotonic()
            if now - ultimo[0] < 1.0 and done < total:
                return
            ultimo[0] = now
            elapsed = max(0.001, now - inicio)
            speed_bytes = done / elapsed
            remaining = max(0, total - done)
            job.stats = {
                "pct": done / total * 100,
                "done": done, "total": total,
                "speed": speed_bytes / 1024 / 1024,
                "eta": int(remaining / speed_bytes) if speed_bytes else 0,
            }
            if not job.paused:
                await _render_progress(job)

    async def descargar_rango():
        while True:
            try:
                start, end = queue.get_nowait()
            except asyncio.QueueEmpty:
                return
            try:
                await job.pause_evt.wait()
                if job.cancelled or job.skipped:
                    raise JobSkipped() if job.skipped else asyncio.CancelledError()
                iterator = bot.iter_download(
                    message.media,
                    offset=start,
                    limit=(end - start + request_size - 1) // request_size,
                    chunk_size=request_size,
                    request_size=request_size,
                    file_size=total,
                )
                offset = start
                while offset < end:
                    await job.pause_evt.wait()
                    if job.cancelled or job.skipped:
                        raise JobSkipped() if job.skipped else asyncio.CancelledError()
                    try:
                        chunk = await asyncio.wait_for(iterator.__anext__(), timeout=120)
                    except StopAsyncIteration:
                        break
                    except asyncio.TimeoutError:
                        raise RuntimeError("Descarga colgada (timeout de red)")
                    chunk = memoryview(chunk)
                    size = min(len(chunk), end - offset)
                    if size:
                        os.pwrite(fd, chunk[:size], offset)
                        offset += size
                        await report(size)
                if offset != end:
                    raise RuntimeError(f"Rango incompleto: {offset - start}/{end - start} bytes")
                async with state_lock:
                    completed.add(start)
                    Path(state_path).write_text(json.dumps({
                        "total": total, "range_size": range_size,
                        "completed": sorted(completed),
                    }), encoding="utf-8")
            finally:
                queue.task_done()

    tasks = [asyncio.create_task(descargar_rango())
             for _ in range(min(workers_count, len(ranges)))]
    try:
        await asyncio.gather(*tasks)
    except BaseException:
        for task in tasks:
            if not task.done():
                task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        raise
    finally:
        os.close(fd)

    if total > 0 and not job.cancelled and not job.skipped:
        try:
            os.remove(state_path)
        except FileNotFoundError:
            pass
        elapsed = max(0.001, time.monotonic() - inicio)
        job.stats = {"pct": 100, "done": total, "total": total,
                     "speed": total / elapsed / 1024 / 1024, "eta": 0}
        await _render_progress(job)


async def comprimir(job: Job, entrada, salida, calidad, dims):
    dims_out = calcular_dims(calidad, dims)
    size_in = os.path.getsize(entrada)
    dur_total = await asyncio.to_thread(duracion_video, entrada)
    intentos = INTENTOS.get(calidad, INTENTOS[480])

    for i, (br, preset, br_a, mono) in enumerate(intentos):
        if job.cancelled:
            raise asyncio.CancelledError()
        if job.skipped:
            raise JobSkipped()

        job.stats = {"pct": 0, "done_bytes": 0, "br": br, "speed": 0, "eta": 0,
                     "processed": 0, "duration": dur_total,
                     "attempt": i + 1, "attempts": len(intentos)}
        await _render_progress(job)

        cmd = ["ffmpeg", "-y", "-nostdin", "-hide_banner", "-nostats",
               "-stats_period", "1", "-progress", "pipe:1", "-i", entrada]
        if dims_out:
            cmd += ["-vf", f"scale={dims_out[0]}:{dims_out[1]}:flags={SCALE_FLAGS}"]
        cmd += [
            "-map", "0:v:0", "-map", "0:a:0?",
            "-sn", "-dn",
            "-c:v", "libx264",
            "-preset", preset,
            "-tune", "zerolatency",
            "-b:v", f"{br}k",
            "-maxrate", f"{int(br * 1.3)}k",
            "-bufsize", f"{br * 2}k",
            "-pix_fmt", "yuv420p", "-profile:v", "main",
            "-fflags", "+genpts", "-avoid_negative_ts", "make_zero",
            "-threads", "0",
            "-x264-params", X264_TUNE_PARAMS,
            "-c:a", "aac", "-b:a", f"{br_a}k",
        ]
        if mono:
            cmd += ["-ac", "1"]
        cmd += ["-movflags", "+faststart", "-max_muxing_queue_size", "4096", salida]

        proc = await asyncio.create_subprocess_exec(
            *cmd, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
        )
        job.ffmpeg_proc = proc
        inicio = time.monotonic()
        error_tail = bytearray()

        async def leer_errores():
            while True:
                chunk = await proc.stderr.read(4096)
                if not chunk:
                    break
                error_tail.extend(chunk)
                del error_tail[:-8192]

        async def lector():
            datos = {}
            while True:
                linea = await proc.stdout.readline()
                if not linea:
                    break
                key, sep, value = linea.decode(errors="replace").strip().partition("=")
                if not sep:
                    continue
                datos[key] = value
                if key != "progress":
                    continue
                try:
                    raw_time = datos.get("out_time_us", datos.get("out_time_ms", "0"))
                    processed = max(0.0, int(raw_time) / 1_000_000)
                except (TypeError, ValueError):
                    processed = job.stats.get("processed", 0)
                try:
                    bytes_out = max(0, int(datos.get("total_size", "0")))
                except (TypeError, ValueError):
                    bytes_out = os.path.getsize(salida) if os.path.exists(salida) else 0
                elapsed = max(0.001, time.monotonic() - inicio)
                encoded = min(processed, dur_total) if dur_total > 0 else processed
                pct = min(99.9, encoded / dur_total * 100) if dur_total > 0 else 0
                eta = int(max(0, dur_total - encoded) * elapsed / encoded) if encoded > 0 else 0
                job.stats.update({"pct": pct, "done_bytes": bytes_out, "br": br,
                                  "speed": bytes_out / 1024 / 1024 / elapsed, "eta": eta,
                                  "processed": encoded, "duration": dur_total})
                datos.clear()
                if not job.paused and not job.cancelled and not job.skipped:
                    await _render_progress(job)

        reader = asyncio.create_task(lector())
        error_reader = asyncio.create_task(leer_errores())

        try:
            await asyncio.wait_for(proc.wait(), timeout=7200)
        except asyncio.TimeoutError:
            if proc.returncode is None:
                proc.kill()
            await proc.wait()
            raise RuntimeError("FFmpeg colgado (tardó demasiado tiempo)")
        except asyncio.CancelledError:
            if proc.returncode is None:
                proc.kill()
            await proc.wait()
            raise
        finally:
            await asyncio.gather(reader, error_reader)
            job.ffmpeg_proc = None

        if job.cancelled:
            raise asyncio.CancelledError()
        if job.skipped:
            raise JobSkipped()

        if proc.returncode != 0:
            log.error("FFmpeg intento %s falló: %s", i + 1,
                      error_tail.decode(errors="replace"))
            if i == len(intentos) - 1:
                raise RuntimeError(f"ffmpeg falló (código {proc.returncode})")
            continue

        if not validar_video(salida):
            await remux_seguro(salida, salida)
            if not validar_video(salida):
                if i == len(intentos) - 1:
                    raise RuntimeError("No se pudo generar un video válido")
                continue

        size_out = os.path.getsize(salida)
        if size_out == 0:
            if i == len(intentos) - 1:
                raise RuntimeError("Video de salida vacío")
            continue

        if size_out < size_in * ACCEPTABLE_OUTPUT_RATIO or i == len(intentos) - 1:
            elapsed = max(0.001, time.monotonic() - inicio)
            job.stats.update({"pct": 100, "done_bytes": size_out, "br": br, "eta": 0,
                              "speed": size_out / 1024 / 1024 / elapsed,
                              "processed": dur_total, "duration": dur_total})
            await _render_progress(job)
            return size_out, br

    raise RuntimeError("No se pudo comprimir el video")


# ═══════════════════════════════════════════════════════════════
#  EJECUCIÓN DE UN ITEM
# ═══════════════════════════════════════════════════════════════
async def ejecutar_item(job: Job):
    item = job.item
    dato = item["dato"]
    calidad = job.calidad
    nombre = job.name
    size = job.size
    user_id = job.user_id
    chat_id = job.chat_id

    initial_text = card("📥 ᴅᴇꜱᴄᴀʀɢᴀɴᴅᴏ", [
        f"📁 {{mono:{nombre}}}",
        f"🎯 Calidad final: {calidad}ᴘ",
        f"📦 {fmt_size(size)}",
        f"{{mono:{barra(0)}}}  0%",
        "",
        "🎛 Pausa o cancela con los botones.",
        "",
        CREATOR_TAG,
    ])

    try:
        await item["event"].edit(initial_text, parse_mode="html",
                                 buttons=_botones_progreso(False))
        job.msg = item["event"]
    except Exception:
        job.msg = await bot.send_message(
            chat_id, initial_text, parse_mode="html",
            buttons=_botones_progreso(False),
        )

    carpeta = dato.get("carpeta") or os.path.abspath(
        f"descargas_{user_id}_{int(time.time())}_{item.get('msg_id', 0)}"
    )
    os.makedirs(carpeta, exist_ok=True)
    nombre_limpio = re.sub(r"[^\w\-_\. ]", "_", nombre)
    entrada = dato.get("entrada") or os.path.join(carpeta, f"original_{nombre_limpio}")
    dato["carpeta"] = carpeta
    dato["entrada"] = entrada

    try:
        estado_partes = entrada + ".parts.json"
        if (os.path.exists(entrada) and os.path.getsize(entrada) == size
                and not os.path.exists(estado_partes)):
            job.stats = {"pct": 100, "done": size, "total": size,
                         "speed": 0, "eta": 0}
            await _render_progress(job)
        else:
            await descargar_con_pausa(job, item["msg"], entrada)
    except JobSkipped:
        raise
    except asyncio.CancelledError:
        shutil.rmtree(carpeta, ignore_errors=True)
        try:
            await job.msg.edit(card("❌ ᴄᴀɴᴄᴇʟᴀᴅᴏ",
                ["Descarga cancelada.", "", CREATOR_TAG]), parse_mode="html")
        except Exception:
            pass
        return
    except Exception as e:
        log.exception("descarga")
        shutil.rmtree(carpeta, ignore_errors=True)
        try:
            await job.msg.edit(f"❌ Error al descargar: {e}", parse_mode="html")
        except Exception:
            pass
        return

    if job.cancelled:
        shutil.rmtree(carpeta, ignore_errors=True)
        return

    job.stage = "comprimiendo"
    intentos = INTENTOS.get(calidad, INTENTOS[480])
    job.stats = {"pct": 0, "done_bytes": 0, "br": intentos[0][0],
                 "speed": 0, "eta": 0}
    await _render_progress(job)

    if not dato.get("dims"):
        dato["dims"] = await asyncio.to_thread(obtener_dimensiones, entrada)

    salida = os.path.join(carpeta, f"video_{calidad}p.mp4")
    try:
        size_out, br_final = await comprimir(job, entrada, salida, calidad, dato["dims"])
    except JobSkipped:
        raise
    except asyncio.CancelledError:
        shutil.rmtree(carpeta, ignore_errors=True)
        try:
            await job.msg.edit(card("❌ ᴄᴀɴᴄᴇʟᴀᴅᴏ",
                ["Compresión cancelada.", "", CREATOR_TAG]), parse_mode="html")
        except Exception:
            pass
        return
    except Exception as e:
        log.exception("compresión")
        shutil.rmtree(carpeta, ignore_errors=True)
        try:
            await job.msg.edit(f"❌ Error al comprimir: {e}", parse_mode="html")
        except Exception:
            pass
        return

    if not validar_video(salida):
        shutil.rmtree(carpeta, ignore_errors=True)
        try:
            await job.msg.edit(card("❌ ᴇʀʀᴏʀ",
                ["Video comprimido inválido.", "", CREATOR_TAG]), parse_mode="html")
        except Exception:
            pass
        return

    red = int((1 - size_out / size) * 100) if size else 0
    tendencia = f"📉 -{red}%" if red > 0 else f"📈 +{abs(red)}%"
    caption = card("✅ ᴠɪᴅᴇᴏ ᴄᴏᴍᴘʀɪᴍɪᴅᴏ", [
        f"📁 {{mono:{nombre}}}",
        f"🎯 Calidad: {calidad}ᴘ · {br_final}kbps",
        f"📦 {fmt_size(size)} → {fmt_size(size_out)}",
        f"📊 {tendencia}",
        "",
        CREATOR_TAG,
    ])

    video_duration = max(1, int(round(await asyncio.to_thread(duracion_video, salida))))
    video_dims = await asyncio.to_thread(obtener_dimensiones, salida) or (0, 0)
    thumb_path = os.path.join(carpeta, "thumb.jpg")
    thumb = thumb_path if await asyncio.to_thread(crear_miniatura, salida, thumb_path) else None
    video_attributes = [DocumentAttributeVideo(
        duration=video_duration,
        w=video_dims[0],
        h=video_dims[1],
        supports_streaming=True,
    )]

    job.stage = "enviando"
    job.stats = {"pct": 0, "done": 0, "total": size_out, "speed": 0, "eta": 0}
    await _render_progress(job)
    upload_started = time.monotonic()
    last_upload_update = 0.0

    async def upload_progress(done, total):
        nonlocal last_upload_update
        now = time.monotonic()
        if now - last_upload_update < 1.0 and done < total:
            return
        last_upload_update = now
        elapsed = max(0.001, now - upload_started)
        speed = done / elapsed
        job.stats = {"pct": min(100.0, done / total * 100) if total else 0,
                     "done": done, "total": total,
                     "speed": speed / 1024 / 1024,
                     "eta": int(max(0, total - done) / speed) if speed else 0}
        await _render_progress(job)

    try:
        sent = await bot.send_file(chat_id, salida, caption=caption,
                                  parse_mode="html", supports_streaming=True,
                                  part_size_kb=512,
                                  attributes=video_attributes, thumb=thumb,
                                  progress_callback=upload_progress)
        try:
            await job.msg.delete()
        except Exception:
            pass
    except Exception as e:
        log.exception("envío")
        try:
            await job.msg.edit(f"❌ Error al enviar: {e}", parse_mode="html")
        except Exception:
            pass
        shutil.rmtree(carpeta, ignore_errors=True)
        return

    try:
        sender = await bot.get_entity(user_id)
        nm = getattr(sender, "first_name", "") or ""
        un = getattr(sender, "username", "") or ""
    except Exception:
        nm, un = "", ""

    await registrar_uso(
        user_id, nm, un, size, size_out, calidad,
        chat_id=chat_id, msg_id=sent.id, filename=nombre,
    )
    shutil.rmtree(carpeta, ignore_errors=True)


# ═══════════════════════════════════════════════════════════════
#  WORKER
# ═══════════════════════════════════════════════════════════════
async def worker_cola():
    global current_job
    log.info("▶️ Worker de cola iniciado")
    while True:
        try:
            item = await cola.pop_next()
            if item is None:
                await asyncio.sleep(0.5)
                continue
            current_job = Job(item)
            try:
                await ejecutar_item(current_job)
            except JobSkipped:
                pass
            except asyncio.CancelledError:
                pass
            except Exception as e:
                log.exception("worker job")
                try:
                    if current_job and current_job.msg:
                        await current_job.msg.edit(f"❌ Error: {e}", parse_mode="html")
                except Exception:
                    pass
            finally:
                current_job = None
                await cola.terminar()
        except asyncio.CancelledError:
            break
        except Exception:
            log.exception("worker loop")
            await asyncio.sleep(1)


# ═══════════════════════════════════════════════════════════════
#  BROADCAST HELPER
# ═══════════════════════════════════════════════════════════════
async def broadcast_all(texto, botones=None):
    if botones is None:
        botones = [[inline_button("↩️ 𝐑𝐞𝐬𝐩𝐨𝐧𝐝𝐞𝐫", b"broadcast_reply")]]
    users = list(_stats["users"].keys())
    enviados, fallidos = 0, 0
    for u in users:
        try:
            await bot.send_message(int(u), texto, parse_mode="html", buttons=botones)
            enviados += 1
        except Exception:
            fallidos += 1
        await asyncio.sleep(0.05)
    return enviados, fallidos


# ═══════════════════════════════════════════════════════════════
#  TECLADO FIJO
# ═══════════════════════════════════════════════════════════════
BTN_TOP = "📊 𝗧𝗢𝗣"
BTN_HIST = "📜 𝗛𝗜𝗦𝗧𝗢𝗥𝗜𝗔𝗟"
BTN_COLA = "⏳ 𝗖𝗢𝗟𝗔"
BTN_ENVIAR = "🗜️ 𝗖𝗢𝗠𝗣𝗥𝗜𝗠𝗜𝗥"
BTN_SOPORTE = "📩 𝗦𝗢𝗣𝗢𝗥𝗧𝗘"
BTN_ADMIN = "👤 𝗔𝗗𝗠𝗜𝗡 𝗣𝗔𝗡𝗘𝗟"
KB_TEXTS = {BTN_TOP, BTN_HIST, BTN_COLA, BTN_ENVIAR, BTN_SOPORTE, BTN_ADMIN}


def main_kb(user_id=None):
    keyboard = [
        [Button.text(BTN_TOP, resize=True, persistent=True),
         Button.text(BTN_HIST)],
        [Button.text(BTN_COLA),
         Button.text(BTN_ENVIAR)],
        [Button.text(BTN_SOPORTE)],
    ]
    keyboard.append([Button.text(BTN_ADMIN)])
    return keyboard


user_states = {}
_ultimos_start = {}
_starts_procesados = {}


# ── Anti-duplicados ROBUSTO (ID + contenido + callbacks) ──
_dup_lock = asyncio.Lock()
_dup_cache: dict = {}
DUP_WINDOW = 15          # ventana de bloqueo en segundos
DUP_CONTENT_WINDOW = 4   # ventana para clicks repetidos de botón


async def es_duplicado(event, content_key: str = None) -> bool:
    """Detecta duplicados por message_id Y por contenido (botones)."""
    now = time.monotonic()
    keys = []

    chat_id = getattr(event, "chat_id", None)
    msg = getattr(event, "message", None)
    msg_id = getattr(msg, "id", None) if msg else None
    if msg_id is not None and chat_id is not None:
        keys.append(("id", chat_id, msg_id))

    if content_key:
        uid = getattr(event, "sender_id", None)
        if uid is not None and chat_id is not None:
            keys.append(("txt", chat_id, uid, content_key))

    if not keys:
        return False

    async with _dup_lock:
        for key in keys:
            prev = _dup_cache.get(key)
            if prev is None:
                continue
            ventana = DUP_CONTENT_WINDOW if key[0] == "txt" else DUP_WINDOW
            if now - prev < ventana:
                return True
        for key in keys:
            _dup_cache[key] = now
        if len(_dup_cache) > 6000:
            cutoff = now - DUP_WINDOW * 6
            for k, v in list(_dup_cache.items()):
                if v < cutoff:
                    del _dup_cache[k]
    return False


async def es_duplicado_cb(event, data_key: bytes = None) -> bool:
    """Deduplicación para CallbackQuery (botones inline)."""
    now = time.monotonic()
    uid = getattr(event, "sender_id", None)
    chat_id = getattr(event, "chat_id", None)
    msg_id = getattr(event, "msg_id", None)
    data = data_key if data_key is not None else getattr(event, "data", b"")
    if uid is None or chat_id is None or msg_id is None:
        return False
    key = ("cb", chat_id, uid, msg_id, bytes(data))
    async with _dup_lock:
        prev = _dup_cache.get(key)
        if prev is not None and now - prev < 3.0:
            return True
        _dup_cache[key] = now
        if len(_dup_cache) > 6000:
            cutoff = now - DUP_WINDOW * 6
            for k, v in list(_dup_cache.items()):
                if v < cutoff:
                    del _dup_cache[k]
    return False


@bot.on(events.NewMessage(incoming=True,
    func=lambda e: e.is_private and esta_bloqueado(e.sender_id)))
async def usuario_bloqueado(event):
    await event.respond("🚫 Tu acceso a este bot está baneado.")
    raise events.StopPropagation


@bot.on(events.CallbackQuery(
    func=lambda e: e.is_private and esta_bloqueado(e.sender_id)))
async def callback_usuario_bloqueado(event):
    await event.answer("🚫 Tu acceso a este bot está baneado", alert=True)
    raise events.StopPropagation


@bot.on(events.CallbackQuery(pattern=rb"^broadcast_reply$"))
async def cb_broadcast_reply(event):
    if esta_bloqueado(event.sender_id):
        await event.answer("🚫 Tu acceso a este bot está baneado", alert=True)
        return
    if await es_duplicado_cb(event):
        await event.answer()
        return
    mensaje_anuncio = getattr(event, "message", None)
    anuncio = (
        getattr(mensaje_anuncio, "raw_text", None)
        or getattr(mensaje_anuncio, "message", None)
        or getattr(mensaje_anuncio, "text", None)
        or ""
    )
    if not isinstance(anuncio, str):
        anuncio = str(anuncio)
    user_states[event.sender_id] = {
        "action": "support",
        "announcement": anuncio[:2500],
    }
    await event.answer("Escribe tu mensaje para el soporte")
    await event.respond(
        card("📩 ꜱᴏᴘᴏʀᴛᴇ", [
            "Escribe tu mensaje y llegará a los administradores.",
            "",
            "Envía /cancelar para abortar.",
            "",
            CREATOR_TAG,
        ]),
        parse_mode="html",
        buttons=main_kb(event.sender_id),
    )


# ═══════════════════════════════════════════════════════════════
#  /start
# ═══════════════════════════════════════════════════════════════
@bot.on(events.NewMessage(incoming=True, pattern=r"^/start(?:\s|$)"))
async def cmd_start(event):
    if not event.is_private:
        return
    ahora = time.monotonic()
    sender_id = event.sender_id
    mensaje_id = getattr(getattr(event, "message", None), "id", None)
    clave = (sender_id, mensaje_id)
    anterior = _ultimos_start.get(sender_id, 0)
    if (ahora - anterior < 3 or
            (mensaje_id is not None and clave in _starts_procesados)):
        return
    _ultimos_start[sender_id] = ahora
    if mensaje_id is not None:
        _starts_procesados[clave] = ahora
        limite = ahora - 60
        for vieja_clave, marca in list(_starts_procesados.items()):
            if marca < limite:
                del _starts_procesados[vieja_clave]

    sender = await event.get_sender()
    nombre = (getattr(sender, "first_name", None) or "").strip()
    apellido = (getattr(sender, "last_name", None) or "").strip()
    display = (nombre + " " + apellido).strip() or "Usuario"
    username = getattr(sender, "username", None) or ""
    uid = event.sender_id

    try:
        await registrar_usuario(uid, display, username)
    except Exception:
        pass

    if en_mantenimiento() and not es_admin(uid):
        await event.respond(
            card("🔧 ᴍᴀɴᴛᴇɴɪᴍɪᴇɴᴛᴏ", [
                f"👤 {display}",
                f"🆔 {{mono:{uid}}}",
                "",
                "El bot está en mantenimiento.",
                "Por ahora vuelve más tarde.",
                "",
                "🔔 Se te avisará cuando esté listo.",
                "",
                CREATOR_TAG,
            ]),
            parse_mode="html",
        )
        return

    lineas = [f"👤 {display}"]
    if username:
        lineas.append(f"🔗 @{username}")
    lineas.append(f"🆔 {{mono:{uid}}}")
    lineas += [
        "",
        "👋 ¡Hola! Envíame un video y",
        "te lo exprimo al máximo. 🔥",
        "",
        "📤 Envía el video para empezar.",
        "🎛 Usa los botones de abajo.",
        "",
        CREATOR_TAG,
    ]
    await event.respond(card("🎬 ᴠɪᴅᴇᴏ ᴄᴏᴍᴘʀᴇꜱꜱᴏʀ", lineas),
                        parse_mode="html", buttons=main_kb(event.sender_id))


# ═══════════════════════════════════════════════════════════════
#  BOTONES DEL TECLADO (con dedup robusto)
# ═══════════════════════════════════════════════════════════════
@bot.on(events.NewMessage(incoming=True,
    func=lambda e: e.is_private and e.raw_text == BTN_ENVIAR))
async def kb_enviar(event):
    if await es_duplicado(event, content_key="BTN_ENVIAR"):
        return
    if en_mantenimiento() and not es_admin(event.sender_id):
        await event.respond(
            card("🔧 ᴍᴀɴᴛᴇɴɪᴍɪᴇɴᴛᴏ", [
                "El bot está en mantenimiento.",
                "Por ahora vuelve más tarde.",
                "",
                "🔔 Se te avisará cuando esté listo.",
                "",
                CREATOR_TAG,
            ]),
            parse_mode="html",
        )
        return
    await event.respond(
        card("📹 ᴇɴᴠɪᴀ ᴜɴ ᴠɪᴅᴇᴏ", [
            "Envíame un video para empezar.",
            "",
            CREATOR_TAG,
        ]),
        parse_mode="html",
        buttons=main_kb(event.sender_id),
    )


@bot.on(events.NewMessage(incoming=True,
    func=lambda e: e.is_private and e.raw_text == BTN_SOPORTE))
async def kb_soporte(event):
    if await es_duplicado(event, content_key="BTN_SOPORTE"):
        return
    user_states[event.sender_id] = {"action": "support"}
    await event.respond(
        card("📩 ꜱᴏᴘᴏʀᴛᴇ", [
            "Escribe tu mensaje aquí y lo",
            "enviaremos al administrador.",
            "",
            "Envía /cancelar para abortar.",
            "",
            CREATOR_TAG,
        ]),
        parse_mode="html", buttons=main_kb(event.sender_id)
    )


@bot.on(events.NewMessage(incoming=True,
    func=lambda e: e.is_private and e.raw_text == BTN_ADMIN))
async def kb_admin_panel(event):
    if await es_duplicado(event, content_key="BTN_ADMIN"):
        return
    if not es_admin(event.sender_id):
        await event.respond("❌ acceso denegado ❌")
        return
    await cmd_admin(event)


@bot.on(events.NewMessage(incoming=True,
    func=lambda e: e.is_private and e.raw_text == BTN_TOP))
async def kb_top(event):
    if await es_duplicado(event, content_key="BTN_TOP"):
        return
    users = [u for u in _stats["users"].values() if u.get("count", 0) > 0]
    if not users:
        texto = card("📊 ᴛᴏᴘ ᴜꜱᴏ", [
            "Aún no hay datos.",
            "",
            "Envía un video para empezar.",
            "",
            CREATOR_TAG,
        ])
    else:
        users.sort(key=lambda u: u.get("total_original", 0), reverse=True)
        lineas = []
        for i, u in enumerate(users[:10], 1):
            medalla = {1: "🥇", 2: "🥈", 3: "🥉"}.get(i, f"{i}.")
            nm = u.get("name") or u.get("username") or "Anón"
            lineas.append(f"{medalla} {nm}")
            lineas.append(f"   📦 {fmt_size(u.get('total_original', 0))} · {u.get('count', 0)}×")
        lineas += ["", CREATOR_TAG]
        texto = card("📊 ᴛᴏᴘ ᴜꜱᴏ", lineas)
    await event.respond(texto, parse_mode="html", buttons=main_kb(event.sender_id))


@bot.on(events.NewMessage(incoming=True,
    func=lambda e: e.is_private and e.raw_text == BTN_HIST))
async def kb_hist(event):
    if await es_duplicado(event, content_key="BTN_HIST"):
        return
    uid = event.sender_id
    items = [h for h in _stats["historial"] if h.get("user_id") == uid][:15]
    titulo = "📜 ᴛᴜ ʜɪꜱᴛᴏʀɪᴀʟ"

    if not items:
        await event.respond(
            card(titulo, ["Sin compresiones registradas.", "", CREATOR_TAG]),
            parse_mode="html", buttons=main_kb(event.sender_id),
        )
        return

    lineas = [f"📁 {len(items)} entradas · toca para reenviar", ""]
    botones = []
    for h in items:
        nm = (h.get("filename") or "video")[:28]
        label = f"🎬 {nm} · {fmt_size(h['comprimido'])} · {h['calidad']}ᴘ"
        if h.get("msg_id"):
            botones.append([inline_button(label, f"hist_item:{h['msg_id']}:{h.get('chat_id', 0)}".encode())])
    botones.append([inline_button("✖ ᴄᴇʀʀᴀʀ", b"cerrar")])

    await event.respond(card(titulo, lineas), parse_mode="html", buttons=botones)


@bot.on(events.NewMessage(incoming=True,
    func=lambda e: e.is_private and e.raw_text == BTN_COLA))
async def kb_cola(event):
    if await es_duplicado(event, content_key="BTN_COLA"):
        return
    items_snap, proc = await cola.snapshot()
    msg = await event.respond(
        cola._texto_cola(items_snap, proc),
        buttons=[[inline_button("✖ ᴄᴇʀʀᴀʀ", b"cerrar")]],
        parse_mode="html",
    )
    cola.add_observer(event.chat_id, msg.id, msg)


# ═══════════════════════════════════════════════════════════════
#  CALLBACKS: PAUSA / RESUME / CANCEL
# ═══════════════════════════════════════════════════════════════
@bot.on(events.CallbackQuery(pattern=rb"^job_pause$"))
async def cb_job_pause(event):
    if await es_duplicado_cb(event):
        await event.answer()
        return
    job = current_job
    if not job or job.user_id != event.sender_id:
        await event.answer("No es tu trabajo", alert=True)
        return
    if job.paused:
        await event.answer("Ya está pausado")
        return
    job.paused = True
    job.skipped = True
    job.pause_evt.set()
    if job.ffmpeg_proc:
        try: job.ffmpeg_proc.kill()
        except Exception: pass
    cola.paused_items[event.sender_id] = job
    await event.answer("⏸ Pausado. Has perdido tu turno.")
    try:
        await event.edit(
            card("⏸ ᴘᴀᴜꜱᴀᴅᴏ", [
                "Has pausado tu trabajo.",
                "Al reanudar, irás al final de la cola.",
                "",
                CREATOR_TAG
            ]),
            buttons=[[inline_button("▶️ ʀᴇᴀɴᴜᴅᴀʀ", b"job_resume"),
                      inline_button("❌ ᴄᴀɴᴄᴇʟᴀʀ", b"job_cancel")]],
            parse_mode="html"
        )
    except Exception: pass


@bot.on(events.CallbackQuery(pattern=rb"^job_resume$"))
async def cb_job_resume(event):
    if await es_duplicado_cb(event):
        await event.answer()
        return
    uid = event.sender_id
    job = cola.paused_items.pop(uid, None)
    if not job:
        await event.answer("No tienes trabajos pausados.", alert=True)
        return
    job.paused = False
    job.skipped = False
    job.item["event"] = event
    job.item["msg_id"] = event.msg_id
    job.item["added_at"] = time.time()
    await cola.agregar(job.item)
    await event.answer("▶️ Reanudado. Añadido al final de la cola.")
    try:
        await event.edit(
            card("⏳ ᴇɴ ᴄᴏʟᴀ", [
                "Tu trabajo ha sido reanudado.",
                "Se ha movido al final de la cola.",
                "",
                CREATOR_TAG
            ]),
            parse_mode="html"
        )
    except Exception: pass


@bot.on(events.CallbackQuery(pattern=rb"^job_cancel$"))
async def cb_job_cancel(event):
    if await es_duplicado_cb(event):
        await event.answer()
        return
    uid = event.sender_id
    if uid in cola.paused_items:
        p_job = cola.paused_items.pop(uid)
        if p_job.item.get("dato") and p_job.item["dato"].get("carpeta"):
            shutil.rmtree(p_job.item["dato"]["carpeta"], ignore_errors=True)
        await event.answer("❌ Cancelado (desde pausa)")
        try:
            await event.edit(card("❌ ᴄᴀɴᴄᴇʟᴀᴅᴏ",
                ["Trabajo eliminado.", "", CREATOR_TAG]), parse_mode="html")
        except Exception: pass
        return
    job = current_job
    if not job or job.user_id != uid:
        await event.answer("No es tu trabajo", alert=True)
        return
    job.cancelled = True
    job.pause_evt.set()
    if job.ffmpeg_proc:
        try: job.ffmpeg_proc.kill()
        except Exception: pass
    await event.answer("❌ Cancelado")


# ═══════════════════════════════════════════════════════════════
#  CALLBACKS GENERALES
# ═══════════════════════════════════════════════════════════════
@bot.on(events.CallbackQuery(pattern=rb"^cerrar$"))
async def cb_cerrar(event):
    cola.remove_observer(event.chat_id, event.msg_id)
    await event.answer()
    try:
        await event.delete()
    except Exception:
        pass


@bot.on(events.CallbackQuery(pattern=rb"^cancel:queue$"))
async def cb_cancel_queue(event):
    if await es_duplicado_cb(event):
        await event.answer()
        return
    await event.answer()
    await cola.cancelar_item_por_msg(event.sender_id, event.msg_id)
    try:
        await event.edit(
            card("❌ ᴄᴀɴᴄᴇʟᴀᴅᴏ", [
                "Este video salió de la cola.",
                "",
                "Los demás siguen en cola.",
                "",
                CREATOR_TAG,
            ]),
            parse_mode="html",
        )
    except Exception:
        pass


@bot.on(events.CallbackQuery(pattern=rb"^hist_item:(\d+):(-?\d+)$"))
async def cb_hist_item(event):
    if await es_duplicado_cb(event):
        await event.answer()
        return
    m = re.match(rb"^hist_item:(\d+):(-?\d+)$", event.data)
    msg_id = int(m.group(1))
    chat_id = int(m.group(2)) or event.chat_id
    try:
        await bot.forward_messages(entity=event.chat_id, messages=msg_id, from_peer=chat_id)
        await event.answer("✅ Video reenviado")
    except Exception as e:
        log.warning(f"forward hist falló: {e}")
        await event.answer("❌ No se pudo reenviar (¿fue borrado?)", alert=True)


# ═══════════════════════════════════════════════════════════════
#  RECEPCIÓN DE VIDEO  (cola ilimitada)
# ═══════════════════════════════════════════════════════════════
@bot.on(events.NewMessage(incoming=True,
    func=lambda e: e.is_private and e.message and e.message.file is not None))
async def recibir(event):
    if en_mantenimiento() and not es_admin(event.sender_id):
        await event.respond(
            card("🔧 ᴍᴀɴᴛᴇɴɪᴍɪᴇɴᴛᴏ", [
                "El bot está en mantenimiento.",
                "Por ahora vuelve más tarde.",
                "",
                "🔔 Se te avisará cuando esté listo.",
                "",
                CREATOR_TAG,
            ]),
            parse_mode="html",
        )
        return

    # ⬇️ Anti-duplicado por si Telegram reentrega el vídeo
    if await es_duplicado(event, content_key="recibir_video"):
        return

    f = event.message.file
    mime = f.mime_type or ""
    nombre = f.name or "video.mp4"
    lname = nombre.lower()
    if not mime.startswith("video/") and not lname.endswith(EXT):
        await event.respond("🚫 Eso no parece ser un video.")
        return

    size = f.size or 0
    w = getattr(f, "width", None)
    h = getattr(f, "height", None)
    dur = getattr(f, "duration", None) or 0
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
            parse_mode="html", buttons=main_kb(event.sender_id),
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

    botones, fila = [], []
    for q in disponibles:
        fila.append(inline_button(labels[q], str(q).encode()))
        if len(fila) == 2:
            botones.append(fila)
            fila = []
    if fila:
        botones.append(fila)
    botones.append([inline_button("❌ ᴄᴀɴᴄᴇʟᴀʀ", b"cancel")])

    aviso = await event.respond(card("🎬 ᴠɪᴅᴇᴏ ᴅᴇᴛᴇᴄᴛᴀᴅᴏ", lineas),
                                buttons=botones, parse_mode="html")

    videos[(event.chat_id, aviso.id)] = {
        "chat_id": event.chat_id,
        "user_id": event.sender_id,
        "carpeta": None, "entrada": None, "dims": dims, "size": size,
        "name": nombre, "dur": dur, "msg": event.message,
        "aviso_id": aviso.id, "disponibles": disponibles,
    }


@bot.on(events.CallbackQuery(pattern=rb"^(360|480|720|1080)$"))
async def elegir(event):
    if await es_duplicado_cb(event):
        await event.answer()
        return
    if en_mantenimiento() and not es_admin(event.sender_id):
        await event.answer("Mantenimiento activo.", alert=True)
        return
    key = (event.chat_id, event.msg_id)
    dato = videos.get(key)
    if not dato:
        await event.answer("Envía un video primero.", alert=True)
        return
    calidad = int(event.data.decode())
    if calidad not in dato.get("disponibles", []):
        await event.answer("Calidad no disponible.", alert=True)
        return
    size = dato["size"]
    est = estimar_salida(size, dato["dur"], calidad)
    if size and est >= size:
        await event.answer("Esta calidad no reduciría el tamaño.", alert=True)
        return
    red = int((1 - est / size) * 100) if size else 0
    aviso = f"🔥 Reducción agresiva: -{red}%" if red >= 70 else f"📉 Reducción estimada: -{red}%"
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
        buttons=[[inline_button("✅ ᴀᴄᴇᴘᴛᴀʀ", f"ok:{calidad}".encode()),
                  inline_button("❌ ʀᴇᴄʜᴀᴢᴀʀ", b"no")]],
        parse_mode="html",
    )


@bot.on(events.CallbackQuery(pattern=rb"^no$|^cancel$"))
async def cancelar(event):
    if await es_duplicado_cb(event):
        await event.answer()
        return
    key = (event.chat_id, event.msg_id)
    dato = videos.pop(key, None)
    if dato and dato.get("carpeta"):
        shutil.rmtree(dato["carpeta"], ignore_errors=True)
    await event.answer()
    await event.edit("❌ ᴄᴀɴᴄᴇʟᴀᴅᴏ. Envía otro video cuando quieras.")


@bot.on(events.CallbackQuery(pattern=rb"^ok:(\d+)$"))
async def aceptar(event):
    if await es_duplicado_cb(event):
        await event.answer()
        return
    if en_mantenimiento() and not es_admin(event.sender_id):
        await event.answer("Mantenimiento activo.", alert=True)
        return
    calidad = int(re.match(rb"^ok:(\d+)$", event.data).group(1))
    key = (event.chat_id, event.msg_id)
    dato = videos.get(key)
    if not dato:
        await event.answer("Sesión expirada.", alert=True)
        return

    size = dato["size"]
    est = estimar_salida(size, dato["dur"], calidad)
    if size and est >= size:
        await event.answer("Esta calidad no reduciría el tamaño.", alert=True)
        return

    await event.answer()
    await cola.agregar({
        "user_id": event.sender_id,
        "chat_id": event.chat_id,
        "name": dato["name"],
        "calidad": calidad,
        "size": size,
        "dato": dato,
        "event": event,
        "msg": dato["msg"],
        "msg_id": event.msg_id,
        "added_at": time.time(),
    })
    videos.pop(key, None)


# ═══════════════════════════════════════════════════════════════
#  ADMIN
# ═══════════════════════════════════════════════════════════════
admin_states = {}


@bot.on(events.NewMessage(incoming=True, pattern=r"^/admin$"))
async def cmd_admin(event):
    if not event.is_private:
        return
    if not es_admin(event.sender_id):
        return
    mant = en_mantenimiento()
    await event.respond(
        card("🛡 ᴘᴀɴᴇʟ ᴀᴅᴍɪɴ", [
            f"🔧 Mantenimiento: {'🟢 ACTIVO' if mant else '🔴 INACTIVO'}",
            "",
            "Elige una acción:",
            "",
            CREATOR_TAG,
        ]),
        parse_mode="html",
        buttons=[
            [inline_button(
                "🔴 ᴅᴇꜱᴀᴄᴛɪᴠᴀʀ ᴍᴀɴᴛᴇɴɪᴍɪᴇɴᴛᴏ" if mant else "🟢 ᴀᴄᴛɪᴠᴀʀ ᴍᴀɴᴛᴇɴɪᴍɪᴇɴᴛᴏ",
                b"adm_mant_toggle"
            )],
            [inline_button("➕ ᴀɢʀᴇɢᴀʀ ᴀᴅᴍɪɴ", b"adm_add"),
             inline_button("➖ ǫᴜɪᴛᴀʀ ᴀᴅᴍɪɴ", b"adm_del")],
            [inline_button("🛑 ʙʟᴏǫᴜᴇᴀʀ", b"adm_ban"),
             inline_button("✅ ᴅᴇꜱʙʟᴏǫᴜᴇᴀʀ", b"adm_unban")],
            [inline_button("🗒️ ʙʟᴏǫᴜᴇᴀᴅᴏꜱ", b"adm_banned")],
            [inline_button("📋 ʟɪꜱᴛᴀ ᴅᴇ ᴀᴅᴍ", b"adm_list"),
             inline_button("📊 ꜱᴛᴀᴛꜱ", b"adm_stats")],
            [inline_button("📝 ʀᴇɢɪꜱᴛʀᴏꜱ", b"adm_registros"),
             inline_button("📢 ᴀɴᴜɴᴄɪᴀʀ", b"adm_broadcast")],
        ],
    )


@bot.on(events.CallbackQuery(pattern=rb"^adm_mant_toggle$"))
async def cb_adm_mant(event):
    if await es_duplicado_cb(event):
        await event.answer()
        return
    if not es_admin(event.sender_id):
        await event.answer("Solo admin.", alert=True)
        return
    _stats["mantenimiento"] = not _stats.get("mantenimiento", False)
    save_stats()
    activo = _stats["mantenimiento"]
    await event.answer("🔧 Mantenimiento ACTIVADO" if activo else "✅ Mantenimiento DESACTIVADO")

    if activo:
        msg_texto = card("🔧 ᴍᴀɴᴛᴇɴɪᴍɪᴇɴᴛᴏ ᴀᴄᴛɪᴠᴀᴅᴏ", [
            "El bot entra en mantenimiento.",
            "",
            "🚫 No se podrán enviar videos",
            "por un rato.",
            "",
            "🔔 Se te avisará cuando vuelva.",
            "",
            CREATOR_TAG,
        ])
    else:
        msg_texto = card("✅ ʙᴏᴛ ᴇɴ ʟíɴᴇᴀ", [
            "¡El bot está en línea otra vez!",
            "",
            "Ya puedes usar el bot con normalidad.",
            "",
            "📤 Envía tu video cuando quieras.",
            "",
            CREATOR_TAG,
        ])

    await event.edit(
        card("🛡 ᴘᴀɴᴇʟ ᴀᴅᴍɪɴ", [
            f"🔧 Mantenimiento: {'🟢 ACTIVO' if activo else '🔴 INACTIVO'}",
            "",
            "📢 Enviando aviso a todos los usuarios…",
            "",
            CREATOR_TAG,
        ]),
        parse_mode="html",
        buttons=[
            [inline_button(
                "🔴 ᴅᴇꜱᴀᴄᴛɪᴠᴀʀ ᴍᴀɴᴛᴇɴɪᴍɪᴇɴᴛᴏ" if activo else "🟢 ᴀᴄᴛɪᴠᴀʀ ᴍᴀɴᴛᴇɴɪᴍɪᴇɴᴛᴏ",
                b"adm_mant_toggle"
            )],
            [inline_button("➕ ᴀɢʀᴇɢᴀʀ ᴀᴅᴍɪɴ", b"adm_add"),
             inline_button("➖ ǫᴜɪᴛᴀʀ ᴀᴅᴍɪɴ", b"adm_del")],
            [inline_button("🛑 ʙʟᴏǫᴜᴇᴀʀ", b"adm_ban"),
             inline_button("✅ ᴅᴇꜱʙʟᴏǫᴜᴇᴀʀ", b"adm_unban")],
            [inline_button("🗒️ ʙʟᴏǫᴜᴇᴀᴅᴏꜱ", b"adm_banned")],
            [inline_button("📋 ʟɪꜱᴛᴀ ᴅᴇ ᴀᴅᴍ", b"adm_list"),
             inline_button("📊 ꜱᴛᴀᴛꜱ", b"adm_stats")],
            [inline_button("📝 ʀᴇɢɪꜱᴛʀᴏꜱ", b"adm_registros"),
             inline_button("📢 ᴀɴᴜɴᴄɪᴀʀ", b"adm_broadcast")],
        ],
    )

    async def avisar():
        env, fall = await broadcast_all(msg_texto)
        log.info(f"📢 Aviso mantenimiento: {env} ok, {fall} fallidos")

    asyncio.create_task(avisar())


@bot.on(events.CallbackQuery(pattern=rb"^adm_add$"))
async def cb_adm_add(event):
    if await es_duplicado_cb(event):
        await event.answer()
        return
    if not es_admin(event.sender_id):
        await event.answer("Solo admin.", alert=True)
        return
    admin_states[event.sender_id] = {"action": "add_admin"}
    await event.answer()
    await event.edit(
        card("➕ ᴀɢʀᴇɢᴀʀ ᴀᴅᴍɪɴ", [
            "Envíame el ID numérico del nuevo admin.",
            "Puedes obtenerlo con @userinfobot.",
            "",
            "Envía /cancelar para abortar.",
            "",
            CREATOR_TAG,
        ]),
        parse_mode="html",
    )


@bot.on(events.CallbackQuery(pattern=rb"^adm_del$"))
async def cb_adm_del(event):
    if await es_duplicado_cb(event):
        await event.answer()
        return
    if not es_admin(event.sender_id):
        await event.answer("Solo admin.", alert=True)
        return
    admin_states[event.sender_id] = {"action": "del_admin"}
    await event.answer()
    await event.edit(
        card("➖ ǫᴜɪᴛᴀʀ ᴀᴅᴍɪɴ", [
            "Envíame el ID del admin a quitar.",
            "",
            "Envía /cancelar para abortar.",
            "",
            CREATOR_TAG,
        ]),
        parse_mode="html",
    )


@bot.on(events.CallbackQuery(pattern=rb"^adm_ban$"))
async def cb_adm_ban(event):
    if await es_duplicado_cb(event):
        await event.answer()
        return
    if not es_admin(event.sender_id):
        await event.answer("Solo admin.", alert=True)
        return
    admin_states[event.sender_id] = {"action": "ban_user"}
    await event.answer()
    await event.edit(
        card("🚫 ʙʟᴏǫᴜᴇᴀʀ ᴜꜱᴜᴀʀɪᴏ", [
            "Envíame el ID o @username.",
            "Ese usuario no podrá usar el bot.",
            "Los admins no se pueden bloquear.",
            "",
            "Envía /cancelar para abortar.",
            "",
            CREATOR_TAG,
        ]),
        parse_mode="html",
    )


@bot.on(events.CallbackQuery(pattern=rb"^adm_unban$"))
async def cb_adm_unban(event):
    if await es_duplicado_cb(event):
        await event.answer()
        return
    if not es_admin(event.sender_id):
        await event.answer("Solo admin.", alert=True)
        return
    admin_states[event.sender_id] = {"action": "unban_user"}
    await event.answer()
    await event.edit(
        card("✅ ᴅᴇꜱʙʟᴏǫᴜᴇᴀʀ ᴜꜱᴜᴀʀɪᴏ", [
            "Envíame el ID numérico o @username.",
            "El usuario podrá volver a usar el bot.",
            "",
            "Envía /cancelar para abortar.",
            "",
            CREATOR_TAG,
        ]),
        parse_mode="html",
    )


@bot.on(events.CallbackQuery(pattern=rb"^adm_banned$"))
async def cb_adm_banned(event):
    if await es_duplicado_cb(event):
        await event.answer()
        return
    if not es_admin(event.sender_id):
        await event.answer("Solo admin.", alert=True)
        return
    baneados = _stats.get("baneados", {})
    lineas = [f"🚫 Usuarios bloqueados: {len(baneados)}", ""]
    if baneados:
        for uid, dato in list(baneados.items())[:100]:
            nombre = dato.get("name") or "Sin nombre"
            username = dato.get("username")
            cuenta = f"@{username}" if username else "sin username"
            lineas.append(f"• {nombre} · {cuenta} · {uid}")
    else:
        lineas.append("No hay usuarios bloqueados.")
    lineas += ["", CREATOR_TAG]
    await event.answer()
    await event.edit(card("🚫 ᴜꜱᴜᴀʀɪᴏꜱ ʙʟᴏǫᴜᴇᴀᴅᴏꜱ", lineas), parse_mode="html")


@bot.on(events.CallbackQuery(pattern=rb"^adm_list$"))
async def cb_adm_list(event):
    if await es_duplicado_cb(event):
        await event.answer()
        return
    if not es_admin(event.sender_id):
        await event.answer("Solo admin.", alert=True)
        return
    lineas = [f"👑 Dueño: {ADMIN_ID}" if ADMIN_ID else "👑 Dueño: (no configurado)", ""]
    admins = [a for a in admin_ids() if a != ADMIN_ID]
    if admins:
        lineas.append(f"🛡 Admins ({len(admins)}):")
        for a in admins:
            lineas.append(f"• {a}")
    else:
        lineas.append("🛡 Sin admins adicionales.")
    lineas += ["", CREATOR_TAG]
    await event.answer()
    await event.edit(card("📋 ᴀᴅᴍɪɴꜱ", lineas), parse_mode="html")


@bot.on(events.CallbackQuery(pattern=rb"^adm_stats$"))
async def cb_adm_stats(event):
    if await es_duplicado_cb(event):
        await event.answer()
        return
    if not es_admin(event.sender_id):
        await event.answer("Solo admin.", alert=True)
        return
    total_orig = sum(u.get("total_original", 0) for u in _stats["users"].values())
    total_comp = sum(u.get("total_comprimido", 0) for u in _stats["users"].values())
    total_ops = sum(u.get("count", 0) for u in _stats["users"].values())
    await event.answer()
    await event.edit(
        card("📊 ꜱᴛᴀᴛꜱ ɢʟᴏʙᴀʟᴇꜱ", [
            f"👥 Usuarios: {len(_stats['users'])}",
            f"🛡 Admins: {len(admin_ids())}",
            f"⚙️ Operaciones: {total_ops}",
            f"📦 Subido: {fmt_size(total_orig)}",
            f"📉 Comprimido: {fmt_size(total_comp)}",
            f"🔧 Mantenimiento: {'SÍ' if en_mantenimiento() else 'NO'}",
            "",
            CREATOR_TAG,
        ]),
        parse_mode="html",
    )


@bot.on(events.CallbackQuery(pattern=rb"^adm_registros$"))
async def cb_adm_registros(event):
    if await es_duplicado_cb(event):
        await event.answer()
        return
    if not es_admin(event.sender_id):
        await event.answer("Solo admin.", alert=True)
        return
    users = _stats.get("users", {})
    admins = [a for a in admin_ids() if a != ADMIN_ID]
    lineas = [f"👥 Usuarios totales: {len(users)}",
              f"🛡 Admins extra: {len(admins)}", ""]
    if admins:
        lineas.append("🛡 ʟɪꜱᴛᴀ ᴅᴇ ᴀᴅᴍɪɴꜱ:")
        for a in admins:
            lineas.append(f"• {a}")
        lineas.append("")
    activos = sorted(users.items(), key=lambda x: x[1].get("count", 0), reverse=True)
    if activos:
        lineas.append("📊 ᴜꜱᴜᴀʀɪᴏꜱ ᴍÁꜱ ᴀᴄᴛɪᴠᴏꜱ:")
        for uid, u in activos[:10]:
            nm = u.get("name") or u.get("username") or "Anon"
            lineas.append(f"• {nm} ({uid}) · {u.get('count', 0)}×")
    lineas += ["", CREATOR_TAG]
    await event.answer()
    await event.edit(card("📋 ʀᴇɢɪꜱᴛʀᴏꜱ", lineas), parse_mode="html")


@bot.on(events.CallbackQuery(pattern=rb"^adm_broadcast$"))
async def cb_adm_broadcast(event):
    if await es_duplicado_cb(event):
        await event.answer()
        return
    if not es_admin(event.sender_id):
        await event.answer("Solo admin.", alert=True)
        return
    admin_states[event.sender_id] = {"action": "broadcast"}
    await event.answer()
    await event.edit(
        card("📢 ᴀᴠɪѕᴏ", [
            "Envía el mensaje que se mandará a TODOS",
            "los usuarios registrados.",
            "",
            "Puedes usar HTML básico (<b>, <i>, <code>).",
            "Envía /cancelar para abortar.",
            "",
            CREATOR_TAG,
        ]),
        parse_mode="html",
    )


@bot.on(events.CallbackQuery(pattern=rb"^support_reply:(\d+)$"))
async def cb_support_reply(event):
    if await es_duplicado_cb(event):
        await event.answer()
        return
    if not es_admin(event.sender_id):
        await event.answer("Solo admin.", alert=True)
        return
    match = re.match(rb"^support_reply:(\d+)$", event.data or b"")
    if not match:
        await event.answer("Solicitud inválida.", alert=True)
        return
    target_id = int(match.group(1))
    admin_states[event.sender_id] = {
        "action": "support_reply",
        "target_id": target_id,
    }
    await event.answer()
    await event.respond(
        card("↩️ ʀᴇꜱᴘᴜᴇꜱᴛᴀ ᴅᴇ ꜱᴏᴘᴏʀᴛᴇ", [
            f"🆔 Usuario: {{mono:{target_id}}}",
            "",
            "Escribe tu respuesta y se enviará",
            "solamente a ese usuario.",
            "",
            "Envía /cancelar para abortar.",
            "",
            CREATOR_TAG,
        ]),
        parse_mode="html",
    )


@bot.on(events.NewMessage(incoming=True,
    func=lambda e: e.is_private and e.sender_id in admin_states
    and e.raw_text and e.raw_text not in KB_TEXTS))
async def admin_state_input(event):
    uid = event.sender_id
    if uid not in admin_states:
        return
    state = admin_states[uid]
    action = state["action"]
    text = (event.raw_text or "").strip()

    if text == "/cancelar":
        del admin_states[uid]
        await event.respond("✓ ᴄᴀɴᴄᴇʟᴀᴅᴏ.", buttons=main_kb(event.sender_id))
        return

    if action in ("add_admin", "del_admin"):
        try:
            new_id = int(text)
        except ValueError:
            await event.respond("❌ ID inválido. Envía solo números.")
            return
        admins = _stats.setdefault("admins", [])
        if action == "add_admin":
            if new_id == ADMIN_ID:
                await event.respond("Ese ya es el dueño.")
                del admin_states[uid]
                return
            if es_admin(new_id):
                await event.respond("Ya es admin.")
                del admin_states[uid]
                return
            admins.append(new_id)
            save_stats()
            await event.respond(f"✅ Admin agregado: {new_id}", buttons=main_kb(event.sender_id))
        else:
            if new_id == ADMIN_ID:
                await event.respond("No puedes quitar al dueño.")
                del admin_states[uid]
                return
            if new_id in EXTRA_ADMIN_IDS:
                await event.respond("Ese admin está configurado en el repositorio.")
                del admin_states[uid]
                return
            if new_id not in admins:
                await event.respond("Ese ID no es admin.")
                del admin_states[uid]
                return
            admins.remove(new_id)
            save_stats()
            await event.respond(f"✅ Admin removido: {new_id}", buttons=main_kb(event.sender_id))
        del admin_states[uid]
        return

    if action in ("ban_user", "unban_user"):
        objetivo = await resolver_usuario(text)
        if not objetivo:
            await event.respond("❌ No encontré ese usuario. Envía un ID o @username válido.")
            return
        target_id, nombre, username = objetivo
        baneados = _stats.setdefault("baneados", {})
        key = str(target_id)
        if action == "ban_user":
            if es_admin(target_id):
                await event.respond("❌ No se puede bloquear a un administrador.")
                del admin_states[uid]
                return
            if key in baneados:
                await event.respond("Ese usuario ya está bloqueado.", buttons=main_kb(event.sender_id))
                del admin_states[uid]
                return
            baneados[key] = {
                "name": nombre or "Sin nombre",
                "username": username or "",
                "ts": time.time(),
            }
            save_stats()
            await event.respond(
                f"🚫 Usuario bloqueado: {nombre or username or target_id} ({target_id})",
                buttons=main_kb(event.sender_id),
            )
        else:
            if key not in baneados:
                await event.respond("Ese usuario no está bloqueado.", buttons=main_kb(event.sender_id))
                del admin_states[uid]
                return
            del baneados[key]
            save_stats()
            await event.respond(
                f"✅ Usuario desbloqueado: {nombre or username or target_id} ({target_id})",
                buttons=main_kb(event.sender_id),
            )
        del admin_states[uid]
        return

    if action == "support_reply":
        target_id = int(state["target_id"])
        del admin_states[uid]
        try:
            await bot.send_message(
                target_id,
                card("📩 ʀᴇꜱᴘᴜᴇꜱᴛᴀ ᴅᴇ ꜱᴏᴘᴏʀᴛᴇ", [
                    text,
                    "",
                    CREATOR_TAG,
                ]),
                parse_mode="html",
            )
            await event.respond(
                f"✓ ʀᴇѕᴘᴜᴇѕᴛᴀ ᴇɴᴠɪᴀᴅᴀ ᴀ {{mono:{target_id}}}.",
                buttons=main_kb(event.sender_id),
            )
        except Exception as e:
            log.warning("No se pudo enviar respuesta de soporte a %s: %s", target_id, e)
            await event.respond(
                "❌ No se pudo enviar la respuesta. El usuario quizá bloqueó el bot.",
                buttons=main_kb(event.sender_id),
            )
        return

    if action == "broadcast":
        del admin_states[uid]
        status = await event.respond("📢 Enviando…")
        env, fall = await broadcast_all(text)
        try:
            await status.edit(
                card("📢 ᴀᴠɪѕᴏ ᴛᴇʀᴍɪɴᴀᴅᴏ", [
                    f"✅ Enviados: {env}",
                    f"❌ Fallidos: {fall}",
                    "",
                    CREATOR_TAG,
                ]),
                parse_mode="html",
            )
        except Exception:
            pass
        return


@bot.on(events.NewMessage(incoming=True,
    func=lambda e: e.is_private and e.sender_id in user_states
    and e.raw_text not in KB_TEXTS))
async def user_state_input(event):
    uid = event.sender_id
    if uid not in user_states:
        return
    state = user_states[uid]
    action = state.get("action")
    text = (event.raw_text or "").strip()

    if text == "/cancelar":
        del user_states[uid]
        await event.respond("✓ ᴄᴀɴᴄᴇʟᴀᴅᴏ.", buttons=main_kb(event.sender_id))
        return

    if action == "support":
        del user_states[uid]
        sender = await event.get_sender()
        nombre = (getattr(sender, "first_name", None) or "").strip()
        username = f"@{sender.username}" if getattr(sender, "username", None) else "Sin @"

        anuncio = state.get("announcement", "").strip()
        titulo = "📩 ʀᴇꜱᴘᴜᴇꜱᴛᴀ ᴀ ᴀɴᴜɴᴄɪᴏ" if anuncio else "📩 ᴍᴇɴꜱᴀᴊᴇ ᴅᴇ ꜱᴏᴘᴏʀᴛᴇ"
        lineas_aviso = [
            f"👤 De: {nombre}",
            f"🔗 User: {username}",
            f"🆔 ID: {{mono:{uid}}}",
        ]
        if anuncio:
            lineas_aviso += [
                "",
                "<b>📣 ANUNCIO AL QUE RESPONDE</b>",
                anuncio,
            ]
        lineas_aviso += [
            "",
            "<b>💬 MENSAJE DEL USUARIO</b>",
            f"{text}",
            "",
            CREATOR_TAG,
        ]
        aviso_admin = card(titulo, lineas_aviso)

        admins_list = admin_ids()
        enviado = False
        for adm in admins_list:
            if not adm: continue
            try:
                await bot.send_message(
                    adm,
                    aviso_admin,
                    parse_mode="html",
                    buttons=[[inline_button(
                        "↩️ 𝐑𝐞𝐬𝐩𝐨𝐧𝐝𝐞𝐫",
                        f"support_reply:{uid}".encode(),
                    )]],
                )
                enviado = True
            except Exception:
                pass

        if enviado:
            await event.respond("✅ Tu mensaje ha sido enviado al soporte.", buttons=main_kb(event.sender_id))
        else:
            await event.respond("❌ No se pudo enviar el mensaje (no hay admins disponibles).", buttons=main_kb(event.sender_id))
        return


# ═══════════════════════════════════════════════════════════════
#  TEXTO LIBRE
# ═══════════════════════════════════════════════════════════════
@bot.on(events.NewMessage(incoming=True,
    func=lambda e: e.is_private and e.message and e.message.file is None
    and e.raw_text and not e.raw_text.startswith("/")
    and e.raw_text not in KB_TEXTS
    and e.sender_id not in admin_states
    and e.sender_id not in user_states))
async def texto(event):
    return


# ═══════════════════════════════════════════════════════════════
#  SERVIDOR HTTP PARA HOSTING
# ═══════════════════════════════════════════════════════════════
async def _health_client(reader, writer):
    try:
        await asyncio.wait_for(reader.read(2048), timeout=5)
        body = b"ok\n"
        writer.write(
            b"HTTP/1.1 200 OK\r\n"
            b"Content-Type: text/plain; charset=utf-8\r\n"
            b"Content-Length: 3\r\n"
            b"Connection: close\r\n\r\n" + body
        )
        await writer.drain()
    except Exception:
        pass
    finally:
        writer.close()
        try:
            await writer.wait_closed()
        except Exception:
            pass


async def iniciar_servidor_health():
    port = int(os.environ.get("PORT", "8080"))
    server = await asyncio.start_server(_health_client, "0.0.0.0", port)
    log.info("✅ Health server activo en el puerto %s", port)
    return server


async def mantener_instancia_activa():
    url = (os.environ.get("HEALTHCHECK_URL") or
           os.environ.get("RENDER_EXTERNAL_URL"))
    if not url:
        return
    url = url.rstrip("/") + "/health"
    while True:
        await asyncio.sleep(5 * 60)
        try:
            await asyncio.to_thread(urllib.request.urlopen, url, timeout=15)
            log.debug("Health ping enviado a %s", url)
        except Exception as exc:
            log.warning("Health ping falló: %s", exc)


# ═══════════════════════════════════════════════════════════════
#  MAIN
# ═══════════════════════════════════════════════════════════════
async def main():
    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        raise RuntimeError("Falta ffmpeg/ffprobe. Instálalos con: sudo apt install ffmpeg")

    health_server = await iniciar_servidor_health()
    keepalive_task = asyncio.create_task(mantener_instancia_activa())
    log.info("Iniciando conexión con Telegram...")
    try:
        while True:
            try:
                await bot.start(bot_token=BOT_TOKEN)
                yo = await bot.get_me()
                log.info("✅ Bot @%s funcionando · CREADOR NIURCA", yo.username)
                break
            except FloodWaitError as exc:
                wait = max(1, int(getattr(exc, "seconds", 60)))
                log.error("FloodWait: esperando %s segundos sin cerrar el bot.", wait)
                await bot.disconnect()
                await asyncio.sleep(wait)
            except Exception as exc:
                log.error("Error de conexión: %s. Reintentando en 30s.", exc)
                await bot.disconnect()
                await asyncio.sleep(30)

        asyncio.create_task(worker_cola())
        log.info("✅ Worker de la cola iniciado.")
        log.info("Esperando mensajes...")
        await bot.run_until_disconnected()
    finally:
        keepalive_task.cancel()
        health_server.close()
        await health_server.wait_closed()


if __name__ == "__main__":
    asyncio.run(main())
