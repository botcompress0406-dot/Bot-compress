"""Pruebas locales: nunca importar bot.py ni ejecutar Telethon.

Ejecutar:
    BOT_SOURCE=/ruta/al/bot.py python3 -m unittest discover -s /ruta/pruebas -v

BOT_SOURCE permite apuntar a otra copia de bot.py. Solo se compilan funciones
seleccionadas y sus helpers; las constantes se evalúan con una lista blanca.
La prueba FFmpeg tarda unos 12 segundos: -re permite obtener ticks reproducibles
sin necesitar un vídeo grande o un codificador artificialmente lento.
"""
from __future__ import annotations

import ast
import asyncio
import copy
import json
import logging
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import time
import unittest
from collections import Counter
from unittest import mock


BOT_SOURCE = Path(os.environ.get(
    "BOT_SOURCE", str(Path(__file__).resolve().parents[1] / "bot.py")
))
OWNER_ID = 7935796405
NEW_ADMIN_ID = 8935843354
UNKNOWN_ID = 123456789


class JobSkipped(Exception):
    pass


class StubJob:
    def __init__(self, source: Path):
        self.item = {}
        self.user_id = UNKNOWN_ID
        self.chat_id = UNKNOWN_ID
        self.name = source.name
        self.size = source.stat().st_size
        self.calidad = 360
        self.paused = False
        self.skipped = False
        self.cancelled = False
        self.pause_evt = asyncio.Event()
        self.pause_evt.set()
        self.ffmpeg_proc = None
        self.stage = "comprimiendo"
        self.msg = None
        self.stats = {"pct": 0, "done": 0, "total": self.size,
                      "speed": 0, "eta": 0, "br": 0, "done_bytes": 0}


def _safe_constant(node, namespace):
    """Aceptar solo literales, colecciones y referencias constantes ya conocidas."""
    if isinstance(node, ast.Constant):
        return node.value
    if isinstance(node, ast.Name) and node.id in namespace:
        value = namespace[node.id]
        if isinstance(value, (str, int, float, bool, list, tuple, dict, set, frozenset, type(None))):
            return copy.deepcopy(value)
        raise ValueError("Referencia no constante")
    if isinstance(node, (ast.List, ast.Tuple, ast.Set)):
        values = [_safe_constant(element, namespace) for element in node.elts]
        return {ast.List: list, ast.Tuple: tuple, ast.Set: set}[type(node)](values)
    if isinstance(node, ast.Dict) and all(key is not None for key in node.keys):
        return {_safe_constant(key, namespace): _safe_constant(value, namespace)
                for key, value in zip(node.keys, node.values)}
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
        value = _safe_constant(node.operand, namespace)
        return value if isinstance(node.op, ast.UAdd) else -value
    if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Add, ast.BitOr)):
        left = _safe_constant(node.left, namespace)
        right = _safe_constant(node.right, namespace)
        return left + right if isinstance(node.op, ast.Add) else left | right
    if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
            and node.func.id in {"list", "tuple", "set", "frozenset"}
            and len(node.args) <= 1 and not node.keywords):
        constructor = {"list": list, "tuple": tuple, "set": set, "frozenset": frozenset}[node.func.id]
        return constructor(_safe_constant(node.args[0], namespace)) if node.args else constructor()
    raise ValueError("Expresión no incluida en la lista blanca")


def extract_bot_functions(names, stats_file):
    """Cargar raíces y helpers por AST sin imports, cliente o decoradores."""
    tree = ast.parse(BOT_SOURCE.read_text(encoding="utf-8"), filename=str(BOT_SOURCE))
    functions = {node.name: node for node in tree.body
                 if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))}
    namespace = {
        "asyncio": asyncio, "os": os, "time": time, "subprocess": subprocess,
        "json": json, "re": re, "math": math, "Path": Path,
        "log": logging.getLogger("bot_ast_test"), "Job": StubJob,
        "JobSkipped": JobSkipped, "STATS_FILE": Path(stats_file),
        "_stats": {"users": {}, "historial": [], "admins": [], "mantenimiento": False},
    }
    selected = set()
    pending = list(names)
    while pending:
        name = pending.pop()
        if name in selected or name in {"Job", "JobSkipped"}:
            continue
        if name not in functions:
            raise AssertionError(f"Falta función necesaria en bot.py: {name}")
        selected.add(name)
        # Los decoradores no se inspeccionan ni se ejecutan.
        body = ast.Module(body=functions[name].body, type_ignores=[])
        referenced = {node.id for node in ast.walk(body)
                      if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load)}
        pending.extend(referenced.intersection(functions).difference(selected))

    referenced = set()
    for name in selected:
        referenced.update(node.id for node in ast.walk(ast.Module(body=functions[name].body, type_ignores=[]))
                          if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load))
    assignments = {}
    for node in tree.body:
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name):
                    assignments[target.id] = node.value
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            assignments[node.target.id] = node.value

    def add_constant(name, visiting=None):
        if name in namespace or name in selected or name not in assignments:
            return
        visiting = set() if visiting is None else visiting
        if name in visiting:
            return
        visiting.add(name)
        value_node = assignments[name]
        if value_node is None:
            return
        for child in ast.walk(value_node):
            if isinstance(child, ast.Name) and isinstance(child.ctx, ast.Load):
                add_constant(child.id, visiting)
        try:
            namespace[name] = _safe_constant(value_node, namespace)
        except (ValueError, TypeError, KeyError):
            # No se ejecutan llamadas de configuración arbitrarias.
            pass

    for name in referenced:
        add_constant(name)
    body = []
    for name in selected:
        node = copy.deepcopy(functions[name])
        for child in ast.walk(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                child.decorator_list = []
                child.returns = None
            elif isinstance(child, ast.arg):
                child.annotation = None
        body.append(node)
    isolated = ast.fix_missing_locations(ast.Module(body=body, type_ignores=[]))
    exec(compile(isolated, str(BOT_SOURCE), "exec"), namespace)
    return namespace


class AdminTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="bot-admin-ast-")
        self.addCleanup(self.tmp.cleanup)
        self.stats_path = Path(self.tmp.name) / "stats.json"

    def load_permissions(self, persisted=None):
        if persisted is not None:
            self.stats_path.write_text(json.dumps(persisted), encoding="utf-8")
        namespace = extract_bot_functions({"es_admin", "_load_stats"}, self.stats_path)
        namespace["_stats"] = namespace["_load_stats"]()
        return namespace

    def test_owner_preserved(self):
        namespace = self.load_permissions()
        self.assertEqual(namespace["ADMIN_ID"], OWNER_ID)
        self.assertTrue(namespace["es_admin"](OWNER_ID))

    def test_new_admin_without_stats_file(self):
        namespace = self.load_permissions()
        self.assertTrue(namespace["es_admin"](NEW_ADMIN_ID),
                        "7935796405 debe ser admin también en una instalación nueva")

    def test_new_admin_with_existing_empty_admins(self):
        namespace = self.load_permissions({"users": {}, "historial": [], "admins": [], "mantenimiento": False})
        self.assertTrue(namespace["es_admin"](NEW_ADMIN_ID),
                        "setdefault por sí solo no migra stats.json con admins=[]")

    def test_existing_admin_and_user_data_preserved(self):
        existing_admin = 246802468
        namespace = self.load_permissions({"users": {"42": {"count": 7}}, "historial": [],
                                           "admins": [existing_admin], "mantenimiento": True})
        self.assertTrue(namespace["es_admin"](existing_admin))
        self.assertEqual(namespace["_stats"]["users"]["42"]["count"], 7)
        self.assertTrue(namespace["_stats"]["mantenimiento"])

    def test_unknown_denied(self):
        namespace = self.load_permissions()
        self.assertFalse(namespace["es_admin"](UNKNOWN_ID))
        self.assertFalse(namespace["es_admin"](None))
        self.assertFalse(namespace["es_admin"](0))

    def test_admin_union_deduplicates_and_accepts_numeric_ids(self):
        namespace = self.load_permissions({"users": {}, "historial": [],
                                           "admins": [OWNER_ID, NEW_ADMIN_ID, str(NEW_ADMIN_ID), 246802468]})
        admins = namespace["admin_ids"]()
        self.assertEqual(len(admins), len(set(admins)))
        self.assertIn(OWNER_ID, admins)
        self.assertIn(NEW_ADMIN_ID, admins)
        self.assertIn(246802468, admins)
        self.assertTrue(namespace["es_admin"](str(NEW_ADMIN_ID)))
        self.assertFalse(namespace["es_admin"]("no es un ID"))


class ProgressStream:
    """Registrar bloques leídos sin consumir stdout una segunda vez."""
    def __init__(self, stream):
        self.stream = stream
        self.blocks = []
        self.pending = {}

    async def readline(self):
        line = await self.stream.readline()
        key, sep, value = line.decode(errors="replace").strip().partition("=")
        if sep:
            self.pending[key] = value
            if key == "progress":
                self.blocks.append(dict(self.pending))
                self.pending.clear()
        return line

    def __aiter__(self):
        return self

    async def __anext__(self):
        line = await self.readline()
        if not line:
            raise StopAsyncIteration
        return line

    def __getattr__(self, name):
        return getattr(self.stream, name)


class CountedStream:
    def __init__(self, stream):
        self.stream = stream
        self.bytes_read = 0

    async def read(self, *args):
        chunk = await self.stream.read(*args)
        self.bytes_read += len(chunk)
        return chunk

    async def readline(self):
        line = await self.stream.readline()
        self.bytes_read += len(line)
        return line

    def __getattr__(self, name):
        return getattr(self.stream, name)


class RecordedProcess:
    def __init__(self, process):
        self.process = process
        self.stdout = ProgressStream(process.stdout) if process.stdout is not None else None
        self.stderr = CountedStream(process.stderr) if process.stderr is not None else None

    def __getattr__(self, name):
        return getattr(self.process, name)


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "Requiere FFmpeg y FFprobe locales")
class CompressionProgressTests(unittest.IsolatedAsyncioTestCase):
    async def test_real_ffmpeg_reports_intermediate_and_final_progress(self):
        with tempfile.TemporaryDirectory(prefix="bot-progress-ast-") as directory:
            root = Path(directory)
            source = root / "synthetic-input.mp4"
            output = root / "compressed.mp4"
            generation = subprocess.run([
                "ffmpeg", "-y", "-nostdin", "-hide_banner", "-loglevel", "error",
                "-f", "lavfi", "-i", "testsrc2=size=640x360:rate=30:duration=12",
                "-c:v", "libx264", "-preset", "ultrafast", "-crf", "18",
                "-threads", "2", "-pix_fmt", "yuv420p", str(source),
            ], capture_output=True, text=True, timeout=40)
            self.assertEqual(generation.returncode, 0, generation.stderr[-2000:])
            namespace = extract_bot_functions({"comprimir"}, root / "stats.json")
            # Un único intento a bitrate real, sin dependencia del tamaño del fixture.
            namespace["INTENTOS"] = {360: [(400, "ultrafast", 64, True)],
                                      480: [(400, "ultrafast", 64, True)]}
            namespace["validar_video"] = lambda path: True
            duration = namespace["duracion_video"](str(source))
            self.assertGreater(duration, 8)
            job = StubJob(source)
            updates = []
            processes = []
            calls = []
            real_create = asyncio.create_subprocess_exec

            async def launch(*args, **kwargs):
                calls.append((list(args), dict(kwargs)))
                limited = list(args)
                # Se ejecuta FFmpeg de verdad. Solo limitamos la lectura al tiempo real.
                if limited and limited[0] == "ffmpeg" and "-i" in limited:
                    limited.insert(limited.index("-i"), "-re")
                process = await real_create(*limited, **kwargs)
                recorded = RecordedProcess(process)
                processes.append(recorded)
                return recorded

            async def record_progress(current):
                count = len(processes[-1].stdout.blocks) if processes and processes[-1].stdout else 0
                updates.append({"stats": copy.deepcopy(current.stats), "block": count})

            namespace["_render_progress"] = record_progress
            try:
                with mock.patch.object(asyncio, "create_subprocess_exec", side_effect=launch):
                    result = await asyncio.wait_for(
                        namespace["comprimir"](job, str(source), str(output), 360, (640, 360)),
                        timeout=45,
                    )
            finally:
                for recorded in processes:
                    if recorded.returncode is None:
                        recorded.kill()
                        await recorded.wait()

            self.assertEqual(len(calls), 1, "El fixture debe ejecutar un solo intento")
            command, kwargs = calls[0]
            self.assertIn("-progress", command)
            self.assertEqual(command[command.index("-progress") + 1], "pipe:1")
            self.assertIn("-stats_period", command)
            self.assertEqual(float(command[command.index("-stats_period") + 1]), 1)
            self.assertIn("-nostats", command)
            self.assertEqual(kwargs.get("stdout"), asyncio.subprocess.PIPE)
            self.assertEqual(kwargs.get("stderr"), asyncio.subprocess.PIPE)
            self.assertTrue(output.is_file())
            self.assertGreater(output.stat().st_size, 0)
            self.assertEqual(result[0], output.stat().st_size)
            self.assertIsNone(job.ffmpeg_proc)
            self.assertTrue(updates, "Nunca se llamó _render_progress durante compresión")
            intermediate = [u for u in updates if 0 < u["stats"].get("pct", 0) < 100]
            self.assertTrue(intermediate, "Debe existir un progreso real entre 0 y 100")
            self.assertEqual(updates[-1]["stats"]["pct"], 100)
            self.assertEqual(job.stats["pct"], 100)
            self.assertEqual(job.stats["done_bytes"], output.stat().st_size,
                             "done_bytes final debe ser el tamaño real, no una estimación del input")
            self.assertEqual(updates[-1]["stats"]["done_bytes"], output.stat().st_size)
            self.assertEqual(updates[-1]["stats"]["eta"], 0)
            self.assertTrue(all(0 <= u["stats"]["pct"] <= 100 for u in updates))

            blocks = processes[0].stdout.blocks
            self.assertGreaterEqual(len(blocks), 2, "-re debe producir varios bloques FFmpeg")
            self.assertEqual(blocks[-1]["progress"], "end")
            renders_per_block = Counter(u["block"] for u in updates)
            for index, block in enumerate(blocks, start=1):
                if block["progress"] != "continue":
                    continue
                self.assertEqual(renders_per_block[index], 1,
                                 "Se debe renderizar una vez por bloque progress, no por cada clave")
            for update in intermediate:
                stats = update["stats"]
                self.assertTrue({"pct", "done_bytes", "br", "speed", "eta"}.issubset(stats))
                for key in ("pct", "done_bytes", "br", "speed", "eta"):
                    self.assertIsInstance(stats[key], (int, float), key)
                    self.assertTrue(math.isfinite(stats[key]), key)
                    self.assertGreaterEqual(stats[key], 0, key)
                self.assertGreater(update["block"], 0)
                block = blocks[update["block"] - 1]
                timestamp = block.get("out_time_us", block.get("out_time_ms"))
                self.assertIsNotNone(timestamp)
                expected_pct = min(99.9, max(0, int(timestamp) / 1_000_000 / duration * 100))
                self.assertAlmostEqual(stats["pct"], expected_pct, places=3,
                                       msg="out_time_us y out_time_ms están en microsegundos")
                self.assertEqual(stats["done_bytes"], int(block["total_size"]),
                                 "Los bytes intermedios deben proceder de total_size")


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "Requiere FFmpeg y FFprobe locales")
class CompressionFailureAndDrainTests(unittest.IsolatedAsyncioTestCase):
    def create_video(self, source):
        generated = subprocess.run([
            "ffmpeg", "-y", "-nostdin", "-hide_banner", "-loglevel", "error",
            "-f", "lavfi", "-i", "testsrc2=size=640x360:rate=30:duration=12",
            "-c:v", "libx264", "-preset", "ultrafast", "-crf", "18",
            "-threads", "2", "-pix_fmt", "yuv420p", str(source),
        ], capture_output=True, text=True, timeout=40)
        self.assertEqual(generated.returncode, 0, generated.stderr[-2000:])

    def namespace(self, root):
        namespace = extract_bot_functions({"comprimir"}, root / "stats.json")
        namespace["INTENTOS"] = {360: [(400, "ultrafast", 64, True)],
                                  480: [(400, "ultrafast", 64, True)]}
        namespace["validar_video"] = lambda path: True
        namespace["log"] = mock.Mock()
        return namespace

    async def test_real_ffmpeg_failure_never_reports_100(self):
        with tempfile.TemporaryDirectory(prefix="bot-failure-ast-") as directory:
            root = Path(directory)
            source = root / "invalid.mp4"
            source.write_bytes(b"Not a video: deterministic FFmpeg failure")
            namespace = self.namespace(root)
            job = StubJob(source)
            updates = []

            async def record(current):
                updates.append(copy.deepcopy(current.stats))

            namespace["_render_progress"] = record
            with self.assertRaisesRegex(RuntimeError, "ffmpeg falló"):
                await asyncio.wait_for(namespace["comprimir"](
                    job, str(source), str(root / "output.mp4"), 360, (640, 360)), timeout=15)
            self.assertTrue(updates)
            self.assertTrue(all(update["pct"] < 100 for update in updates))
            self.assertLess(job.stats["pct"], 100)
            self.assertIsNone(job.ffmpeg_proc)
            namespace["log"].error.assert_called()

    async def test_successful_process_failed_validation_never_reports_100(self):
        with tempfile.TemporaryDirectory(prefix="bot-validation-ast-") as directory:
            root = Path(directory)
            source = root / "input.mp4"
            self.create_video(source)
            namespace = self.namespace(root)
            namespace["validar_video"] = lambda path: False
            namespace["remux_seguro"] = mock.AsyncMock(return_value=False)
            job = StubJob(source)
            updates = []

            async def record(current):
                updates.append(copy.deepcopy(current.stats))

            namespace["_render_progress"] = record
            output = root / "output.mp4"
            with self.assertRaisesRegex(RuntimeError, "video válido"):
                await asyncio.wait_for(namespace["comprimir"](
                    job, str(source), str(output), 360, (640, 360)), timeout=20)
            self.assertTrue(output.is_file())
            self.assertGreater(output.stat().st_size, 0)
            self.assertTrue(any(update["pct"] > 0 for update in updates))
            self.assertTrue(all(update["pct"] < 100 for update in updates))
            self.assertLess(job.stats["pct"], 100)
            self.assertIsNone(job.ffmpeg_proc)
            namespace["remux_seguro"].assert_awaited_once()

    async def test_real_ffmpeg_large_stderr_is_drained_without_deadlock(self):
        with tempfile.TemporaryDirectory(prefix="bot-stderr-ast-") as directory:
            root = Path(directory)
            source = root / "input.mp4"
            output = root / "output.mp4"
            self.create_video(source)
            namespace = self.namespace(root)
            namespace["_render_progress"] = mock.AsyncMock()
            job = StubJob(source)
            processes = []
            real_create = asyncio.create_subprocess_exec

            async def launch(*args, **kwargs):
                command = list(args)
                # debug_ts produce cientos de KB reales, más que el buffer PIPE.
                command[1:1] = ["-loglevel", "debug", "-debug_ts"]
                process = await real_create(*command, **kwargs)
                recorded = RecordedProcess(process)
                processes.append(recorded)
                return recorded

            try:
                with mock.patch.object(asyncio, "create_subprocess_exec", side_effect=launch):
                    result = await asyncio.wait_for(namespace["comprimir"](
                        job, str(source), str(output), 360, (640, 360)), timeout=20)
            finally:
                for process in processes:
                    if process.returncode is None:
                        process.kill()
                        await process.wait()
            self.assertEqual(len(processes), 1)
            self.assertGreater(processes[0].stderr.bytes_read, 131072,
                               "Debe drenarse stderr realmente mayor que el buffer")
            self.assertEqual(result[0], output.stat().st_size)
            self.assertEqual(job.stats["pct"], 100)
            self.assertEqual(job.stats["done_bytes"], output.stat().st_size)
            self.assertIsNone(job.ffmpeg_proc)
            self.assertGreater(namespace["_render_progress"].await_count, 1)

    async def test_out_time_ms_fallback_uses_microseconds(self):
        with tempfile.TemporaryDirectory(prefix="bot-ms-fallback-ast-") as directory:
            root = Path(directory)
            source = root / "input.mp4"
            output = root / "output.mp4"
            source.write_bytes(b"x" * 5000)
            output.write_bytes(b"x" * 2048)
            namespace = self.namespace(root)
            namespace["duracion_video"] = lambda path: 12.0
            job = StubJob(source)
            updates = []

            async def record(current):
                updates.append(copy.deepcopy(current.stats))

            namespace["_render_progress"] = record
            stdout = asyncio.StreamReader()
            stdout.feed_data(b"out_time_ms=3000000\ntotal_size=1024\nprogress=continue\n"
                             b"out_time_ms=12000000\ntotal_size=2048\nprogress=end\n")
            stdout.feed_eof()
            stderr = asyncio.StreamReader()
            stderr.feed_eof()
            process = mock.Mock(stdout=stdout, stderr=stderr, returncode=0)
            process.wait = mock.AsyncMock(return_value=0)
            with mock.patch.object(asyncio, "create_subprocess_exec", new=mock.AsyncMock(return_value=process)):
                result = await namespace["comprimir"](job, str(source), str(output), 360, (640, 360))
            self.assertTrue(any(update["pct"] == 25 and update["done_bytes"] == 1024 for update in updates),
                            "3.000.000 out_time_ms equivale a 3 segundos, no 3.000 segundos")
            self.assertTrue(any(update["pct"] == 99.9 for update in updates),
                            "progress=end solo puede mostrar 99,9 % antes de validar")
            self.assertEqual(updates[-1]["pct"], 100)
            self.assertEqual(result[0], 2048)
            self.assertEqual(job.stats["done_bytes"], 2048)


if __name__ == "__main__":
    unittest.main(verbosity=2)
