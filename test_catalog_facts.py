import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from catalog_facts import HEADINGS, SUPPLEMENT, MISSING, normalize, read_catalog, sections
from plant_cards import build_card
from plant_context import build_index, prepare


class CatalogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.index = build_index(Path(__file__).with_name("ultimate_plant_data.csv"))

    def test_every_record_has_the_same_fields_and_sections(self):
        for name, row in self.index.records.items():
            self.assertTrue(set(SUPPLEMENT).issubset(row), name)
            self.assertEqual(tuple(sections(row)), HEADINGS)
            self.assertIsNone(row["retail_price_inr"])

    def test_example_is_not_used_as_a_source(self):
        card = build_card(self.index, "Orange")
        self.assertIsNone(card["catalog"]["propagation"])
        self.assertIsNone(card["catalog"]["risks"])
        self.assertIn("Market price — " + MISSING, card["overview"]["Buy & Harvest"])
        self.assertIn(MISSING, card["overview"]["Watch Out For"])
        self.assertIn("2–3 times per week", card["overview"]["Care Specs"])

    def test_variety_isolation_and_relevant_followup(self):
        session = {"hot_recent_turns": [{"question": "Mango sapling", "answer": "Fake ₹200"}],
                   "warm_compressed_states": []}
        _, card, *_ = prepare("Where is it grown?", session, None, self.index)
        self.assertIn("Maharashtra", card["overview"]["Care Specs"])
        self.assertNotIn("₹200", str(card))
        self.assertIn("8 hours", sections(self.index.records["Apple"])["Care Specs"])
        self.assertNotIn("Akane", str(sections(self.index.records["Apple"])))
        self.assertNotIn("Alkaline", sections(self.index.records["Apple"])["Care Specs"])

    def test_dated_market_data_and_risks(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "market_prices.csv").write_text(
                "plant,region,as_of,unit,min_inr,max_inr,source\n"
                "Fixture,East,2020-01-01,kg,5,6,test\n"
                "Fixture,East,2020-02-01,kg,10,12,test\n"
                "Fixture,,2020-03-01,kg,99,99,test\n"
                "Fixture,East,9999-01-01,kg,99,99,test\n"
                "Fixture,West,2020-01-01,kg,15,10,test\n")
            (root / "plant_details.json").write_text(json.dumps({"Fixture": {
                "propagation": "Grafted", "years_to_first_harvest": "3–5", "risks": [
                    {"name": "Example", "early_sign": "Spots"}, {"name": "Other"}]}}))
            details, prices = read_catalog(root)
            catalog = SimpleNamespace(details=details, prices=prices, docs=[], by_name={})
            overview = sections(normalize(catalog, "Fixture"))
            self.assertIn("₹10–12/kg · East · 2020-02-01", overview["Buy & Harvest"])
            self.assertNotIn("₹99", str(overview))
            self.assertIn("Grafted", overview["Buy & Harvest"])
            self.assertIn("Spots", overview["Watch Out For"])
            self.assertIn(MISSING, overview["Watch Out For"])
            self.assertIsNone(normalize(catalog, "Fixture variety")["market_prices"])

    def test_plant_agnostic_template(self):
        for name in ("Mango", "Orange", "Mint", "Tomato", "Money Plant / Golden Pothos"):
            output = sections(self.index.records[name])
            self.assertEqual(tuple(output), ("Definition", "Buy & Harvest", "Care Specs", "Watch Out For"))
            self.assertIn("Pot or ground fit", output["Buy & Harvest"])
            self.assertIn("Market price", output["Buy & Harvest"])
            self.assertIn("Growth or space limit", output["Watch Out For"])
        mango = sections(self.index.records["Mango"])
        self.assertTrue(mango["Definition"].startswith("Mangifera indica (Mango"))
        self.assertIn("soil moisture", mango["Care Specs"])

    def test_modal_price_and_bloom(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "market_prices.csv").write_text("plant,region,as_of,unit,modal_inr,source\nFixture,South,2021-05-01,kg,7,test\n")
            _, prices = read_catalog(root)
            catalog = SimpleNamespace(details={"Fixture": {"time_to_bloom":"12 weeks"}}, prices=prices, docs=[], by_name={})
            buy = sections(normalize(catalog, "Fixture"))["Buy & Harvest"]
            self.assertIn("modal ₹7/kg · South · 2021-05-01", buy)
            self.assertIn("Time to bloom — 12 weeks", buy)
