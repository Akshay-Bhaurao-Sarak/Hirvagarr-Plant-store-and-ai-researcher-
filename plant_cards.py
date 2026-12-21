"""Build plant cards independently of the model's evidence budget."""
import re
from urllib.parse import quote
from catalog_facts import normalize, sections as overview_sections


def words(text):
    return re.findall(r"[\w\u0900-\u097f]+", text.casefold())


# Alternate common names for botanical lookups.
ALIASES = {
    "aloevera": ("aloe vera",), "sweet potatoes": ("sweet potato",),
    "waterapple": ("water apple",), "longbeans": ("yardlong bean", "long beans"),
    "corn": ("sweet corn", "maize"), "ginger": ("fresh ginger",),
    "paddy": ("rice",), "soybeans": ("soybean",),
    "peper chili": ("green chilli", "chili pepper"),
    "curcuma": ("turmeric rhizome", "turmeric"),
    "cantaloupe": ("muskmelon",), "orange": ("Orange",),
}

MASTER = {
    "Record ID": "record_id", "Description • supplied notes": "description",
    "Watering by season • estimates": "watering", "Suitable soil • reference": "soil",
    "Growing season": "growing_season", "Height • reference": "height",
    "Soil pH class • reference": "soil_ph_class",
    "Reported growing or wild regions": "region", "Category": "category",
    "Group • as supplied": "group_name", "Local / base names": "local_names",
    "qwen_entity_kind": "entity_kind", "qwen_is_fruiting": "is_fruiting",
    "qwen_inferred_fields": "inferred_fields",
}
SOURCES = {"bulk": "Plant database", "crop_guide": "Crop guide",
           "gardener_plant_guide": "Gardener guide", "profile": "Care profile",
           "apple-varieties": "Apple variety", "shop seed": "Shop catalog",
           "photos": "Workbook photographs", "plant-media": "Image credits",
           "research": "Research notes", "tomato trial": "Tomato trial"}


def build_card(catalog, name, question=""):
    record = catalog.records.get(name) or normalize(catalog, name)
    card = {"name": name, "catalog": record, "overview": overview_sections(record, question)}
    images = []
    commons = []
    sections = {}

    for i in catalog.by_name[name]:
        source, _, row = catalog.docs[i]
        if source == "master":
            for key, value in row.items():
                if key in MASTER or key.startswith(("wikimedia_", "qwen_")):
                    card.setdefault(MASTER.get(key, key), value)
        elif source == "photos" and row.get("Commons filename"):
            filename = quote(row["Commons filename"].replace(" ", "_"), safe="")
            commons.append({"src": f"https://commons.wikimedia.org/wiki/Special:FilePath/{filename}?width=640",
                            "source": f"https://commons.wikimedia.org/wiki/File:{filename}",
                            "license": row.get("Licence"), "author": row.get("Creator • metadata")})
        elif source == "shop seed" and row.get("image"):
            images.append({"src": row["image"], "author": "Shop catalog"})
        elif source == "plant-media":
            images.append({"src": row["src"], "author": row.get("author"),
                           "license": row.get("license"), "source": row.get("source")})
        if source not in SOURCES:
            continue
        facts = {}
        for key, value in row.items():
            if key in {"image", "src"} or (source == "shop seed" and key == "price"):
                continue
            label = key.replace("_", " ")
            if key == "potSuitability":
                label = "Pot suitability"
            if key == "group":
                label = "Pollination group"
            if key == "id":
                label = "Record ID"
            if key == "recommended_npk":
                label = "Recommended NPK"
            if key == "gbif_key":
                label = "GBIF key"
            if key == "edible":
                label = "Edible (catalog flag)"
            if isinstance(value, list):
                value = ", ".join(map(str, value))
            if value is None:
                continue
            facts[label[:1].upper() + label[1:]] = str(value)
        if facts:
            sections.setdefault(SOURCES[source], []).append(facts)
    if catalog.profile_sources.get(name):
        sections["Care references"] = catalog.profile_sources[name]
    if card.get("wikimedia_file"):
        sections["Wikimedia Commons"] = [{k[10:].replace("_", " ").capitalize(): v
                                           for k, v in card.items() if k.startswith("wikimedia_")}]
    card["sections"] = sections
    gallery = (catalog.profile_images.get(name, [])
               + images + commons + catalog.external_images.get(name, []))
    card["images"] = list({photo["src"]: photo for photo in gallery}.values())
    return card
