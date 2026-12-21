import json
import unittest
from io import BytesIO
from unittest.mock import patch

from conversation_memory import LocalEncoder
from recall_names import canonicalize


class CatalogRecallTests(unittest.TestCase):
    def test_boundaries_and_longest_alias(self):
        self.assertEqual(canonicalize("Aamish grows Aam."), "Aamish grows Mango.")
        self.assertEqual(canonicalize("Abies alba 'Pyramidalis'"), "Pyramidalis Silver Fir")

    def test_ambiguous_and_generic_words(self):
        text = "Kumaoni black leaves, date and Japanese maple"
        self.assertEqual(canonicalize(text), text)

    @patch.dict("os.environ", HIRVAGAAR_EMBED_MODEL="hirvagaar-minilm:v1-catalog")
    @patch("conversation_memory.urllib.request.urlopen")
    def test_embedding_request_only(self, request):
        request.return_value = BytesIO(b'{"embeddings":[[1,0]]}')
        texts = ["How is my Aam?"]
        LocalEncoder()(texts)
        self.assertEqual(json.loads(request.call_args.args[0].data)["input"], ["How is my Mango?"])
        self.assertEqual(texts, ["How is my Aam?"])
