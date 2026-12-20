const test = require('node:test');
const assert = require('node:assert/strict');
const axios = require('axios');

const service = require.resolve('./services/sentiment');
require.cache[service] = { loaded: true, exports: {
  analyzeTexts: async texts => texts.map(() => ({ label: 'positive' }))
} };
const router = require('./routes/tweets');
delete require.cache[service];
const stock = router.stack.find(layer => layer.route?.path === '/stock').route.stack[0].handle;

async function call(query = {}) {
  const res = {
    statusCode: 200,
    status(n) { this.statusCode = n; return this; },
    json(data) { this.body = data; }
  };
  await stock({ query: { code: 'ABC', ...query } }, res);
  return res;
}

test.beforeEach(() => {
  process.env.TWITTERAPI_KEY = 'old';
  process.env.STOCK_BLIPBIRD_API_KEY = 'new';
});

test('time bounds apply to the entire ticker expression', async t => {
  const get = t.mock.method(axios, 'get', async () => ({
    data: { tweets: [{ text: 'good' }], next_cursor: 'c2' }
  }));
  const res = await call({ since_time: '100', until_time: '200', cursor: 'a+b' });
  const [url, options] = get.mock.calls[0].arguments;
  const target = new URL(url);
  assert.equal(target.origin + target.pathname, 'https://api.blipbird.com/twitter/tweet/advanced_search');
  assert.deepEqual(Object.fromEntries(target.searchParams), {
    query: '($ABC OR ABC OR #ABC) since_time:100 until_time:200', queryType: 'Latest', cursor: 'a+b'
  });
  assert.equal(options.headers['X-API-Key'], 'new');
  assert.equal(options.maxRedirects, 0);
  assert.equal(res.body.sentimentSummary.positive, 1);
  assert.equal(res.body.next_cursor, 'c2');
});

test('invalid time never reaches the provider', async t => {
  const get = t.mock.method(axios, 'get', async () => ({ data: { tweets: [] } }));
  assert.equal((await call({ until_time: '1 OR' })).statusCode, 400);
  assert.equal(get.mock.callCount(), 0);
});

test('legacy requests stay on the old host and surface retirement', async t => {
  delete process.env.STOCK_BLIPBIRD_API_KEY;
  const get = t.mock.method(axios, 'get', async () => {
    throw Object.assign(new Error(), { response: { status: 410, data: 'opaque' } });
  });
  const res = await call();
  assert.equal(res.statusCode, 410);
  assert.doesNotMatch(JSON.stringify(res.body), /opaque/);
  const [url, options] = get.mock.calls[0].arguments;
  assert.equal(new URL(url).origin, 'https://api.twitterapi.io');
  assert.equal(options.headers['X-API-Key'], 'old');
});

test('error envelope cannot produce a sentiment summary', async t => {
  t.mock.method(axios, 'get', async () => ({ data: { status: 'error', tweets: [] } }));
  assert.equal((await call()).statusCode, 502);
});
