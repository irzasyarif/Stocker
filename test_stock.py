import os
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

import requests

with patch.dict(sys.modules, {"transformers": SimpleNamespace(pipeline=Mock())}):
    import app


@patch.dict(os.environ, {"STOCK_BLIPBIRD_API_KEY": "new"}, clear=True)
@patch.object(app, "read_secret_file", return_value="legacy")
@patch.object(requests, "get")
class StockTests(unittest.TestCase):
    def setUp(self):
        self.client = app.app.test_client()

    def test_window_and_sentiment(self, get, read):
        get.return_value.status_code = 200
        get.return_value.json.return_value = {"tweets": [{"text": "good"}], "next_cursor": "c2"}
        with patch.object(app, "analyze_sentiment", return_value={"label": "positive"}):
            response = self.client.get("/api/tweets/stock?code=TSLA&since_time=100&until_time=200&cursor=A%2BB")
        self.assertEqual(response.json["sentimentSummary"]["positive"], 1)
        self.assertEqual(response.json["next_cursor"], "c2")
        read.assert_not_called()
        self.assertEqual(get.call_args.args[0], "https://api.blipbird.com/twitter/tweet/advanced_search")
        opts = get.call_args.kwargs
        self.assertEqual(opts["headers"]["X-API-Key"], "new")
        self.assertFalse(opts["allow_redirects"])
        self.assertEqual(opts["params"], {"query": "$TSLA since_time:100 until_time:200",
                                          "queryType": "Top", "cursor": "A+B"})

    def test_invalid_time(self, get, read):
        self.assertEqual(self.client.get("/api/tweets/stock?code=X&since_time=1+OR").status_code, 400)
        get.assert_not_called()

    def test_legacy_gone(self, get, read):
        del os.environ["STOCK_BLIPBIRD_API_KEY"]
        get.return_value.status_code = 410
        get.return_value.json.return_value = {"error": "opaque"}
        response = self.client.get("/api/tweets/stock?code=X")
        self.assertEqual(response.status_code, 410)
        self.assertNotIn("opaque", response.text)
        self.assertEqual(get.call_args.args[0], app.TWITTER_API_URL)
        self.assertEqual(get.call_args.kwargs["headers"]["X-API-Key"], "legacy")

    def test_error_is_not_an_empty_sample(self, get, read):
        get.return_value.status_code = 200
        get.return_value.json.return_value = {"status": "error", "tweets": []}
        self.assertEqual(self.client.get("/api/tweets/stock?code=X").status_code, 502)
