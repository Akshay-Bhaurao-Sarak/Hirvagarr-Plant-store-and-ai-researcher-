"""Read local plant sources once, joining copies by ID and guides by exact alias."""
import csv
import json
import re
import sqlite3
import subprocess
import zipfile
from collections import defaultdict, Counter
from contextlib import closing
from xml.etree import ElementTree as ET

from plant_cards import ALIASES, words
from catalog_facts import normalize, read_catalog
from import_workbook import NS, cell_value


def workbook(path):
    with zipfile.ZipFile(path) as archive:
        shared = ["".join(i.itertext()) for i in ET.fromstring(archive.read("xl/sharedStrings.xml"))]
        for n in range(1, 8):
            rows = ET.fromstring(archive.read(f"xl/worksheets/sheet{n}.xml")).findall(".//m:row", NS)
            def cells(row):
                return {c.get("r").rstrip("0123456789"): cell_value(c, shared)
                        for c in row.findall("m:c", NS)}
            header = cells(rows[1 if n == 1 else 0])
            for row in rows[2 if n == 1 else 1:]:
                yield n, {header[k]: v for k, v in cells(row).items() if header.get(k)}


def clean(row):
    return {k: (", ".join(map(str, v)) if isinstance(v, list) else str(v).strip())
            for k, v in row.items() if v is not None and str(v).strip() and
            str(v).strip().lower() not in {"unknown", "no data available", "n/a", "none"}
            and k not in {"image_url", "Fruit photo", "Plant photo", "Profile link"}}


# Library asset IDs sometimes describe the photo rather than the plant.
MEDIA_SUBJECTS = {
    "appleTree": "apple", "apple-tree-full": "apple", "orchard": "apple",
    "akaneTree": "akane apple", "boskoopTree": "belle de boskoop apple",
    "carrotTree": "carrot", "tomatoTree": "tomato", "caneTree": "sugarcane",
    "cane": "sugarcane", "tea": "tea plant", "whole-mango": "mango",
    "whole-pomegranate": "pomegranate", "golden-on-tree": "golden delicious apple",
    "orange-tree": "orange", "feijoa-sellowiana": "pineapple guava",
    "candied-fruit": "candied apple flowering crab", "candied-tree": "candied apple flowering crab",
}


class Catalog(dict):
    def __init__(self, aliases, root, enriched=None):
        super().__init__(aliases)
        self.docs = []
        self.profile_images = defaultdict(list)
        self.external_images = defaultdict(list)
        self.profile_sources = defaultdict(list)
        urls = defaultdict(set)
        guide_images = []
        self.by_name = defaultdict(list)
        self.postings = defaultdict(set)
        self.counts = Counter()
        master, bulk, guides, extras = {}, {}, [], []
        book = root / "Ultimate plant data.xlsx"
        if book.exists():
            for sheet, row in workbook(book):
                if sheet == 1:
                    master[row["Record ID"]] = clean(row)
                else:
                    extras.append((sheet, row))
        for file in [root / "ultimate_plant_data.csv", root / "ultimate_plant_data_wikimedia.csv",
                     enriched or root / "ultimate_plant_data_enriched.csv", root / "plants_bulk_dataset.csv",
                     root / "plants_enriched_dataset.csv", root / "crop_guide.csv", root / "gardener_plant_guide.csv"]:
            if not file.exists():
                continue
            with file.open(encoding="utf-8-sig", newline="") as stream:
                for row in csv.DictReader(stream):
                    if "Record ID" in row:
                        master.setdefault(row["Record ID"], {}).update(clean(row))
                    elif "id" in row:
                        key = (row["source"], row["id"])
                        bulk.setdefault(key, {}).update(clean(row))
                        urls[key].add(row.get("image_url"))
                    else:
                        guides.append((file.stem, clean(row)))
                        if row.get("image_url"):
                            guide_images.append((row["common_name"], row["image_url"], file.stem))
        db = root / "plants_bulk_dataset.sqlite3"
        if db.exists():
            with closing(sqlite3.connect(db.as_uri() + "?mode=ro", uri=True)) as conn:
                conn.row_factory = sqlite3.Row
                for row in conn.execute("SELECT * FROM plants"):
                    key = (row["source"], str(row["id"]))
                    bulk.setdefault(key, {}).update(clean(dict(row)))
                    urls[key].add(row["image_url"])
        for row in master.values():
            name = row["Name of Plant"]
            self.setdefault(tuple(words(name)), name)
            local = re.sub(r"\([^)]*\)|(?:Hindi|Marathi):", "", row.get("Local / base names", ""))
            for alias in re.split(r"[|/,;]", local):
                if len(alias.strip()) >= 3:
                    self.setdefault(tuple(words(alias)), name)
            self.add("master", name, row)
        # The color adjective in Bird of Paradise is not a citrus alias.
        self[("orange",)] = "Orange"
        for source, row in guides + [("bulk", r) for r in bulk.values()]:
            common = row.get("common_name") or row.get("scientific_name")
            if not common:
                continue
            aliases = [common, row.get("scientific_name", ""), *re.split(r"[/()]", row.get("indian_name", ""))]
            if source == "gardener_plant_guide":
                for alias in aliases[2:]:
                    existing = self.get(tuple(words(alias)))
                    if existing:
                        self[tuple(words(common))] = existing
                        break
            name = self.resolve(common)
            for alias in aliases:
                if len(alias.strip()) >= 2:
                    self.setdefault(tuple(words(alias)), name)
            self.add(source, name, row)
        for common, url, source in guide_images:
            if url.startswith("https://") and "?" not in url:
                self.external_images[self.resolve(common)].append({"src": url, "author": source})
        for key, links in urls.items():
            row = bulk[key]
            name = self.resolve(row.get("common_name") or row.get("scientific_name"))
            for url in links:
                # Never send signed storage credentials to browsers.
                if url and url.startswith("https://") and "?" not in url:
                    self.external_images[name].append({"src": url, "author": key[0]})
        for sheet, row in extras:
            source = ["", "", "guide", "tomato trial", "research", "measurements", "references", "photos"][sheet]
            name = {3: "Tomato", 4: row.get("Scope", "").split(" •")[0], 7: row.get("Record")}.get(sheet)
            self.add(source, name, clean(row))
        for file in ("apple-varieties", "plant-media"):
            path = root / "utils" / (file + ".json")
            if path.exists():
                for slug, facts in json.loads(path.read_text()).items():
                    label = slug.replace("-", " ")
                    subject = label + " apple" if file == "apple-varieties" else MEDIA_SUBJECTS.get(slug, label)
                    name = self.resolve(subject)
                    self.setdefault(tuple(words(label)), name)
                    if file == "plant-media":
                        facts["src"] = f"/images/library/{slug}.jpg"
                    self.add(file, name, facts)
        if (root / "init/data.js").exists():
            script = """const {plants}=require('./init/data'), profile=require('./utils/plant-profile');
            const rows=JSON.parse(require('fs').readFileSync(0,'utf8'));
            for(const p of plants) rows.push({common_name:p.name});
            rows.push({common_name:"pineapple guava"}, {common_name:"Apple"});
            console.log(JSON.stringify([plants,rows.map(r=>[r.common_name,profile(r)])]))"""
            rows = list(bulk.values()) + [r for _, r in guides]
            plants, profiles = json.loads(subprocess.check_output(
                ["node", "-e", script], cwd=root, input=json.dumps(rows), text=True))
            for row in plants:
                self.add("shop seed", self.resolve(row["name"]), clean(row))
            for common, profile in profiles:
                if not common:
                    continue
                target = self.resolve(common)
                facts = profile["facts"]
                if profile.get("note"):
                    facts["Note"] = profile["note"]
                if profile.get("sources"):
                    self.profile_sources[target].append(profile["sources"])
                self.profile_images[target].extend(profile["photos"])
                if facts and not any(self.docs[i][0] == "profile" and self.docs[i][2] == facts
                                     for i in self.by_name[target]):
                    self.add("profile", target, facts)
        for common, aliases in ALIASES.items():
            name = self.resolve(aliases[0])
            if name in self.by_name:
                for alias in (*aliases, common):
                    self[tuple(words(alias))] = name

        # Generic plant parts can also occur in local names (e.g. Flower for cauliflower).
        for term in ("flower", "seed", "root", "plant", "leaf", "tree"):
            self.pop((term,), None)

        self.details, self.prices = read_catalog(root)
        self.records = {name: normalize(self, name) for name in self.by_name}

    def resolve(self, label):
        key = tuple(words(label))
        base = key[:-1] if key[-1:] in [("plant",), ("tree",)] else key
        return self.setdefault(key, self.get(base, label))

    def add(self, source, name, row):
        i = len(self.docs)
        self.docs.append((source, name, row))
        self.counts[source] += 1
        if name:
            self.by_name[name].append(i)
        for term in set(words(f"{source} {name} {row}".replace("_", " "))):
            self.postings[term].add(i)

    def search(self, question, names):
        terms = set(words(question)) - set("what is the of in a for and to how do my its should i are about plant plants best which please tell me can you grow growing it them they".split())
        scores = Counter()
        for term in terms:
            ids = self.postings.get(term, ())
            for i in ids:
                scores[i] += 1 + 30 / (30 + len(ids))
        groups = [self.by_name[n] for n in names] if names else [list(scores)]
        results = []
        media = terms & {"photo","image","license","licence","credit","attribution","creator","media"}
        for group in groups:
            counts = Counter()
            for i in sorted(group, key=lambda i: -scores[i]):
                source, name, row = self.docs[i]
                if source in {"guide","measurements","references"} and not terms & {"guide","measurements","references","workbook","source","protocol"}:
                    continue
                if source in {"photos","plant-media"} and not media:
                    continue
                if source in {"tomato trial","research"} and not terms & {"trial","stage","study","drought","research","seedling","experiment","phenotype","i1","i2","i3","i4"}:
                    continue
                if counts[source] >= (3 if source == "tomato trial" or not names else 1):
                    continue
                fields = {k: str(v)[:300] for k,v in row.items() if media or not k.startswith("wikimedia")}
                if source == "shop seed":
                    fields.pop("price", None)
                    fields.pop("edible", None)
                results.append(dict(source=source, plant=name, facts=fields))
                counts[source] += 1
                if sum(counts.values()) >= (6 if names else 8):
                    break
        return results
