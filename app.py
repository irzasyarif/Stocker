import os
from pathlib import Path

import requests
from flask import Flask, jsonify, render_template, request
from transformers import pipeline


APP_ROOT = Path(__file__).resolve().parent
TWITTER_API_URL = "https://api.twitterapi.io/twitter/tweet/advanced_search"

app = Flask(__name__, template_folder="templates", static_folder="static")
sentiment_pipeline = None
text_generator = None


def read_secret_file(filename: str) -> str:
    secret_path = APP_ROOT / filename
    if secret_path.exists():
        return secret_path.read_text(encoding="utf-8").strip()
    return ""


def get_twitter_api_key() -> str:
    return read_secret_file(".twitter_api_key").strip()


def get_sentiment_pipeline():
    global sentiment_pipeline
    if sentiment_pipeline is None:
        sentiment_pipeline = pipeline("sentiment-analysis", model="cardiffnlp/twitter-roberta-base-sentiment-latest")
    return sentiment_pipeline


def get_text_generator():
    global text_generator
    if text_generator is None:
        text_generator = pipeline("text-generation", model="Qwen/Qwen2.5-0.5B-Instruct")
    return text_generator


def generate_advice(code: str, summary: dict) -> str:
    """Generate trading advice based on sentiment summary."""
    try:
        generator = get_text_generator()

        total = summary.get("total", 1)
        pos_pct = round(100 * summary.get("positive", 0) / total) if total > 0 else 0
        neg_pct = round(100 * summary.get("negative", 0) / total) if total > 0 else 0
        neutral_pct = round(100 * summary.get("neutral", 0) / total) if total > 0 else 0

        prompt = f"Based on Twitter sentiment for {code}: {pos_pct}% positive, {neg_pct}% negative, {neutral_pct}% neutral. Provide brief trading advice."

        output = generator(
            prompt,
            max_new_tokens=180,
            num_return_sequences=1,
            truncation=True,
            return_full_text=False,
            clean_up_tokenization_spaces=False,
        )

        if output and len(output) > 0:
            advice = output[0].get("generated_text", "").strip()
            return advice if advice else "Unable to generate advice at this time."

        return "Unable to generate advice at this time."
    except Exception as e:
        return f"Could not generate advice: {str(e)}"


def build_stock_query(code: str) -> str:
    ticker = code.strip()
    if ticker.isalpha() and 1 <= len(ticker) <= 5:
        return f"${ticker}"
    return ticker


def fetch_tweets_for_stock(code: str, query_type: str, since_time: str | None, until_time: str | None, cursor: str | None) -> dict:
    search_key = os.getenv("STOCK_BLIPBIRD_API_KEY", "").strip()
    api_key = search_key or get_twitter_api_key()
    if not api_key:
        return {"error": "Configure STOCK_BLIPBIRD_API_KEY or a legacy .twitter_api_key file."}, 500

    params: dict[str, str] = {
        "query": build_stock_query(code),
        "queryType": query_type,
    }
    url = TWITTER_API_URL
    if search_key:
        url = "https://api.blipbird.com/twitter/tweet/advanced_search"
    for name, value in (("since_time", since_time), ("until_time", until_time)):
        if not value:
            continue
        if search_key:
            # The compatible endpoint reads time operators from the query itself.
            if not (value.isascii() and value.isdigit()):
                return {"error": f"{name} must be Unix seconds"}, 400
            params["query"] += f" {name}:{value}"
        else:
            params[name] = value
    if cursor:
        params["cursor"] = cursor

    response = requests.get(
        url,
        allow_redirects=False,
        params=params,
        headers={"X-API-Key": api_key, "Accept": "application/json"},
        timeout=20,
    )
    if response.status_code == 410:
        return {"error": "The configured stock search service was discontinued."}, 410
    if response.status_code != 200:
        status = response.status_code if response.status_code >= 400 else 502
        return {"error": "Stock search failed."}, status
    payload = response.json()
    if (not isinstance(payload, dict) or payload.get("status") == "error"
            or not isinstance(payload.get("tweets"), list)):
        return {"error": "Invalid stock search response."}, 502
    return payload, 200


def analyze_sentiment(text: str) -> dict:
    cleaned = (text or "").strip()
    if not cleaned:
        return {"label": "neutral", "score": 0.0, "text": ""}

    classifier = get_sentiment_pipeline()
    output = classifier(cleaned, truncation=True)
    best = output[0] if isinstance(output, list) and output else {}
    return {
        "label": str(best.get("label", "neutral")).lower(),
        "score": float(best.get("score", 0.0) or 0.0),
        "text": cleaned,
    }


@app.get("/api/tweets/stock")
def get_stock_sentiment():
    code = request.args.get("code", "").strip()
    query_type = request.args.get("queryType", "Top")
    since_time = request.args.get("since_time")
    until_time = request.args.get("until_time")
    cursor = request.args.get("cursor")

    if not code:
        return jsonify({"error": "Missing required 'code' query parameter"}), 400

    try:
        twitter_payload, status_code = fetch_tweets_for_stock(code, query_type, since_time, until_time, cursor)
        if status_code != 200:
            return jsonify(twitter_payload), status_code

        tweets = twitter_payload.get("tweets", []) if isinstance(twitter_payload, dict) else []
        tweets_with_sentiment = []

        summary = {"total": 0, "positive": 0, "negative": 0, "neutral": 0}
        for tweet in tweets:
            sentiment = analyze_sentiment(tweet.get("text", "")) if isinstance(tweet, dict) else {"label": "neutral", "score": 0.0, "text": ""}
            label = sentiment.get("label", "neutral")
            summary["total"] += 1
            if label == "positive":
                summary["positive"] += 1
            elif label == "negative":
                summary["negative"] += 1
            else:
                summary["neutral"] += 1

            tweet_copy = dict(tweet) if isinstance(tweet, dict) else {"text": str(tweet)}
            tweet_copy["sentiment"] = sentiment
            tweets_with_sentiment.append(tweet_copy)

        response_payload = dict(twitter_payload) if isinstance(twitter_payload, dict) else {"tweets": tweets_with_sentiment}
        response_payload["tweets"] = tweets_with_sentiment
        response_payload["sentimentSummary"] = summary
        response_payload["sentimentModel"] = "cardiffnlp/twitter-roberta-base-sentiment-latest"
        return jsonify(response_payload)
    except requests.RequestException:
        return jsonify({"error": "Stock search failed."}), 502


@app.post("/api/advice")
def get_advice():
    """Generate trading advice based on sentiment summary."""
    try:
        data = request.get_json() or {}
        code = data.get("code", "").strip()
        summary = data.get("sentimentSummary", {})

        if not code or not summary:
            return jsonify({"error": "Missing 'code' or 'sentimentSummary' in request body"}), 400

        advice = generate_advice(code, summary)
        return jsonify(
            {
                "code": code,
                "sentimentSummary": summary,
                "advice": advice,
            }
        )
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.get("/")
def home():
    return render_template("index.html")


@app.get("/health")
def healthcheck():
    return jsonify({"status": "ok"})


if __name__ == "__main__":
    port = int(os.getenv("PORT", "3000"))
    app.run(host="0.0.0.0", port=port, debug=True)