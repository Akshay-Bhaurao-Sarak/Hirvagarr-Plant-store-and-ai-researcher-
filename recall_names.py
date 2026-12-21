"""Catalog name variants used for training and local conversation lookup."""
import csv
import re
from pathlib import Path
from collections import defaultdict
from functools import lru_cache

# Common words and fragments of slash-separated cultivar descriptions.
IGNORE = {"unknown", "no data available", "none", "global", "india",
          "black", "white", "purple", "date", "solo", "cape", "bet", "char", "peru"}
ROOT = Path(__file__).resolve().parent


def clean(text):
    return " ".join(text.casefold().strip("* ").split())


def variants(strip_labels=False):
    with (ROOT/"ultimate_plant_data.csv").open(encoding="utf-8-sig") as f:
        for row in list(csv.reader(f))[1:]:
            name = row[1].split("(")[0].strip()
            local = re.sub(r"\([^)]*\)", "", row[12])
            if strip_labels:
                local = "|".join(section.split(":")[-1] for section in local.split("|"))
            aliases = [s.split(":")[-1].strip() for s in re.split(r"[,|;/]", local)]
            yield name, aliases + [s.strip() for s in name.split("/")]
    with (ROOT/"plants_enriched_dataset.csv").open(encoding="utf-8-sig") as f:
        for row in csv.DictReader(f):
            yield row["common_name"].strip("* "), [row["scientific_name"]]


def extra_pairs(original):
    blocked = {clean(s) for pair in original[:220] for field in pair for s in field.split("/")}
    used = {clean(a) for a,n in original}
    fresh, extra = [], []
    rows = list(variants())
    for name, aliases in rows:
        if any(clean(s) in blocked for s in [name,*name.split("/"),*aliases]):
            continue
        for alias in aliases:
            if len(alias)<3 or clean(alias) in used | {"unknown","no data available",clean(name)}:
                continue
            if not name or clean(name) in blocked:
                continue
            used.add(clean(alias))
            if (len(fresh)<100 and len(aliases)==1 and clean(name) not in used):
                fresh.append((alias,name))
                blocked.update([clean(name),clean(alias)])
            else:
                extra.append((alias,name))
            break
    trained = {clean(s) for pair in original[220:]+extra for s in pair}
    return extra, [pair for pair in fresh if not any(clean(s) in trained for s in pair)]


@lru_cache(maxsize=1)
def lookup():
    targets = defaultdict(set)
    try:
        for name, aliases in variants(strip_labels=True):
            for alias in [name, *aliases]:
                key = clean(alias)
                if len(key) >= 3 and key not in IGNORE:
                    targets[key].add(name)
    except OSError:
        return {}
    by_first = defaultdict(list)
    for key in sorted(targets, key=len, reverse=True):
        first = re.match(r"\w+", key)
        if first:
            names = targets[key]
            by_first[first.group()].append((key, next(iter(names)) if len(names)==1 else None))
    return by_first


def canonicalize(text):
    """Resolve whole names for embeddings only. Leave ambiguous names untouched."""
    index = lookup()
    parts, end = [], 0
    for match in re.finditer(r"\w+", text):
        start = match.start()
        if start < end:
            continue
        for key, name in index.get(match.group().casefold(), ()):
            stop = start + len(key)
            if text[start:stop].casefold() != key or (stop < len(text) and text[stop].isalnum()):
                continue
            parts.extend([text[end:start], name or text[start:stop]])
            end = stop
            break
    return "".join(parts) + text[end:]
