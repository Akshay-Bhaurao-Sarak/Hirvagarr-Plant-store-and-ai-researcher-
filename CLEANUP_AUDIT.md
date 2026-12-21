# Hirvagaar cleanup inventory

Reviewed 19 December 2026, before cleanup. Scope covers the current working tree, including untracked project code. This is a static audit of application entry points, imports, EJS references, browser requests, test calls, local data reads, checksums and dataset rows. It cannot establish whether an external client uses a URL, a person runs a script manually, or a deployment supplies different environment variables. No database content, credentials or personal addresses are reproduced.

## A. Low-risk cleanup candidates

| Item | Evidence |
|---|---|
| `models/user.js` | Defines the old User schema. The app uses `models/account.js`. No import of the old model was found. Leave database collections alone. |
| `views/layout/search.ejs` | The search page selects `layout/boilerplate`. |
| `views/listing/_results.ejs` | No active include. The search UI renders cards in `public/js/search.js`. |
| `views/listing/show.ejs` | Both product routes render `listing/product`. Keep the shared detail styles. |
| `public/js/search.js` | The delegated click handler for `a[data-clear]` only serves the orphaned results partial. |
| `public/css/store.css` | Old search rules for result-actions, assistant-tools, assistant-input-row, assistant-status, query-mic, library-matches, shop-product-details, crop-photos and care-scope. Remove only obsolete parts of shared selector lists. |
| `optimize_experiment_prompts.py` | Unused import Path. The script itself defines a benchmark entry point. |
| `run_model_experiments.py` | Unused imports subprocess and time. |
| `run_long_horizon_experiments.py` | Unused imports Path and MODEL. |
| `favicon-hd.ico` | SHA-256 match for the served `public/favicon-hd.ico`. |
| `dfbcb2bb-dd4a-4303-a6ff-ccc3535f11c0.png` | SHA-256 match for `public/image/home-hero.png`. |
| `Devanagari wildlife on black.png` | SHA-256 match for `public/image/hirvagaar-welcome.png`. |
| Finder metadata and empty folder | `.DS_Store` at root, public, public/images and views. `public/videos/` is empty. |

## B. Review before removal

- `memory_store.py` has no in-project caller of `HierarchicalMemory.retrieve_cold()`. The current search uses `Catalog.search()`. The implementation still builds the SQLite cold_terms index. The patent notes still describe this path at S330, while live retrieval uses the joined catalog. Review that documentation before retiring the method or index. Keep the database and its cold_records, enrichment, session history and shared tokenization.
- `public/image/hirvagaar-navbar.png` (~3.2 MiB) and `hirvagar_no_watermark.png` (~2.6 MiB) have no literal app reference. They are unique artwork. The active navbar uses hirvagaar-wildlife.png.
- The public files hirvagaar-welcome.png, hirvagaar-wildlife.png and search-background.png match byte-for-byte. All three URLs are active. Consolidation requires updating references and deciding whether to retain old public URLs.
- `plant-voice-test/plant-voice-test/.venv/` (~492 MiB) and `.venv-research/` (~510 MiB) are not selected by the default startup path. Manual voice and research work may use them. The main `.venv/` (~978 MiB) is the app's default worker environment. No package uninstall is proposed.
- `.research-project-originals/` contains saved documentation, configuration examples and bytecode. Preserve original material.
- The repo has no current camera classifier route or FloraSense startup code. No removal of shared model caches is proposed.

## C. Endpoints and models

| Interface | Status |
|---|---|
| POST /api/cards | Registered in Express and Python. The browser now calls only /api/chat for cards and answers. |
| POST /api/plant | Direct lookup. No current browser call found. Uses attachShopProduct(), find_plant() and _normalize_plant_name() as fallback support. |
| POST /api/tts | Optional voice endpoint. No current browser call found. Uses synthesize(), mlx_audio, mlx-community/Kokoro-82M-bf16 and TTS_MODEL, TTS_VOICE and TTS_SPEED. test_speak.py is a separate manual smoke test. |
| GET /plants/:id | Legacy source-ID address. Current product links use /listings/:slug. External links could still reference it. |
| GET /checkout/online | Compatibility redirect to /cart. No current browser link found. |
| POST /api/webhooks/razorpay and /webhooks/razorpay | External webhook aliases. Browser inactivity is expected. Keep both unless provider settings are verified. |
| POST /api/chat and worker /health | Active. Shop default localhost:8000, internal worker 127.0.0.1:8081, standalone worker 127.0.0.1:8080. |
| Ollama 127.0.0.1:11434/api/tags and /api/generate | Used for readiness, warmup and Qwen3 8B selection for broad questions. Named searches use deterministic cards. OLLAMA_HOST is configurable in Node, while server.py still uses the local default. |
| MongoDB 127.0.0.1:27017/hirvagaar | Default local store. The actual URI is configurable. Account, Listing and Order are active. |
| photon.komoot.io/api/ and /reverse, tile.openstreetmap.org, Google Maps JavaScript and map links | Active or conditional location and delivery features. |
| api.razorpay.com/v1/orders and /payments, checkout.razorpay.com | Conditional online payments. Keep even when local credentials are absent. |
| perenual.com/api/v2/species-list and /species/details, api.gbif.org/v1/species/search and species media, commons.wikimedia.org/w/api.php | Refresh or enrichment scripts. Wikimedia source, credit and photo URLs also serve the gallery. |
| Mandi data | No live API is wired in. The header-only market_prices.csv is an active input for dated quotes. |

The running app or its templates reference every declared npm dependency. Leaflet and QRCode are served as browser assets. No unused npm dependency was established.

## D. Datasets and generated files

**No botanical dataset is confirmed unused.** Overlap was checked on the current files, not just their names.

- All 1,805 base CSV rows match the corresponding columns in ultimate_plant_data_wikimedia.csv. The base file still builds aliases and feeds memory, refresh scripts and experiments.
- 1,801 of 1,805 Wikimedia rows match the corresponding columns of ultimate_plant_data_enriched.csv. The four differences are in wikimedia_credit on P0021, P0589, P1628 and P1765. Both files are loaded. Check differences before consolidation.
- All 600 rows of plants_bulk_dataset.csv match the common columns of plants_enriched_dataset.csv and the SQLite plants table in plants_bulk_dataset.sqlite3. The SQLite file also holds refresh progress. The CSV is an export and enrichment input.
- Ultimate plant data.xlsx supplies all seven sheets, including trial, evidence, reference and photo data. Keep the workbook.
- crop_guide.csv, gardener_plant_guide.csv, plant_details.json, market_prices.csv, utils/apple-varieties.json, utils/plant-media.json, utils/plant-profile.js and init/data.js feed the joined catalog.
- memory_tiers.sqlite3 holds persisted user-session data and botanical lookup tables. Do not delete it as a cache.
- experiment_results.json, long_horizon_experiment_results.json and prompt_optimization_results.json are research outputs. They do not feed production answers. Keep with faculty_patent_section.md and fig1_hierarchical_memory.svg, fig2_system_block_diagram.svg and fig3_method_flow.svg.
- All non-hidden files directly under public/images have code references after URL decoding. Library pictures use dynamic media keys. No deletion of shop photos or library images is proposed.

## E. On-demand scripts and functions

These entry points do not run on every request. Their helpers are listed so they are not mistaken for dead functions.

- `optimize_experiment_prompts.py` — `compact_prompt`, `run_style`, `main`

- `experiment_memory.py` — `records`, `observation`, `words`, `measured`, `benchmark`

- `run_model_experiments.py` — `rows_from_xlsx`, `all_rows`, `tokens`, `name_of`, `scientific_of`, `family_of`, `text_of`, `MemorySampler`, `build_index`, `retrieve_scan`, `retrieve_index`, `choose_targets`, `make_events`, `prompt_for`, `ollama`, `exact_contains`, `run_arm`, `stats`, `measured_arm`, `main`

- `run_long_horizon_experiments.py` — `full_events`, `rss_parts`, `ArmSampler`, `compress_state`, `prompt_for`, `run_arm`, `summarize`, `measured_arm`, `main`

- `bulk_plants.py` — `fetch`, `normalize`, `ingest`, `export`

- `enrich_plants.py` — `assign_fertilizer_profile`, `enrich_large_dataset`

- `enrich_wikimedia.py` — `api_get`, `words`, `find_image`, `write_csv`, `main`

- `fill_missing_with_qwen.py` — `missing`, `infer`, `write_csv`, `main`

- `fetch_plant_data.py` — `get_gbif_data`, `get_perenual_care`, `build_gardener_dataset`

- `import_workbook.py` — `cell_value`, `main`

- `search_plants.py` — `search`

- `test_speak.py` — `speak_plant_answer`

The prompt optimizer imports the benchmark harness. It does not set the live prompt. import_workbook.py also provides cell_value and NS to the live loader. search_plants.py is exercised by test/plant-profile.test.js. Keep all test files. init/index.js is the manual npm seed entry point.

## F. Additional CSS review

These class selectors lack an exact literal match in the active templates and JS. They are candidates for visual review only. Runtime class generation, database values and styles shared across several selectors make automatic deletion unreliable. For example, image colors are dynamically interpolated.

- `public/css/account.css` — custom-navbar, navbar-collapse, navbar-toggler
- `public/css/checkout.css` — account-form, cart-checkout-note, cart-item-flavour, cart-payment-message, checkout-fields, delivery-address-field, navbar-actions, product-fulfillment-options
- `public/css/inventor.css` — inventor-recruiters
- `public/css/store.css` — assistant-input-row, assistant-status, assistant-tools, care-scope, crop-photos, library-matches, query-mic, result-actions, shop-product-details, single-apple, single-guava, single-orange, specimen, whole-illustration, whole-pair
- `public/css/style.css` — announcement, brand-logo, catalog-benefits, catalog-category, detail-add, detail-care, detail-management, finder-count, finder-grid, footer-brand-logo, footer-wordmark, hero-art, hero-caption, hero-description, hero-note, hero-scribble, hero-sticker, image-lilac, image-mint, image-peach, image-rose, image-sage, image-yellow, logo-only, newsletter-mark, note-stars, photo-placeholder, product-card, product-image, product-image-link, product-info, product-meta, product-tag, quick-add, section-intro, story-doodle, story-image-label, tag-new, values-strip, wordmark, wordmark-copy, wordmark-icon
