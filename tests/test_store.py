import sys, asyncio, json, tempfile, threading, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core.store import Store


class StoreTests(unittest.TestCase):
    def test_roundtrip_and_atomic_write(self):
        with tempfile.TemporaryDirectory() as d:
            s = Store(Path(d))
            s.data("x", {})["a"] = 1
            s.save("x")
            asyncio.run(s.flush())
            self.assertEqual(json.loads((Path(d) / "x.json").read_text())["a"], 1)
            self.assertFalse(list(Path(d).glob("*.tmp")))
            self.assertEqual(Store(Path(d)).data("x")["a"], 1)

    def test_corrupt_file_is_moved_aside_not_lost(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "x.json").write_text("{not json")
            s = Store(Path(d))
            self.assertEqual(s.data("x", {"fresh": True}), {"fresh": True})
            self.assertEqual(len(list(Path(d).glob("x.corrupt-*.json"))), 1)

    def test_background_flush_starts_and_close_flushes(self):
        async def run(d):
            s = Store(Path(d))
            await s.start(interval=0.05)
            task = s._task
            await s.start(interval=0.05)
            self.assertIs(s._task, task)
            s.data("y", {})["k"] = "v"
            s.save("y")
            await asyncio.sleep(0.2)
            self.assertEqual(json.loads((Path(d) / "y.json").read_text())["k"], "v")
            s.data("y")["k"] = "w"
            s.save("y")
            await s.close()
            self.assertTrue(task.done())
            self.assertEqual(json.loads((Path(d) / "y.json").read_text())["k"], "w")
        with tempfile.TemporaryDirectory() as d:
            asyncio.run(run(d))

    def test_close_waits_for_in_progress_write(self):
        async def run(d):
            s = Store(Path(d))
            started = threading.Event()
            release = threading.Event()
            original_write = s._write

            def blocked_write(name, payload):
                started.set()
                if not release.wait(2):
                    raise TimeoutError("test write was not released")
                original_write(name, payload)

            s._write = blocked_write
            await s.start(interval=0.01)
            s.data("y", {})["k"] = "v"
            s.save("y")
            self.assertTrue(await asyncio.to_thread(started.wait, 2))
            closing = asyncio.create_task(s.close())
            try:
                await asyncio.sleep(0.01)
                self.assertFalse(closing.done())
            finally:
                release.set()
            await closing
            self.assertEqual(json.loads((Path(d) / "y.json").read_text())["k"], "v")

        with tempfile.TemporaryDirectory() as d:
            asyncio.run(run(d))

    def test_serialization_failure_keeps_data_dirty(self):
        with tempfile.TemporaryDirectory() as d:
            s = Store(Path(d))
            s.data("bad", {})["unsupported"] = object()
            s.save("bad")

            with self.assertRaises(TypeError):
                s.flush_sync()
            self.assertIn("bad", s._dirty)

            with self.assertRaises(TypeError):
                asyncio.run(s.flush())
            self.assertIn("bad", s._dirty)


if __name__ == "__main__":
    unittest.main()
