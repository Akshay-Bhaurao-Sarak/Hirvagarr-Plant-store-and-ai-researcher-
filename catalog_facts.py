"""Normalize exact plant matches and render buyer answers without generating facts."""
import csv
import json
import re
from datetime import date
from decimal import Decimal, InvalidOperation

MISSING = "Not listed in catalog."
HEADINGS = ("Definition", "Buy & Harvest", "Care Specs", "Watch Out For")
SUPPLEMENT = ("scientific_name", "local_names", "growth_habit", "primary_use", "time_to_maturity",
              "time_to_bloom", "space_limit", "sunlight_hours", "category", "pot_or_ground", "pot_size", "max_height",
              "max_spread", "pack_size", "propagation", "years_to_first_harvest",
              "retail_price_range", "stock_status", "fruit_type", "taste", "uses",
              "climate", "sunlight", "soil", "soil_ph", "nutrients", "watering", "growth_limit")


def value(raw):
    if raw is None or str(raw).strip().casefold() in {"", "unknown", "n/a", "null", "no data available"}:
        return None
    return " ".join(str(raw).split())


def read_catalog(root):
    """Optional additions use exact canonical names. Never use fuzzy commodity matches."""
    details = root / "plant_details.json"
    extra = json.loads(details.read_text(encoding="utf8")) if details.exists() else {}
    prices = {}
    path = root / "market_prices.csv"
    if path.exists():
        with path.open(encoding="utf-8-sig", newline="") as stream:
            for row in csv.DictReader(stream):
                fields = ("plant", "region", "as_of", "unit", "source")
                if not all(value(row.get(k)) for k in fields):
                    continue
                try:
                    day = date.fromisoformat(row["as_of"])
                    amounts = {k: value(row.get(k)) for k in ("min_inr", "max_inr", "modal_inr")}
                    modal = Decimal(amounts["modal_inr"]) if amounts["modal_inr"] else None
                    if day > date.today() or (modal is not None and (not modal.is_finite() or modal < 0)):
                        continue
                    if amounts["min_inr"] or amounts["max_inr"]:
                        low, high = Decimal(amounts["min_inr"] or ""), Decimal(amounts["max_inr"] or "")
                        if not (low.is_finite() and high.is_finite() and 0 <= low <= high):
                            continue
                        if modal is not None and not low <= modal <= high:
                            continue
                    elif modal is None:
                        continue
                except (ValueError, InvalidOperation):
                    continue
                regions = prices.setdefault(row["plant"], {})
                previous = regions.get(row["region"])
                if not previous or previous["as_of"] < row["as_of"]:
                    regions[row["region"]] = {**amounts, **{key: row[key] for key in fields if key != "plant"}}
    return extra, prices


def normalize(catalog, name):
    rows = {}
    for i in catalog.by_name.get(name, ()):
        source, _, row = catalog.docs[i]
        if source in ("master", "shop seed", "profile", "bulk", "gardener_plant_guide", "crop_guide", "apple-varieties"):
            rows.setdefault(source, {}).update(row)
    master = rows.get("master", {})
    shop = rows.get("shop seed", {})
    care = rows.get("profile", {})
    bulk = rows.get("bulk", {})
    guide = {**bulk, **rows.get("crop_guide", {}), **rows.get("gardener_plant_guide", {})}
    apple = rows.get("apple-varieties", {})
    pot = value(shop.get("potSuitability"))
    fit = {"Yes": "Pot suitable", "Temporarily": "Temporary pot only", "No": "Unsuitable for pots"}.get(pot, pot)
    category = master.get("Category") or ("Apple cultivar" if apple else shop.get("category"))
    purpose = {"Fruit": "fruit", "Apple cultivar": "fruit", "Ornamental Plant": "ornamental display",
               "Vegetable": "culinary use"}.get(category)
    habit = shop.get("category") if shop.get("category") in {"Tree", "Shrub", "Vine", "Herb"} else None
    if not habit and category == "Shrub":
        habit = "Shrub"
    lifecycle = value(bulk.get("cycle"))
    habit = " ".join(filter(None, (lifecycle, habit))) or None
    aliases = dict.fromkeys(filter(None, (master.get("Local / base names"), guide.get("indian_name"))))
    fields = dict.fromkeys(SUPPLEMENT)
    fields.update(
        common_name=name, scientific_name=guide.get("scientific_name"), family=guide.get("family"),
        category=category, growth_habit=habit, primary_use=purpose,
        pot_or_ground=fit, height_reference=master.get("Height • reference"),
        uses=care.get("Uses") or care.get("Harvest"), fruit_type="Apple" if apple else None,
        climate=care.get("Temperature"), season=master.get("Growing season"),
        sunlight=care.get("Sunlight") or guide.get("sunlight"),
        soil=care.get("Soil") or guide.get("soil") or master.get("Suitable soil • reference"),
        soil_ph=master.get("Soil pH class • reference"), nutrients=care.get("Fertilizer"),
        watering=care.get("Weekly water") or care.get("Watering") or guide.get("watering"),
        seasonal_watering=master.get("Watering by season • estimates"), shop_watering=shop.get("watering"),
        pollination=care.get("Pollination"), region=master.get("Reported growing or wild regions"),
        local_names=" · ".join(aliases) or None,
        retail_price_inr=None, npk_estimate=bulk.get("recommended_npk"),
    )
    extra = catalog.details.get(name, {})
    for key in SUPPLEMENT:
        if value(extra.get(key)):
            fields[key] = value(extra[key])
    fields["watering_is_estimate"] = extra.get("watering_is_estimate") is True
    risks = [{"name": value(item["name"]), "early_sign": value(item.get("early_sign"))}
             for item in extra.get("risks", []) if value(item.get("name"))][:3]
    if "ph" in (care.get("Soil") or "").lower() and "soil_ph" not in extra:
        # The master pH class is separate from the narrower care profile range.
        fields["soil_ph"] = None
    fields["risks"] = risks or None
    fields["origin"] = apple.get("origin")
    fields["feeding_estimate"] = bulk.get("feeding_schedule")
    fields["market_prices"] = list(catalog.prices.get(name, {}).values()) or None
    fields["source"] = value(extra.get("source"))
    return fields


def sections(f, question=""):
    terms = set(re.findall(r"[a-z]+", question.casefold()))
    aliases = ", ".join(filter(None, (f["common_name"], f["local_names"])))
    identity = f'{f["scientific_name"]} ({aliases})' if f["scientific_name"] else aliases

    def lines(pairs):
        known, missing = [], []
        for label, fact in pairs:
            if value(fact):
                known.append(label + " — " + value(fact))
            else:
                missing.append(label)
        if missing:
            known.append(", ".join(missing) + " — " + MISSING)
        return "\n".join(known)

    definition = []
    if not f["scientific_name"]:
        definition.append(("Scientific name", None))
    if not f["local_names"] and terms & {"local", "hindi", "marathi", "indian"}:
        definition.append(("Local names", None))
    if f["growth_habit"] and f["primary_use"]:
        identity += " · " + f["growth_habit"] + " grown for " + f["primary_use"]
    else:
        definition.extend([("Growth habit", f["growth_habit"]), ("Primary use", f["primary_use"])])
    if terms & {"family", "taxonomy"}:
        definition.append(("Family", f["family"]))
    if "origin" in terms:
        definition.append(("Origin", f["origin"]))
    definition_text = (identity + "\n" + lines(definition)).strip()

    buy = [("Propagation", f["propagation"]), ("Pot or ground fit", f["pot_or_ground"])]
    if f["pot_size"]:
        buy.append(("Pot size", f["pot_size"]))
    if f["years_to_first_harvest"]:
        buy.append(("Years to first harvest", f["years_to_first_harvest"]))
    if f["time_to_bloom"]:
        buy.append(("Time to bloom", f["time_to_bloom"]))
    if f["time_to_maturity"]:
        buy.append(("Time to maturity", f["time_to_maturity"]))
    if not any(f[k] for k in ("time_to_maturity", "years_to_first_harvest", "time_to_bloom")):
        buy.append(("Time to harvest, bloom or maturity", None))
    for label, key in (("Size", "pack_size"), ("Stock", "stock_status"),
                       ("Fruit", "fruit_type"), ("Taste", "taste"), ("Use", "uses")):
        if f[key] or label.lower() in terms or key in ("pack_size", "stock_status"):
            buy.append((label, f[key]))
    prices = []
    for price in f["market_prices"] or []:
        amounts = []
        if price.get("min_inr") and price.get("max_inr"):
            amounts.append("₹{min_inr}–{max_inr}/{unit}".format(**price))
        if price.get("modal_inr"):
            amounts.append("modal ₹{modal_inr}/{unit}".format(**price))
        prices.append(", ".join(amounts) + " · {region} · {as_of} · {source}".format(**price))
    buy.append(("Market price", " / ".join(prices)))
    sun = f["sunlight"]
    if f["sunlight_hours"]:
        sun = " · ".join(filter(None, (sun, f["sunlight_hours"] + " hours/day")))
    care = [("Sunlight", sun), ("Climate", f["climate"] or f["season"]), ("Soil", f["soil"])]
    if f["nutrients"] or not f["npk_estimate"]:
        care.append(("Nutrients", f["nutrients"]))
    if terms & {"where", "regions", "region", "states", "state", "location"}:
        care.append(("Reported growing regions", f["region"]))
    if terms & {"feeding", "schedule", "fertilizer", "fertiliser"} and f["feeding_estimate"]:
        care.append(("Feeding estimate, unverified", f["feeding_estimate"]))
    if f["soil_ph"] or not re.search(r"\bpH\b", f["soil"] or "", re.I):
        care.append(("Soil pH", f["soil_ph"]))
    if f["npk_estimate"] or "npk" in terms:
        care.append(("NPK estimate, unverified", f["npk_estimate"]))
    if f["watering"] or not (f["seasonal_watering"] or f["shop_watering"]):
        label = "Watering estimate" if f["watering_is_estimate"] else "Watering"
        care.append((label, f["watering"]))
    if f["seasonal_watering"] and (not f["watering"] or terms & {"seasonal", "summer", "monsoon", "winter"}):
        care.append(("Seasonal watering estimate", f["seasonal_watering"].replace("\n", " · ")))
    if f["shop_watering"] and not f["watering"]:
        care.append(("Shop watering estimate", f["shop_watering"]))
    if any("watering estimate" in label.lower() and fact for label, fact in care):
        care.append(("Adjustment", "Check soil moisture before watering."))
    risks = [(r["name"] + " · early sign", r["early_sign"]) for r in f["risks"] or []]
    if not risks:
        risks.append(("Pests and diseases", None))
    if f["pollination"]:
        risks.append(("Pollination", f["pollination"]))
    if f["max_height"] or f["height_reference"]:
        risks.append(("Maximum height" if f["max_height"] else "Listed height",
                      f["max_height"] or f["height_reference"]))
    if f["max_spread"] or "spread" in terms:
        risks.append(("Maximum spread", f["max_spread"]))
    risks.append(("Growth or space limit", " · ".join(filter(None, (f["growth_limit"], f["space_limit"])))))
    retail = "Retail price — " + (f["retail_price_range"] or MISSING)
    return dict(zip(HEADINGS, (definition_text, retail + "\n" + lines(buy), lines(care), lines(risks))))


def format_answer(cards):
    return "\n\n".join(f"{heading}\n{text}" for card in cards for heading, text in card["overview"].items())
