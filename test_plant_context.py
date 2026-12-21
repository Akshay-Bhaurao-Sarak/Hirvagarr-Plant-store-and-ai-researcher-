import unittest
from pathlib import Path
from unittest.mock import Mock

from plant_context import build_index, named_plants, prepare


class PlantContextTests(unittest.TestCase):
    index = build_index(Path(__file__).with_name("ultimate_plant_data.csv"))

    def test_longest_name_and_comparison(self):
        self.assertEqual(named_plants("Compare mango ginger and tomato", self.index),
                         ["Mango Ginger", "Tomato"])

    def test_follow_up_and_topic_change(self):
        memory = Mock()
        memory.find_plant.side_effect = lambda name: dict(name=name, wikimedia_credit="credit")
        session = dict(hot_recent_turns=[dict(question="Water my tomato?", answer="...")],
                       warm_compressed_states=[])
        for question, expected in [("What about its soil?", "Tomato"), ("Mango soil?", "Mango")]:
            prompt, card, count, *_ = prepare(question, session, memory, self.index)
            self.assertEqual(card["name"], expected)
            self.assertGreater(count, 1)
            self.assertNotIn("wikimedia_credit", prompt)
            self.assertTrue(prompt.endswith(question))

    def test_generic_symptoms(self):
        self.assertFalse(named_plants("Why are my leaves turning yellow?", self.index))

    def test_sources(self):
        for query, expected, fact in [
            ("आम", {"gardener_plant_guide", "master"}, "Mangifera indica"),
            ("Solanum lycopersicum", {"crop_guide", "master", "profile"}, "Solanaceae"),
            ("European Silver Fir NPK", {"bulk"}, "19-19-19"),
            ("Akane apple", {"bulk", "apple-varieties"}, "Japan"),
            ("Tomato trial I1 C1 Seedling", {"tomato trial"}, "36.88"),
        ]:
            with self.subTest(query=query):
                prompt, _, _, _, _, sources, _ = prepare(query, dict(hot_recent_turns=[], warm_compressed_states=[]),
                                                        Mock(find_plant=lambda n: None), self.index)
                self.assertTrue(expected.issubset(sources))
                self.assertIn(fact, prompt)

    def test_card_combines_sources_and_separates_comparisons(self):
        _, card, *_, others = prepare("Compare Aam and tomato",
            dict(hot_recent_turns=[], warm_compressed_states=[]), None, self.index)
        self.assertIn("wikimedia.org", card["wikimedia_thumb_url"])
        self.assertIn("Maharashtra", card["region"])
        self.assertIn("/images/library/whole-mango.jpg", {p["src"] for p in card["images"]})
        self.assertIn("Harvest", card["sections"]["Care profile"][0])
        self.assertEqual(card["sections"]["Gardener guide"][0]["Scientific name"], "Mangifera indica")
        self.assertEqual(others[0]["name"], "Tomato")
        self.assertIn("Crop guide", others[0]["sections"])
        self.assertIn("Care profile", others[0]["sections"])

    def test_all_bulk_fields(self):
        from plant_cards import build_card
        card = build_card(self.index, "European Silver Fir")
        record = card["sections"]["Plant database"][0]
        self.assertEqual(record["Record ID"], "1")
        self.assertEqual(record["Source"], "perenual")
        self.assertEqual(record["Common name"], "European Silver Fir")
        self.assertIn("19-19-19", record["Recommended NPK"])
        self.assertNotIn("X-Amz-", str(card))
