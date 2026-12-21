"""Private, persistent conversation retrieval. Catalog data never enters the learner."""
from array import array
from recall_names import canonicalize
import heapq
import json
import math
import os
import re
import time
import urllib.request
from contextlib import closing

SCHEMA = """
CREATE TABLE IF NOT EXISTS cold_conversations (
 session_id TEXT NOT NULL, turn_no INTEGER NOT NULL, state_json TEXT NOT NULL,
 PRIMARY KEY(session_id, turn_no));
CREATE TABLE IF NOT EXISTS turn_index (
 session_id TEXT NOT NULL, turn_no INTEGER NOT NULL, subjects TEXT NOT NULL,
 encoder TEXT, vector BLOB, importance REAL NOT NULL, hits INTEGER NOT NULL DEFAULT 0,
 features TEXT, recalled INTEGER, feedback INTEGER, PRIMARY KEY(session_id, turn_no));
CREATE TABLE IF NOT EXISTS retrieval_models (
 session_id TEXT PRIMARY KEY, weights TEXT NOT NULL, updates INTEGER NOT NULL);
"""

# Bias, semantic similarity, recency, importance, reuse frequency.
BASE = (-3.5, 4.5, 0.65, 0.65, 0.4)


def predict(weights, features):
    return 1 / (1 + math.exp(-sum(w*x for w, x in zip(weights, features))))


def train(db, owner, features, label):
    """Online logistic regression with shrinkage toward the initial ranking."""
    weights, count = model(db, owner)
    error = label - predict(weights, features)
    learned = [round(max(-7, min(7, w + 0.25 * error * x - 0.01 * (w-b))), 7)
               for w, x, b in zip(weights, features, BASE)]
    db.execute("INSERT OR REPLACE INTO retrieval_models VALUES (?,?,?)",
               (owner, json.dumps(learned), count+1))


def model(db, owner):
    row = db.execute("SELECT weights, updates FROM retrieval_models WHERE session_id=?", (owner,)).fetchone()
    return (json.loads(row[0]), row[1]) if row else (BASE, 0)


def normalize(vector):
    length = math.sqrt(sum(x*x for x in vector))
    if not length or not math.isfinite(length):
        raise ValueError("Invalid embedding")
    return array("f", (x/length for x in vector))


class LocalEncoder:
    """Only send text to local Ollama. A failed encoder must not block text search."""
    def __init__(self):
        self.name = os.getenv("HIRVAGAAR_EMBED_MODEL", "all-minilm")
        self.use_catalog = self.name == "hirvagaar-minilm:v1-catalog"
        self.retry_after = 0

    def __call__(self, texts):
        if not self.name or time.monotonic() < self.retry_after:
            return []
        try:
            if self.use_catalog:
                texts = [canonicalize(t) for t in texts]
            payload = {"model": self.name, "input": texts, "keep_alive": "30m"}
            request = urllib.request.Request("http://127.0.0.1:11434/api/embed",
                data=json.dumps(payload).encode(), headers={"Content-Type": "application/json"})
            with urllib.request.urlopen(request, timeout=4) as response:
                vectors = json.load(response)["embeddings"]
            if len(vectors) != len(texts):
                raise ValueError("Incomplete embeddings")
            return [normalize(v) for v in vectors]
        except (OSError, KeyError, TypeError, ValueError):
            self.retry_after = time.monotonic() + 30
            return []


def priority(question):
    score = 0.15
    if re.search(r"\b(remember|important|always|allergy|avoid|never|my|prefer)\b", question, re.I):
        score += 0.45
    if re.search(r"\b(disease|pest|yellowing|wilt\w*|rot|drought|flood|balcony|terrace)\b", question, re.I):
        score += 0.3
    return min(1, score)


def allocation(avg_size, question):
    # Keep a larger raw window for short turns. Large answers promote earlier.
    hot = max(3, min(10, int(5400 / max(1, avg_size))))
    complex_query = len(question.split()) > 10 or bool(re.search(
        r"\b(compare|earlier|previous|before|remember|again|used to|last time)\b", question, re.I))
    return {"hot": hot, "warm": max(8, 24-hot), "recent": min(hot, 5 if complex_query else 2),
            "recall": 4 if complex_query else 2, "chars": 3600 if complex_query else 1600}


class ConversationMemory:
    """Mixin uses the same SQLite connection settings as the botanical store."""

    def _limits(self, db, owner, question):
        avg = db.execute("""SELECT avg(size) FROM (
            SELECT length(question)+length(answer) AS size FROM hot_turns
            WHERE session_id=? ORDER BY turn_no DESC LIMIT 8)""", (owner,)).fetchone()[0]
        return allocation(avg or 900, question)

    def _backfill(self, owner, query):
        # Batch a bounded number of legacy or offline turns outside write transactions.
        if not query or not self.encoder:
            return None
        with closing(self._connect()) as db:
            missing = db.execute("""SELECT t.turn_no,t.q FROM (
                SELECT turn_no,question q FROM hot_turns WHERE session_id=?
                UNION ALL SELECT turn_no,json_extract(state_json,'$.question_summary') FROM warm_states WHERE session_id=?
                UNION ALL SELECT turn_no,json_extract(state_json,'$.question_summary') FROM cold_conversations WHERE session_id=?
                ) t LEFT JOIN turn_index i ON i.session_id=? AND i.turn_no=t.turn_no
                WHERE i.vector IS NULL OR i.encoder!=? ORDER BY t.turn_no DESC LIMIT 8""",
                (owner, owner, owner, owner, self.encoder.name)).fetchall()
        vectors = self.encoder([query] + [row[1] or " " for row in missing])
        if not vectors:
            return None
        if missing:
            with closing(self._connect()) as db, db:
                for (turn, text), vector in zip(missing, vectors[1:]):
                    db.execute("""INSERT INTO turn_index(session_id,turn_no,subjects,encoder,vector,importance)
                        VALUES(?,?,'[]',?,?,?) ON CONFLICT(session_id,turn_no) DO UPDATE SET
                        encoder=excluded.encoder,vector=excluded.vector""",
                        (owner, turn, self.encoder.name, vector.tobytes(), priority(text or "")))
        return vectors[0]

    def session_context(self, session_id, question=""):
        vector = self._backfill(session_id, question)
        with closing(self._connect()) as db:
            db.execute("BEGIN")
            limits = self._limits(db, session_id, question)
            hot = [dict(row) for row in db.execute("""SELECT h.turn_no,h.question,h.answer,i.subjects
                FROM hot_turns h LEFT JOIN turn_index i USING(session_id,turn_no)
                WHERE h.session_id=? ORDER BY h.turn_no DESC LIMIT ?""", (session_id, limits["hot"]))]
            for row in hot:
                row["subjects"] = json.loads(row["subjects"] or "[]")
            hot.reverse()
            latest = hot[-1]["turn_no"] if hot else 0
            warm = [json.loads(row[0]) for row in db.execute("""SELECT state_json FROM warm_states
                WHERE session_id=? ORDER BY turn_no DESC LIMIT ?""", (session_id, limits["warm"]))]
            warm.reverse()
            weights, updates = model(db, session_id)
            best = []
            if vector is not None:
                for row in db.execute("""SELECT turn_no,vector,importance,hits,subjects FROM turn_index
                    WHERE session_id=? AND encoder=? AND vector IS NOT NULL""", (session_id, self.encoder.name)):
                    candidate = array("f", row["vector"])
                    if len(vector) != len(candidate):
                        continue
                    similarity = sum(x*y for x,y in zip(vector, candidate))
                    if similarity < 0.32:
                        continue
                    features = [1, similarity, 1/(1+max(0,latest-row["turn_no"])/6),
                                row["importance"], min(1, row["hits"]/5)]
                    score = predict(weights, features)
                    item = (score, row["turn_no"], features, row["subjects"])
                    if len(best) < limits["recall"]:
                        heapq.heappush(best, item)
                    else:
                        heapq.heappushpop(best, item)
            recalled = []
            for score, turn, features, names in sorted(best, reverse=True)[:limits["recall"]]:
                state = db.execute("""SELECT 'hot',question FROM hot_turns WHERE session_id=? AND turn_no=?
                    UNION ALL SELECT 'warm',json_extract(state_json,'$.question_summary') FROM warm_states
                    WHERE session_id=? AND turn_no=?
                    UNION ALL SELECT 'cold',json_extract(state_json,'$.question_summary') FROM cold_conversations
                    WHERE session_id=? AND turn_no=?""", (session_id, turn)*3).fetchone()
                if state:
                    recalled.append({"turn":turn, "tier":state[0], "question":state[1][:240],
                                     "subjects":json.loads(names), "score":score, "features":features})
        return {"hot_recent_turns":hot, "warm_compressed_states":warm, "matches":recalled,
                "limits":limits, "vector":vector, "updates":updates}

    def _compress(self, db, owner, limits):
        old = db.execute("""SELECT turn_no,question,answer FROM hot_turns WHERE session_id=?
            ORDER BY turn_no DESC LIMIT -1 OFFSET ?""", (owner, limits["hot"])).fetchall()
        for turn, q, a in old:
            tokens = self._tokens(q)
            state = {"turn":turn, "species_or_topic":[t for t in tokens if t not in self.STOP][:8],
                     "stress_or_condition":[t for t in tokens if t in {"yellowing","wilting","drought","pest","disease","stress","dry","flood"}],
                     "prior_action":[t for t in tokens if t in {"water","watered","prune","pruned","plant","treated","inspect","inspected"}],
                     "question_summary":q[:240], "answer_summary":a[:240]}
            db.execute("INSERT INTO warm_states VALUES (?,?,?)", (owner,turn,json.dumps(state,ensure_ascii=False)))
            db.execute("DELETE FROM hot_turns WHERE session_id=? AND turn_no=?", (owner,turn))
        # Low-value turns leave active memory first; retain the searchable summary.
        overflow = db.execute("""SELECT w.turn_no,w.state_json FROM warm_states w
            LEFT JOIN turn_index i USING(session_id,turn_no) WHERE w.session_id=?
            ORDER BY coalesce(i.importance,0.15)+min(0.4,coalesce(i.hits,0)*0.08)+0.025*w.turn_no DESC,
            w.turn_no DESC LIMIT -1 OFFSET ?""", (owner,limits["warm"])).fetchall()
        for turn, state in overflow:
            db.execute("INSERT INTO cold_conversations VALUES (?,?,?)", (owner,turn,state))
            db.execute("DELETE FROM warm_states WHERE session_id=? AND turn_no=?", (owner,turn))

    def save_turn(self, session_id, question, answer, *, subjects=(), context=None, used=None):
        context = context or {}
        vector = context.get("vector")
        with closing(self._connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            turn = db.execute("""SELECT coalesce(max(n),0)+1 FROM (
                SELECT max(turn_no) n FROM hot_turns WHERE session_id=?
                UNION ALL SELECT max(turn_no) FROM warm_states WHERE session_id=?
                UNION ALL SELECT max(turn_no) FROM cold_conversations WHERE session_id=?)""",(session_id,)*3).fetchone()[0]
            db.execute("INSERT INTO hot_turns VALUES (?,?,?,?)", (session_id,turn,question,answer))
            db.execute("""INSERT INTO turn_index
                (session_id,turn_no,subjects,encoder,vector,importance,features,recalled)
                VALUES (?,?,?,?,?,?,?,?)""", (session_id,turn,json.dumps(list(subjects)),
                self.encoder.name if vector is not None else None, vector.tobytes() if vector is not None else None,
                priority(question), json.dumps(used["features"]) if used else None, used["turn"] if used else None))
            if used:
                db.execute("UPDATE turn_index SET hits=hits+1 WHERE session_id=? AND turn_no=?",
                           (session_id,used["turn"]))
            elif subjects and context.get("explicit"):
                # An independently named plant supplies a label without training on generated answers.
                for match in context.get("matches", []):
                    if match["subjects"] and match["features"][1] >= 0.55:
                        train(db,session_id,match["features"],int(bool(set(subjects) & set(match["subjects"]))))
            self._compress(db,session_id,self._limits(db,session_id,question))
        return turn

    def feedback(self, owner, turn, helpful):
        with closing(self._connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("""SELECT features,recalled FROM turn_index
                WHERE session_id=? AND turn_no=? AND feedback IS NULL AND recalled IS NOT NULL""",
                (owner,turn)).fetchone()
            if not row:
                return False
            train(db,owner,json.loads(row[0]),int(helpful))
            db.execute("UPDATE turn_index SET feedback=? WHERE session_id=? AND turn_no=?", (int(helpful),owner,turn))
            db.execute("""UPDATE turn_index SET importance=max(0,min(1,importance+?))
                          WHERE session_id=? AND turn_no=?""", (0.3 if helpful else -0.35,owner,row[1]))
        return True
