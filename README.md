# Hirvagaar

Hirvagaar combines a Node.js nursery shop, MongoDB catalog and customer accounts, and a Python plant library. All pages run on one Express server.

## Run locally

Install Node.js 22.9 or newer, Python 3 and MongoDB. Start MongoDB and run `npm ci` once after installing or updating the dependencies. Keep your existing `.env` file. For a new installation, use `.env.example` as a template.

Run the whole application with one command from the project directory. This starts the Express shop and its local Python AI worker together. AI Plant Search at `/ai-model-search` is the assistant interface: its existing search box sends questions to the local model and shows answers, plant records and matching shop product details. The Python worker listens only on loopback port 8081; the shop proxies its API calls. Set `HIRVAGAAR_AI_DIR` in `.env` only if the AI worker is stored in a different folder.

```sh
npm start
```

Open the [welcome screen](http://localhost:8000/), [home page](http://localhost:8000/home), [shop](http://localhost:8000/listings) or [plant library](http://localhost:8000/ai-model-search). The shell's PORT setting overrides `.env`. The default port is 8000.

The default database is `mongodb://127.0.0.1:27017/hirvagaar`. Use a dedicated Hirvagaar database for MONGODB_URI. Startup inserts missing plants from `init/data.js` using a stable source ID. This preserves existing listings, prices and edits. Retired listings stay hidden after a restart. The same import can be run manually with `npm run seed`.

## Shopping and accounts

The bag stays in browser storage. Guests can check out with a name and phone number. Customers can create an account to keep addresses, manage a temporary delivery location, view their orders, track status, reorder or contact the store. Payment reminders store only the last four digits. The newsletter form is still a demo.

Pickup is free where offered. Delivery costs ₹80 once per order, waived for a subtotal above ₹999. The shop adds no separate tax line. Confirm your price and shipping policy before taking live orders. Phone numbers, stock and delivery estimates are not independently verified. Staff update fulfillment status manually.

Delivery and signup require a location in India. A search query or map point goes to Photon for location lookup. Set PHOTON_URL to use a different Photon server. The map uses Leaflet and OpenStreetMap with optional Google Maps integration. Only use a browser-restricted key for HIRVAGAAR_GOOGLE_MAPS_BROWSER_KEY.

## Store staff

Local development permits catalog changes from loopback when no Razorpay key ID is set. Configuring a payment key ID or setting NODE_ENV=production restricts catalog changes to staff and admins. The store dashboard always requires staff or admin access. Use HTTPS with NODE_ENV=production for a public deployment.

For first-time staff setup, sign up in Hirvagaar, verify the account belongs to the intended operator, and use the MongoDB shell connected to the Hirvagaar database. Replace the example email with that account's lowercase email.

```js
db.accounts.updateOne({ email: "operator@example.com" }, { $set: { role: "staff" } })
```

Reload and open [Store Dashboard](http://localhost:8000/account/staff) to manage orders and reports.

## Razorpay

Cash on delivery and pay at store create actual local orders. Online payment is disabled until both API keys are configured. Start with a separate pair of Hirvagaar test keys. Add the following names to your private `.env` file and restart the app. Never put private keys in a template, browser script or chat.

- `HIRVAGAAR_RAZORPAY_KEY_ID` identifies the checkout account.
- `HIRVAGAAR_RAZORPAY_KEY_SECRET` is used only by the server.
- `HIRVAGAAR_RAZORPAY_WEBHOOK_SECRET` must match the separate signing secret configured for the webhook.

For [Razorpay Standard Checkout](https://razorpay.com/docs/payments/payment-gateway/web-integration/standard/integration-steps/), configure payment capture in the matching account and mode. Register the public HTTPS endpoint `/api/webhooks/razorpay` for `payment.captured`. Razorpay cannot deliver webhooks to localhost. Follow the [webhook testing guide](https://razorpay.com/docs/webhooks/validate-test/) before enabling live keys.

Checkout checks each price in MongoDB and creates an INR order in paise. An online order stays pending until a verified checkout callback with a captured payment or a signed capture webhook matches that order and amount. Check pending or interrupted transactions in the dashboard before retrying. No payment credentials are supplied.

## AI Plant Search

AI Plant Search uses local Ollama with `qwen3:8b` for text answers. The Express app starts Ollama when needed, downloads Qwen if missing, and warms it before serving. The Python worker uses persistent Hot/Warm/Cold memory and a SQLite metadata index for botanical records. Wikimedia image URLs and credits are read from the pre-enriched local CSV/SQLite store, so normal searches do not call Wikimedia live.

### Conversation memory

- Signed-in devices share history and ranking preferences through the same server and SQLite database. Up to eight device sessions last seven days each. Guest histories stay separate. Legacy browser IDs are never automatically associated with accounts.
- The worker retains 3–10 recent raw turns depending on message length and adjusts the prompt budget to the query. Older turns become short summaries. Beyond 24 active turns, lower-priority summaries move to a searchable cold archive. Importance, recency, reuse and feedback affect retention. Archived summaries and vectors have no automatic expiry. Logout ends a session and preserves account history.
- Express prepares the local Ollama embedding model on startup. Set `HIRVAGAAR_EMBED_MODEL` to override `all-minilm` or set it empty to disable embeddings. During outages, recent context remains available. After a 30-second cooldown the worker retries on demand and indexes up to eight missed turns per query.
- Each account's retrieval model learns from Yes/No recall feedback and similar queries that explicitly name a plant. It updates ranking weights in SQLite. Qwen weights and catalog facts stay unchanged.


For optional data refreshes, install requests, psutil and pandas, set PERENUAL_API_KEY in the shell and run `npm run plants:fetch` followed by `npm run plants:enrich`. Keep the SQLite checkpoint with the bulk CSV. Fertilizer profiles are unverified estimates from keyword rules.

### Buyer and care records

Each exact catalog name gets a normalized record at startup. For a named
plant, the worker formats Definition, Buy & Harvest, Care Specs and Watch Out For directly. For an open-ended
recommendation, Qwen selects up to three names from the retrieved candidates.
The worker formats those records too. The shop adds its current MongoDB
listing price after retrieval. Store pickup and a visible listing do not
establish stock quantity. Full source records remain expandable under the
summary.

Add sourced facts to `plant_details.json`, keyed by the exact card name.
The supported fields are in `catalog_facts.py` under `SUPPLEMENT`. Include
units in size, height, spread and price range values. Use numbers for
`sunlight_hours`, and set `watering_is_estimate` to true for inferred watering.
Use `time_to_bloom` or `time_to_maturity` with units for non-fruiting plants. Use `null` for unknown
fields. Store up to three risks as an array named `risks`, with `name` and
`early_sign` on each entry. Include a `source` for the additions.

Import produce prices separately into `market_prices.csv`. Use the exact
plant name, region, ISO date (YYYY-MM-DD), unit, and source. Include a
minimum and maximum range, a modal price, or both in INR. The latest valid dated entry for each region is shown.
Missing fields, future dates and invalid ranges are skipped. The file starts
empty because the local datasets contain no dated mandi quotes. No external
price service runs automatically. Restart the Python worker after edits.

## Local AI worker

`npm start` launches the Express shop, the Ollama service if it was not already
running, and the Python AI worker together. The worker stays on loopback port
8081; the shop proxies its API calls from AI Plant Search. On shutdown, the app
stops the worker and any Ollama service it started. The worker reads the same
`ultimate_plant_data.csv` used by the shop.

## Tests

Run `npm test` with a local MongoDB server. The tests use temporary databases on 127.0.0.1 and simulated payment and location responses. HIRVAGAAR_TEST_PORT can override the default MongoDB test port of 27017. Run `python3 -m unittest` in the environment with data collection dependencies to test bulk processing.

### Fine-tuned conversation recall

The local model `hirvagaar-minilm:v1` tunes the last two MiniLM blocks on
1,362 catalog name pairs for five epochs. Validation uses 100 separate pairs.
On 120 held-out template queries, first-place matches rose from 71 to 80
and top-five matches from 82 to 89. Names can overlap with aliases.
This measures synthetic conversation retrieval only.


The second run trained on 3,097 pairs for six epochs and selected epoch
one by validation mean reciprocal rank. With catalog lookup, v1 scored
116/120 and v2 scored 115/120. Both scored 99/99 on a separate scientific
name subset. These synthetic tests use catalog mappings at inference and
measure embedding rank before session ranking. They do not measure answer
accuracy. Some labels include ambiguous cultivar groups or language names.

The app enables lookup for HIRVAGAAR_EMBED_MODEL=hirvagaar-minilm:v1-catalog.
The tag is a copy of v1 to separate cached vectors. Restart after changing
.env. Existing vectors refresh up to eight turns per query. Set the tag
back to hirvagaar-minilm:v1 to disable lookup.

To retrain v2 with the original all-minilm blob identified in tune_recall.py,
use Python 3.9 with torch 2.8.0, transformers 4.57.6, numpy and gguf 0.17.1.
The comparison requires the previously trained v1 in local Ollama.
Use a new tag if changing the training data.

```sh
.venv/bin/python tune_recall.py
ollama create hirvagaar-minilm:v2 -f recall_training/v2/Modelfile
.venv/bin/python verify_recall.py
ollama cp hirvagaar-minilm:v1 hirvagaar-minilm:v1-catalog
```
