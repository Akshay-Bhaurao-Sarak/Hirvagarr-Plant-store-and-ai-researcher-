"""Persistent Hot/Warm/Cold memory for the local botanical assistant."""
import csv
import re
import sqlite3
from contextlib import closing
from pathlib import Path

from conversation_memory import ConversationMemory, SCHEMA


class HierarchicalMemory(ConversationMemory):
    STOP = {"about", "after", "again", "also", "and", "are", "can", "could", "for", "from", "give", "have", "help", "how", "into", "its", "make", "more", "please", "that", "the", "their", "them", "there", "this", "with", "what", "when", "where", "which", "who", "will", "would", "your"}

    def __init__(self, db_path, csv_path, enriched_path=None, *, encoder=None):
        self.encoder = encoder
        self.db_path = Path(db_path)
        self.csv_path = Path(csv_path)
        self.enriched_path = Path(enriched_path) if enriched_path else self.csv_path.with_name("ultimate_plant_data_enriched.csv")
        self._initialize()

    def _connect(self):
        db = sqlite3.connect(self.db_path, timeout=30)
        db.row_factory = sqlite3.Row
        return db

    def _initialize(self):
        with closing(self._connect()) as db, db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS hot_turns (
                    session_id TEXT NOT NULL, turn_no INTEGER NOT NULL,
                    question TEXT NOT NULL, answer TEXT NOT NULL,
                    PRIMARY KEY(session_id, turn_no));
                CREATE TABLE IF NOT EXISTS warm_states (
                    session_id TEXT NOT NULL, turn_no INTEGER NOT NULL,
                    state_json TEXT NOT NULL, PRIMARY KEY(session_id, turn_no));
                CREATE TABLE IF NOT EXISTS cold_records (
                    record_id TEXT PRIMARY KEY, name TEXT, category TEXT,
                    soil TEXT, region TEXT, watering TEXT, description TEXT,
                    search_text TEXT, group_name TEXT);
                CREATE TABLE IF NOT EXISTS cold_terms (
                    term TEXT NOT NULL, record_id TEXT NOT NULL,
                    PRIMARY KEY(term, record_id));
                CREATE INDEX IF NOT EXISTS cold_terms_by_record ON cold_terms(record_id);
                CREATE INDEX IF NOT EXISTS cold_category ON cold_records(category);
                CREATE TABLE IF NOT EXISTS plant_enrichment (
                    record_id TEXT PRIMARY KEY,
                    wikimedia_file TEXT, wikimedia_thumb_url TEXT,
                    wikimedia_original_url TEXT, wikimedia_page_url TEXT,
                    wikimedia_credit TEXT, wikimedia_license TEXT,
                    entity_kind TEXT, is_fruiting TEXT,
                    qwen_suitable_soil TEXT, qwen_growing_season TEXT,
                    qwen_height_estimate TEXT, qwen_soil_ph_class TEXT,
                    inferred_fields TEXT
                );
                CREATE INDEX IF NOT EXISTS cold_name ON cold_records(name);
            """)
            db.executescript(SCHEMA)
            columns = {row[1] for row in db.execute("PRAGMA table_info(cold_records)")}
            if "group_name" not in columns:
                db.execute("ALTER TABLE cold_records ADD COLUMN group_name TEXT")
            db.execute("CREATE INDEX IF NOT EXISTS cold_group ON cold_records(group_name)")
            if self.csv_path.exists():
                self._load_cold(db)
            if self.enriched_path.exists():
                self._load_enrichment(db, self.enriched_path)

    @staticmethod
    def _tokens(text):
        return re.findall(r"[\w'-]+", str(text).casefold())

    def _load_cold(self, db):
        db.execute("CREATE TEMP TABLE IF NOT EXISTS current_cold_ids (record_id TEXT PRIMARY KEY)")
        db.execute("DELETE FROM current_cold_ids")
        with self.csv_path.open(encoding="utf-8-sig", newline="") as stream:
            for row in csv.DictReader(stream):
                fields = {
                    "record_id": row.get("Record ID", ""),
                    "name": row.get("Name of Plant", ""),
                    "category": row.get("Category", ""),
                    "soil": row.get("Suitable soil • reference", ""),
                    "region": row.get("Reported growing or wild regions", ""),
                    "watering": row.get("Watering by season • estimates", ""),
                    "description": row.get("Description • supplied notes", ""),
                    "group_name": row.get("Group • as supplied", ""),
                }
                if not fields["record_id"]:
                    continue
                full_text = " ".join(str(v) for v in fields.values())
                db.execute("""INSERT INTO cold_records
                    (record_id,name,category,soil,region,watering,description,search_text,group_name)
                    VALUES (?,?,?,?,?,?,?,?,?)
                    ON CONFLICT(record_id) DO UPDATE SET
                    name=excluded.name, category=excluded.category, soil=excluded.soil,
                    region=excluded.region, watering=excluded.watering,
                    description=excluded.description, search_text=excluded.search_text,
                    group_name=excluded.group_name""", (
                    fields["record_id"], fields["name"], fields["category"], fields["soil"],
                    fields["region"], fields["watering"], fields["description"], full_text,
                    fields["group_name"]))
                db.execute("INSERT OR IGNORE INTO current_cold_ids VALUES (?)", (fields["record_id"],))
                db.execute("DELETE FROM cold_terms WHERE record_id=?", (fields["record_id"],))
                terms = {t for t in self._tokens(full_text) if len(t) > 2 and t not in self.STOP}
                db.executemany("INSERT OR IGNORE INTO cold_terms VALUES (?,?)",
                               ((term, fields["record_id"]) for term in terms))
        db.execute("DELETE FROM cold_terms WHERE record_id NOT IN (SELECT record_id FROM current_cold_ids)")
        db.execute("DELETE FROM plant_enrichment WHERE record_id NOT IN (SELECT record_id FROM current_cold_ids)")
        db.execute("DELETE FROM cold_records WHERE record_id NOT IN (SELECT record_id FROM current_cold_ids)")

    @staticmethod
    def _load_enrichment(db, path):
        """Refresh supplemental media/model fields without replacing source facts."""
        with path.open(encoding="utf-8-sig", newline="") as stream:
            for row in csv.DictReader(stream):
                record_id = (row.get("Record ID") or "").strip()
                if not record_id:
                    continue
                db.execute("""INSERT INTO plant_enrichment
                    (record_id,wikimedia_file,wikimedia_thumb_url,wikimedia_original_url,
                     wikimedia_page_url,wikimedia_credit,wikimedia_license,entity_kind,
                     is_fruiting,qwen_suitable_soil,qwen_growing_season,
                     qwen_height_estimate,qwen_soil_ph_class,inferred_fields)
                    VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                    ON CONFLICT(record_id) DO UPDATE SET
                     wikimedia_file=excluded.wikimedia_file,
                     wikimedia_thumb_url=excluded.wikimedia_thumb_url,
                     wikimedia_original_url=excluded.wikimedia_original_url,
                     wikimedia_page_url=excluded.wikimedia_page_url,
                     wikimedia_credit=excluded.wikimedia_credit,
                     wikimedia_license=excluded.wikimedia_license,
                     entity_kind=excluded.entity_kind,is_fruiting=excluded.is_fruiting,
                     qwen_suitable_soil=excluded.qwen_suitable_soil,
                     qwen_growing_season=excluded.qwen_growing_season,
                     qwen_height_estimate=excluded.qwen_height_estimate,
                     qwen_soil_ph_class=excluded.qwen_soil_ph_class,
                     inferred_fields=excluded.inferred_fields""", (
                    record_id, row.get("wikimedia_file"), row.get("wikimedia_thumb_url"),
                    row.get("wikimedia_original_url"), row.get("wikimedia_page_url"),
                    row.get("wikimedia_credit"), row.get("wikimedia_license"),
                    row.get("qwen_entity_kind"), row.get("qwen_is_fruiting"),
                    row.get("qwen_suitable_soil"), row.get("qwen_growing_season"),
                    row.get("qwen_height_estimate"), row.get("qwen_soil_ph_class"),
                    row.get("qwen_inferred_fields")))

    def retrieve_cold(self, query, limit=12):
        terms = list(dict.fromkeys(t for t in self._tokens(query) if len(t) > 2 and t not in self.STOP))
        if not terms:
            return []
        with closing(self._connect()) as db, db:
            marks = ",".join("?" for _ in terms)
            rows = db.execute(f"""
                SELECT r.*, count(*) AS score,
                    e.wikimedia_file,e.wikimedia_thumb_url,e.wikimedia_original_url,
                    e.wikimedia_page_url,e.wikimedia_credit,e.wikimedia_license,
                    e.entity_kind,e.is_fruiting,e.qwen_suitable_soil,
                    e.qwen_growing_season,e.qwen_height_estimate,e.qwen_soil_ph_class,
                    e.inferred_fields
                FROM cold_terms t
                JOIN cold_records r ON r.record_id=t.record_id
                LEFT JOIN plant_enrichment e ON e.record_id=r.record_id
                WHERE t.term IN ({marks})
                GROUP BY r.record_id ORDER BY score DESC, r.name LIMIT ?
            """, (*terms, limit)).fetchall()
        keys = ("name", "category", "group_name", "soil", "region", "watering", "description", "record_id",
                "wikimedia_file", "wikimedia_thumb_url", "wikimedia_original_url",
                "wikimedia_page_url", "wikimedia_credit", "wikimedia_license",
                "entity_kind", "is_fruiting", "qwen_suitable_soil", "qwen_growing_season",
                "qwen_height_estimate", "qwen_soil_ph_class", "inferred_fields")
        return [{k: row[k] for k in keys} for row in rows]

    def find_plant(self, name):
        """Resolve a full record name or one of its slash-separated common names."""
        name = str(name or "").strip()
        if not name:
            return None
        with closing(self._connect()) as db, db:
            exact = db.execute("""SELECT r.*,e.* FROM cold_records r
                LEFT JOIN plant_enrichment e ON e.record_id=r.record_id
                WHERE lower(r.name)=lower(?) ORDER BY r.record_id LIMIT 1""", (name,)).fetchone()
            if exact:
                return dict(exact)
            rows = db.execute("""SELECT r.*,e.* FROM cold_records r
                LEFT JOIN plant_enrichment e ON e.record_id=r.record_id
                ORDER BY r.record_id""").fetchall()
        query = self._normalize_plant_name(name)
        for row in rows:
            aliases = re.split(r"[/&(),;]+|\bor\b", row["name"] or "", flags=re.I)
            if any(self._normalize_plant_name(alias) == query for alias in aliases):
                return dict(row)
        return None

    @staticmethod
    def _normalize_plant_name(value):
        value = re.sub(r"\b(?:wild|tree|plant|scrub|rainforest|ornamental|herbal)\b", " ", str(value).casefold())
        return " ".join(re.findall(r"[a-z0-9]+", value))
