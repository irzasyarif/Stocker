const express = require('express');
const axios = require('axios');
const fs = require('fs');
const path = require('path');
const { analyzeTexts } = require('../services/sentiment');
const router = express.Router();

// GET /api/tweets/stock?code=TSLA&queryType=Latest&since_time=...&until_time=...
router.get('/stock', async (req, res) => {
  try {
    const { code, queryType = 'Latest', since_time, until_time, cursor } = req.query;
    if (!code) return res.status(400).json({ error: 'Missing required `code` query parameter' });

    // build a robust query for a stock ticker
    // search for $TICKER OR TICKER OR #TICKER, also include the company name if provided by user
    const ticker = code.trim();
    const queryParts = [];
    if (/^[A-Za-z]{1,5}$/.test(ticker)) {
      queryParts.push(`$${ticker}`);
      queryParts.push(ticker);
      queryParts.push(`#${ticker}`);
    } else {
      // if not a simple ticker, just search the code text
      queryParts.push(ticker);
    }

    const searchKey = process.env.STOCK_BLIPBIRD_API_KEY?.trim();
    const origin = searchKey ? 'https://api.blipbird.com' : 'https://api.twitterapi.io';
    let query = queryParts.join(' OR ');
    const params = new URLSearchParams();
    if (searchKey && (since_time || until_time) && queryParts.length > 1) {
      query = `(${query})`;
    }
    for (const [name, value] of Object.entries({ since_time, until_time })) {
      if (!value) continue;
      if (searchKey) {
        if (typeof value !== 'string' || !/^\d+$/.test(value)) {
          return res.status(400).json({ error: `${name} must be Unix seconds` });
        }
        query += ` ${name}:${value}`;
      } else {
        params.append(name, value);
      }
    }
    params.append('query', query);
    params.append('queryType', queryType);
    if (cursor) params.append('cursor', cursor);

    const url = `${origin}/twitter/tweet/advanced_search?${params.toString()}`;

    // prefer environment variable, but fallback to a gitignored file at project root: .twitter_api_key
    let apiKey = searchKey || process.env.TWITTERAPI_KEY;
    if (!apiKey) {
      try {
        const keyFile = path.resolve(__dirname, '..', '.twitter_api_key');
        if (fs.existsSync(keyFile)) {
          apiKey = fs.readFileSync(keyFile, 'utf8').trim();
        }
      } catch (e) {
        // ignore file read errors and rely on env var check below
      }
    }
    if (!apiKey) return res.status(500).json({ error: 'Server missing TWITTERAPI_KEY: set env var or create .twitter_api_key (gitignored) in server/' });

    const resp = await axios.get(url, {
      headers: {
        'X-API-Key': apiKey,
        'Accept': 'application/json'
      },
      maxRedirects: 0,
      timeout: 15000
    });

    if (resp.data?.status === 'error' || !Array.isArray(resp.data?.tweets)) {
      return res.status(502).json({ error: 'Invalid stock search response.' });
    }
    const tweets = resp.data.tweets;
    const analyzedSentiments = await analyzeTexts(tweets.map((tweet) => tweet?.text || ''));

    const tweetsWithSentiment = tweets.map((tweet, index) => ({
      ...tweet,
      sentiment: analyzedSentiments[index] || { label: 'neutral', score: 0 },
    }));

    const summary = tweetsWithSentiment.reduce(
      (accumulator, item) => {
        const label = item.sentiment?.label || 'neutral';
        accumulator.total += 1;
        if (label === 'positive') accumulator.positive += 1;
        else if (label === 'negative') accumulator.negative += 1;
        else accumulator.neutral += 1;
        return accumulator;
      },
      { total: 0, positive: 0, negative: 0, neutral: 0 }
    );

    return res.json({
      ...resp.data,
      tweets: tweetsWithSentiment,
      sentimentSummary: summary,
      sentimentModel: 'cardiffnlp/twitter-roberta-base-sentiment-latest',
    });
  } catch (err) {
    if (err.response?.status === 410) {
      return res.status(410).json({ error: 'The configured stock search service was discontinued.' });
    }
    const status = err.response?.status;
    if (axios.isAxiosError(err) || status) {
      return res.status(status >= 400 ? status : 502).json({ error: 'Stock search failed.' });
    }
    return res.status(500).json({ error: 'Sentiment analysis failed.' });
  }
});

module.exports = router;
