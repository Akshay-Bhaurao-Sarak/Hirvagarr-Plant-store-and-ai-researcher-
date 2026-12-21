"""Local Hirvagaar AI API worker, used by the AI Plant Search page."""
import json
import hmac
import os
import re
import tempfile
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from plant_context import SYSTEM, build_index, prepare, subjects
from plant_cards import build_card, words
from catalog_facts import HEADINGS, MISSING, format_answer
from memory_store import HierarchicalMemory
from conversation_memory import LocalEncoder

ROOT = Path(__file__).parent
DATA_DIR = Path(os.environ.get("HIRVAGAAR_DATA_DIR", ROOT)).expanduser().resolve()
ENRICHED_DATA = Path(os.environ.get("HIRVAGAAR_ENRICHED_DATA", DATA_DIR / "ultimate_plant_data_enriched.csv")).expanduser().resolve()
MEMORY_DB = Path(os.environ.get("HIRVAGAAR_MEMORY_DB", ROOT / "memory_tiers.sqlite3")).expanduser().resolve()
MODEL = os.environ.get("OLLAMA_MODEL", "qwen3:8b")
TTS_MODEL = os.environ.get("TTS_MODEL", "mlx-community/Kokoro-82M-bf16")
TTS_VOICE = os.environ.get("TTS_VOICE", "af_heart")
TTS_SPEED = float(os.environ.get("TTS_SPEED", "0.94"))
PLANT_INDEX = build_index(DATA_DIR / "ultimate_plant_data.csv", ENRICHED_DATA)
WORKER_KEY = os.environ.get("HIRVAGAAR_WORKER_KEY", "")
MEMORY = HierarchicalMemory(MEMORY_DB, DATA_DIR / "ultimate_plant_data.csv", ENRICHED_DATA,
                            encoder=LocalEncoder())


def answer(question, session_id):
    context = MEMORY.session_context(session_id, question)
    prompt, plant_card, count, hot, warm, sources, additional = prepare(
        question, context, MEMORY, PLANT_INDEX)
    body = None
    if not plant_card and count:
        # Let the model select matching records, never write unverified values.
        candidates = list(dict.fromkeys(row["plant"] for row in PLANT_INDEX.search(question, [])
                                        if row["plant"] in PLANT_INDEX.records))
        if candidates:
            schema = {"type": "object", "properties": {"plants": {"type": "array", "maxItems": 3,
                      "items": {"type": "integer", "enum": list(range(len(candidates)))}}}, "required": ["plants"]}
            selector = ("The application renders the four sections. Your only task is to select up to three "
                        "plant indices supported by the records for the latest question. Return an empty "
                        "array for insufficient evidence, an unknown plant, or an ambiguous request.")
            options = json.dumps(dict(enumerate(candidates)), ensure_ascii=False)
            payload = {"model": MODEL, "system": SYSTEM + "\n" + selector,
                       "prompt": "Candidate indices: " + options + "\n" + prompt,
                       "format": schema, "stream": False, "think": False, "keep_alive": "30m",
                       "options": {"temperature": 0, "num_predict": 64}}
            request = urllib.request.Request(
                "http://127.0.0.1:11434/api/generate",
                data=json.dumps(payload).encode(),
                headers={"content-type": "application/json"}, method="POST")
            with urllib.request.urlopen(request, timeout=90) as response:
                body = json.loads(response.read())
            selected = json.loads(body["response"]).get("plants", [])
            valid = (i for i in selected if type(i) is int and 0 <= i < len(candidates))
            cards = [build_card(PLANT_INDEX, candidates[i], question) for i in dict.fromkeys(valid)][:3]
            if cards:
                plant_card, additional = cards[0], cards[1:]
    if plant_card:
        model_answer = format_answer([plant_card, *additional])
    else:
        empty = dict.fromkeys(HEADINGS, MISSING)
        empty[HEADINGS[0]] = "No confirmed match. Please give the plant or variety name."
        model_answer = format_answer([{"overview": empty}])
    used = context.get("used")
    selected_names = [card["name"] for card in [plant_card, *additional] if card]
    turn_no = MEMORY.save_turn(session_id, question, model_answer, subjects=selected_names,
                               context=context, used=used)
    return {
        "answer": model_answer,
        "plant_card": plant_card,
        "additional_cards": additional,
        "memory": {"turn": turn_no, "hot_turns_in_context": hot, "warm_states_in_context": warm,
                   "cold_records_retrieved": count, "recall_tier": used["tier"] if used else None,
                   "semantic": context["vector"] is not None, "model_updates": context["updates"],
                   "limits": context["limits"]},
        "trace": {
            "sources": sources,
            "command": "python3 server.py",
            "mode": "catalog" if body is None else "catalog-selection",
            "model": None if body is None else MODEL,
            "endpoint": None if body is None else "http://127.0.0.1:11434/api/generate",
            "request": None if body is None else {"model": MODEL, "stream": False, "temperature": 0, "think": False, "records_found": count},
            "prompt": prompt,
            "ollama_response": body,
        },
    }


def synthesize(text):
    """Generate speech with the installed local Kokoro voice model."""
    from mlx_audio.tts.generate import generate_audio

    with tempfile.TemporaryDirectory(prefix="research-ai-tts-") as folder:
        prefix = str(Path(folder) / "reply")
        generate_audio(text=text[:5000], model=TTS_MODEL, voice=TTS_VOICE, speed=TTS_SPEED, file_prefix=prefix)
        files = sorted(Path(folder).glob("reply_*.wav"))
        if not files:
            raise FileNotFoundError("Kokoro did not create a WAV file")
        return files[0].read_bytes()


class Handler(BaseHTTPRequestHandler):
    def send_json(self, status, value):
        payload = json.dumps(value, ensure_ascii=False).encode()
        self.send_response(status); self.send_header("content-type", "application/json; charset=utf-8"); self.send_header("cache-control", "no-store"); self.end_headers(); self.wfile.write(payload)

    def send_audio(self, payload):
        self.send_response(200); self.send_header("content-type", "audio/wav"); self.send_header("content-length", str(len(payload))); self.send_header("cache-control", "no-store"); self.end_headers(); self.wfile.write(payload)

    def do_GET(self):
        if self.path == "/health":
            return self.send_json(200, {"service": "hirvagaar-ai", "status": "ok", "model": MODEL})
        return self.send_json(404, {"error": "Use the Hirvagaar AI Plant Search page."})

    def do_POST(self):
        if WORKER_KEY and not hmac.compare_digest(self.headers.get("x-worker-key", ""), WORKER_KEY):
            return self.send_json(403, {"error": "Private worker."})
        if self.headers.get("Origin"):
            return self.send_json(403, {"error": "Use the shop API."})
        if self.path == "/api/plant":
            try:
                length = int(self.headers.get("content-length", "0")); body = json.loads(self.rfile.read(length))
                name = str(body.get("name", "")).strip()[:200]
                if not name: return self.send_json(400, {"error": "Provide a plant name."})
                canonical = PLANT_INDEX.get(tuple(words(name)))
                record = build_card(PLANT_INDEX, canonical) if canonical else MEMORY.find_plant(name)
                if not record: return self.send_json(404, {"error": "Plant not found."})
                return self.send_json(200, {
                    **record,
                    "image_url": record.get("wikimedia_thumb_url"),
                    "original_image_url": record.get("wikimedia_original_url"),
                    "credit": record.get("wikimedia_credit"), "license": record.get("wikimedia_license"),
                    "source_url": record.get("wikimedia_page_url"), "entity_kind": record.get("entity_kind"),
                    "is_fruiting": record.get("is_fruiting"), "category": record.get("category"),
                    "group": record.get("group_name"),
                    "description": record.get("description"), "soil": record.get("soil"),
                    "qwen_soil_estimate": record.get("qwen_suitable_soil"),
                    "qwen_growing_season": record.get("qwen_growing_season"),
                    "qwen_height_estimate": record.get("qwen_height_estimate"),
                    "qwen_soil_ph_class": record.get("qwen_soil_ph_class"),
                    "watering": record.get("watering"), "region": record.get("region"),
                    "inferred_fields": record.get("inferred_fields"),
                })
            except Exception as error:
                return self.send_json(400, {"error": "Invalid plant lookup request.", "detail": str(error)})
        if self.path == "/api/tts":
            try:
                length = int(self.headers.get("content-length", "0")); body = json.loads(self.rfile.read(length)); text = str(body.get("text", "")).strip()[:5000]
                if not text: return self.send_json(400, {"error": "No text to speak."})
                return self.send_audio(synthesize(text))
            except Exception as error:
                return self.send_json(503, {"error": "The local Kokoro voice is unavailable.", "detail": str(error)})
        if self.path not in ("/api/chat", "/api/cards", "/api/memory/feedback"): return self.send_json(404, {"error": "Not found"})
        try:
            length = int(self.headers.get("content-length", "0"))
            body = json.loads(self.rfile.read(length))
            session_id = str(body.get("session_id", "default"))
            if not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", session_id):
                return self.send_json(400, {"error": "Invalid session identifier."})
            if session_id.startswith(("account_", "guest_")) and not WORKER_KEY:
                return self.send_json(403, {"error": "Account memory requires the authenticated proxy."})
            if self.path == "/api/memory/feedback":
                turn, helpful = body.get("turn"), body.get("helpful")
                if type(turn) is not int or not 0 < turn < 2**63 or type(helpful) is not bool:
                    return self.send_json(400, {"error": "Invalid feedback."})
                saved = MEMORY.feedback(session_id, turn, helpful)
                return self.send_json(200 if saved else 409, {"saved": saved})
            question = str(body.get("question", "")).strip()[:2000]
            if not question:
                return self.send_json(400, {"error": "Ask a question first."})
            if self.path == "/api/cards":
                context = MEMORY.session_context(session_id, question)
                hot = context["hot_recent_turns"][-context["limits"]["recent"]:]
                cards = [build_card(PLANT_INDEX, n, question) for n in subjects(question, hot, PLANT_INDEX, context)]
                return self.send_json(200, {"plant_card": cards[0] if cards else None, "additional_cards": cards[1:]})
            self.send_json(200, answer(question, session_id))
        except Exception as error:
            self.send_json(503, {"error": "The local Ollama model is unavailable.", "detail": str(error)})


if __name__ == "__main__":
    host = os.environ.get("HIRVAGAAR_AI_HOST", "127.0.0.1")
    port = int(os.environ.get("HIRVAGAAR_AI_PORT", "8080"))
    print(f"Hirvagaar AI listening on {host}:{port} (data: {DATA_DIR})")
    ThreadingHTTPServer((host, port), Handler).serve_forever()
