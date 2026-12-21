from io import BytesIO
from unittest.mock import patch
import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from conversation_memory import LocalEncoder, allocation, normalize
from memory_store import HierarchicalMemory
from plant_context import subjects


class Encoder:
    name = "fixture-v1"

    def __call__(self, texts):
        return [normalize([1, 0] if "dry" in t or "drought" in t else [0, 1]) for t in texts]


class ConversationTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "memory.db"
        self.memory = self.reopen()

    def reopen(self):
        return HierarchicalMemory(self.path, self.path.with_suffix(".csv"), encoder=Encoder())

    def save(self, question, name):
        context = self.memory.session_context("a", question)
        self.memory.save_turn("a", question, "reply", subjects=[name], context=context)

    def test_migration_recall_and_feedback_isolation(self):
        self.save("Tomato drought", "Tomato")
        for _ in range(52):
            self.save("Rose flowers", "Rose")
        m = self.reopen()
        query = "Which plant had dry leaves earlier?"
        ctx = m.session_context("a", query)
        self.assertEqual(ctx["matches"][0]["tier"], "cold")
        self.assertEqual(subjects(query, [], type("Index", (dict,), {"by_name": {"Tomato": []}})(), ctx), ["Tomato"])
        turn = m.save_turn("a", query, "answer", subjects=["Tomato"], context=ctx, used=ctx["used"])
        self.assertFalse(m.feedback("b", turn, True))
        self.assertTrue(m.feedback("a", turn, True))
        self.assertFalse(m.feedback("a", turn, False))
        self.assertEqual(self.reopen().session_context("a")["updates"], 1)
        self.assertFalse(m.session_context("b", query)["matches"])
        self.assertEqual(m.session_context("b")["updates"], 0)
        with sqlite3.connect(self.path) as db:
            turns = [n for table in ("hot_turns","warm_states","cold_conversations")
                     for n, in db.execute("SELECT turn_no FROM " + table)]
            self.assertEqual(sorted(turns), list(range(1,55)))

    def test_important_turn_outlasts_newer_low_value_turns(self):
        self.save("Remember my terrace plant", "Mango")
        for _ in range(26):
            self.save("Rose flowers", "Rose")
        ctx = self.memory.session_context("a")
        warm = [s["turn"] for s in ctx["warm_compressed_states"]]
        self.assertIn(1, warm)
        self.assertNotIn(2, warm)
        self.assertGreater(allocation(100, "")["hot"], allocation(3000, "")["hot"])
        self.assertGreater(allocation(100, "compare")["chars"], allocation(100, "")["chars"])

    @patch("conversation_memory.urllib.request.urlopen")
    def test_encoder_cooldown_and_recovery(self, request):
        encoder = LocalEncoder()
        encoder.name = "test"
        self.memory.encoder = encoder
        request.side_effect = TimeoutError()
        ctx = self.memory.session_context("a", "Tomato drought")
        self.assertIsNone(ctx["vector"])
        self.memory.save_turn("a", "Tomato drought", "answer", subjects=["Tomato"], context=ctx)
        self.assertIsNone(self.memory.session_context("a", "dry")["vector"])
        request.assert_called_once()
        encoder.retry_after = 0
        request.side_effect = None
        request.return_value = BytesIO(b'{"embeddings":[[1,0],[1,0]]}')
        self.assertEqual(self.memory.session_context("a", "dry")["matches"][0]["turn"], 1)

    def test_legacy_and_encoder_outage(self):
        with sqlite3.connect(self.path) as db:
            db.execute("INSERT INTO hot_turns VALUES ('a',1,'dry leaves','old answer')")
        self.memory.encoder = None
        self.assertEqual(self.memory.session_context("a", "dry")["hot_recent_turns"][0]["turn_no"], 1)
        self.assertEqual(self.reopen().session_context("a", "drought")["matches"][0]["turn"], 1)

    def test_implicit_updates_change_score(self):
        self.save("Tomato drought", "Tomato")
        ctx = self.memory.session_context("a", "Tomato dry leaves")
        ctx["explicit"] = True
        self.memory.save_turn("a","Tomato dry leaves","ok",subjects=["Tomato"],context=ctx)
        updated = self.reopen().session_context("a", "dry")
        self.assertEqual(updated["updates"], 1)
        self.assertGreater(updated["matches"][0]["score"], ctx["matches"][0]["score"])

    def test_concurrent_writers(self):
        with ThreadPoolExecutor(max_workers=4) as pool:
            numbers = list(pool.map(lambda i: self.memory.save_turn("a", str(i), "answer"), range(32)))
        self.assertEqual(sorted(numbers), list(range(1,33)))
