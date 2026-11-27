"""Pruebas sin Telegram: extraen solo funciones de progreso mediante AST."""
import ast
import copy
import logging
from pathlib import Path
from types import SimpleNamespace
import unittest

BOT_SOURCE = Path(__file__).resolve().parents[1] / "bot.py"


class FakeMessage:
    def __init__(self):
        self.edits = []

    async def edit(self, text, **kwargs):
        self.edits.append((text, kwargs))


def load_renderer():
    tree = ast.parse(BOT_SOURCE.read_text(encoding="utf-8"))
    names = {"fmt_size", "fmt_dur", "_render_progress"}
    nodes = [copy.deepcopy(n) for n in tree.body
             if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name in names]
    namespace = {
        "Job": SimpleNamespace,
        "card": lambda title, lines: title + "\n" + "\n".join(lines),
        "barra": lambda pct: f"barra {pct:.1f}",
        "_botones_progreso": lambda paused: [["reanudar" if paused else "pausar", "cancelar"]],
        "CREATOR_TAG": "NIURCA",
        "log": logging.getLogger("test-progress"),
    }
    module = ast.fix_missing_locations(ast.Module(body=nodes, type_ignores=[]))
    exec(compile(module, str(BOT_SOURCE), "exec"), namespace)
    return namespace["_render_progress"]


def make_upload_callback(job, render, clock):
    tree = ast.parse(BOT_SOURCE.read_text(encoding="utf-8"))
    function = next(n for n in ast.walk(tree)
                    if isinstance(n, ast.AsyncFunctionDef) and n.name == "upload_progress")
    wrapper = ast.parse("""def make(job, _render_progress, time):
    upload_started = time.monotonic()
    last_upload_update = 0.0
    return upload_progress
""")
    wrapper.body[0].body.insert(2, copy.deepcopy(function))
    namespace = {}
    exec(compile(ast.fix_missing_locations(wrapper), "upload-callback", "exec"), namespace)
    return namespace["make"](job, render, clock)


class TransferProgressTests(unittest.IsolatedAsyncioTestCase):
    async def test_upload_callback_percent_throttle_and_completion(self):
        job = SimpleNamespace(stats={})
        updates = []

        async def render(current):
            updates.append(dict(current.stats))

        tick = [100.0]
        clock = SimpleNamespace(monotonic=lambda: tick[0])
        callback = make_upload_callback(job, render, clock)
        tick[0] = 101.0
        await callback(25, 100)
        self.assertEqual(job.stats["pct"], 25)
        tick[0] = 101.4
        await callback(40, 100)
        self.assertEqual(len(updates), 1)
        tick[0] = 102.0
        await callback(75, 100)
        self.assertEqual(job.stats["pct"], 75)
        tick[0] = 102.1
        await callback(100, 100)
        self.assertEqual(job.stats["pct"], 100)
        self.assertEqual(job.stats["eta"], 0)
        self.assertEqual(len(updates), 3)
        self.assertGreater(updates[0]["speed"], 0)

    async def test_upload_callback_handles_unknown_total(self):
        job = SimpleNamespace(stats={})

        async def render(current):
            pass

        clock = SimpleNamespace(monotonic=lambda: 100.0)
        callback = make_upload_callback(job, render, clock)
        await callback(0, 0)
        self.assertEqual(job.stats["pct"], 0)
        self.assertEqual(job.stats["eta"], 0)

    async def test_compression_menu_displays_real_output_and_percent(self):
        render = load_renderer()
        message = FakeMessage()
        job = SimpleNamespace(
            stage="comprimiendo", paused=False, name="video.mp4", calidad=480,
            size=2 * 1024 * 1024, msg=message,
            stats={"pct": 45.5, "done_bytes": 1024, "br": 800, "speed": 0.2,
                   "eta": 5, "processed": 4, "duration": 10, "attempt": 1, "attempts": 3},
        )
        await render(job)
        text, kwargs = message.edits[-1]
        self.assertIn("45.5%", text)
        self.assertIn("Salida: 1.0 KB", text)
        self.assertIn("Original: 2.0 MB", text)
        self.assertIn("Restante: 5s", text)
        self.assertEqual(kwargs["buttons"], [["pausar", "cancelar"]])

    async def test_upload_menu_displays_bytes_and_clears_pause_buttons(self):
        render = load_renderer()
        message = FakeMessage()
        job = SimpleNamespace(
            stage="enviando", paused=False, name="video.mp4", calidad=480, msg=message,
            stats={"pct": 50, "done": 1024, "total": 2048, "speed": 0.1, "eta": 1},
        )
        await render(job)
        text, kwargs = message.edits[-1]
        self.assertIn("50.0%", text)
        self.assertIn("1.0 KB / 2.0 KB", text)
        self.assertIsNone(kwargs["buttons"])


if __name__ == "__main__":
    unittest.main()
