const crypto = require("node:crypto");
const express = require("express");
const ejsMate = require("ejs-mate");
const methodOverride = require("method-override");
const mongoose = require("mongoose");
const path = require("path");
const { spawn } = require("node:child_process");
const { existsSync } = require("node:fs");
const { setTimeout: delay } = require("node:timers/promises");
const Listing = require("./models/listing");
const { ensureCatalog } = require("./init/catalog");
const accounts = require("./routes/account");
const checkout = require("./routes/checkout");
const { LocationError } = require("./utils/location");

const app = express();
const PORT = process.env.PORT || 8000;
const MONGO_URL = process.env.MONGODB_URI || "mongodb://127.0.0.1:27017/hirvagaar";
const AI_DIR = path.resolve(__dirname, process.env.HIRVAGAAR_AI_DIR || ".");
const AI_SCRIPT = path.join(AI_DIR, "server.py");
const AI_PORT = Number(process.env.HIRVAGAAR_AI_PORT || 8081);
const workerKey = process.env.HIRVAGAAR_WORKER_KEY || crypto.randomBytes(32).toString("hex");
const AI_ORIGIN = `http://127.0.0.1:${AI_PORT}`;
const OLLAMA_ORIGIN = process.env.OLLAMA_HOST || "http://127.0.0.1:11434";
const OLLAMA_MODEL = process.env.OLLAMA_MODEL || "qwen3:8b";
const OLLAMA_BIN = process.env.OLLAMA_BIN || "ollama";
const AI_PYTHON = process.env.HIRVAGAAR_AI_PYTHON ||
  (existsSync(path.join(AI_DIR, ".venv/bin/python")) ? path.join(AI_DIR, ".venv/bin/python") : "python3");
let assistantProcess = null;
let ollamaProcess = null;
let ownsOllamaProcess = false;
let expressServer = null;
let shuttingDown = false;

function shutdown() {
  if (shuttingDown) return;
  shuttingDown = true;
  assistantProcess?.kill("SIGTERM");
  if (ownsOllamaProcess) ollamaProcess?.kill("SIGTERM");
  const finish = () => mongoose.disconnect().finally(() => process.exit(0));
  if (expressServer) expressServer.close(finish);
  else finish();
  setTimeout(() => process.exit(1), 5000).unref();
}

app.set("view engine", "ejs");
app.set("views", path.join(__dirname, "views"));
app.engine("ejs", ejsMate);
app.locals.mapsBrowserKey = process.env.HIRVAGAAR_GOOGLE_MAPS_BROWSER_KEY || "";
app.locals.mapsMapId = process.env.HIRVAGAAR_GOOGLE_MAPS_MAP_ID || "DEMO_MAP_ID";
app.post(["/api/webhooks/razorpay", "/webhooks/razorpay"],
  express.raw({ type: "application/json", limit: "1mb", inflate: false }), checkout.webhook);
app.use(express.json({ limit: "256kb" }));
app.use(express.urlencoded({ extended: true }));
app.use(methodOverride("_method"));
app.use((req, res, next) => {
  res.locals.currentPath = req.path;
  next();
});
app.use(express.static(path.join(__dirname, "public")));

app.use("/leaflet", express.static(path.join(__dirname, "node_modules/leaflet/dist")));
app.get("/vendor/qrcode.js", (req, res) => res.sendFile(require.resolve("qrcodejs/qrcode.min.js")));
app.use(accounts.identify);
app.use((req, res, next) => {
  if (!["GET", "HEAD", "OPTIONS"].includes(req.method) &&
      (req.get("sec-fetch-site") === "cross-site" ||
       (req.get("origin") && URL.parse(req.get("origin"))?.host !== req.get("host")))) {
    return res.sendStatus(403);
  }
  const local = ["127.0.0.1", "::1", "::ffff:127.0.0.1"].includes(req.socket.remoteAddress);
  res.locals.canManage = res.locals.member?.isStaff ||
    (local && process.env.NODE_ENV !== "production" && !process.env.HIRVAGAAR_RAZORPAY_KEY_ID);
  next();
});
app.use("/account", accounts.router);
app.use(checkout.router);

function plantAliases(value) {
  return String(value || "").replace(/\([^)]*\)/g, " ").split(/[\/,&;]+|\bor\b/i)
    .map(part => part.normalize("NFKD").replace(/[\u0300-\u036f]/g, "").toLowerCase()
      .replace(/\b(?:wild|tree|plant|scrub|rainforest|ornamental|herbal)\b/g, " ")
      .replace(/[^a-z0-9]+/g, " ").trim())
    .filter(part => part.length > 1);
}

function findShopProduct(name, products) {
  const aliases = new Set(plantAliases(name));
  if (!aliases.size) return null;
  return products.find(product => plantAliases(product.name).some(alias => aliases.has(alias))) || null;
}

function findShopProductMentionedIn(question, products) {
  const normalized = ` ${String(question || "").normalize("NFKD").replace(/[\u0300-\u036f]/g, "")
    .toLowerCase().replace(/\b(?:wild|tree|plant|scrub|rainforest|ornamental|herbal)\b/g, " ")
    .replace(/[^a-z0-9]+/g, " ").trim()} `;
  return products.find(product => plantAliases(product.name)
    .some(alias => alias.length >= 3 && normalized.includes(` ${alias} `))) || null;
}

function shopProductData(product) {
  return {
    name: product.name, slug: product.slug, price: product.price, image: product.image,
    tagline: product.tagline, description: product.description, watering: product.watering,
    potSuitability: product.potSuitability, careNote: product.careNote,
    category: product.category, categories: product.categories, benefits: product.benefits,
    edible: product.edible, storePickup: product.storePickup, badge: product.badge, sourceId: product.sourceId,
  };
}

function applyListing(card, product) {
  card.shop_product = shopProductData(product);
  if (!card.overview || !card.catalog || !Number.isFinite(product.price)) return;
  card.catalog.retail_price_inr = product.price;
  // The live listing is the only source for the price of the item being sold.
  const line = "Retail price — ₹" + product.price.toLocaleString("en-IN") + " (" + product.name + ")";
  const buy = card.overview["Buy & Harvest"];
  card.overview["Buy & Harvest"] = [line, ...buy.split("\n").slice(1)].join("\n");
}

async function attachShopProduct(record) {
  if (!record?.name) return;
  const products = await Listing.find({ removed: { $ne: true } })
    .select("name slug price image tagline description watering potSuitability careNote category benefits edible storePickup categories badge sourceId").lean();
  const product = findShopProduct(record.name, products);
  if (product) applyListing(record, product);
}

async function proxyAssistant(req, res) {
  if (process.env.NODE_ENV === "production" && !res.locals.member) return res.status(401).json({ error: "Sign in to use AI Plant Search." });
  const upstreamPath = req.path;
  const member = res.locals.member;
  let owner;
  if (member) {
    owner = "account_" + crypto.createHash("sha256").update(String(member._id)).digest("hex");
  } else {
    let guest = req.headers.cookie?.match(/(?:^|;\s*)hirvagaarGuest=([a-f0-9]{64})(?:;|$)/)?.[1];
    if (!guest) {
      guest = crypto.randomBytes(32).toString("hex");
      res.cookie("hirvagaarGuest", guest, { httpOnly: true, sameSite: "lax", secure: process.env.NODE_ENV === "production",
        maxAge: 30 * 86400000, path: "/api" });
    }
    owner = "guest_" + crypto.createHash("sha256").update(guest).digest("hex");
  }
  try {
    const headers = { "content-type": "application/json", "x-worker-key": workerKey };
    const upstream = await fetch(`${AI_ORIGIN}${upstreamPath}`, {
      method: req.method, headers,
      body: req.method === "GET" ? undefined : JSON.stringify({ ...req.body, session_id: owner }),
      signal: AbortSignal.timeout(120000),
    });
    const type = upstream.headers.get("content-type") || "application/octet-stream";
    if (type.includes("application/json")) {
      const result = await upstream.json();
      // Private context is for the worker only.
      delete result.trace;
      if (result.memory) delete result.memory.session_id;
      if (upstream.ok && ["/api/chat", "/api/cards"].includes(req.path)) {
        try {
          const products = await Listing.find({ removed: { $ne: true } })
            .select("name slug price image tagline description watering potSuitability careNote category benefits edible storePickup categories badge sourceId").lean();
          for (const card of [result.plant_card, ...(result.additional_cards || [])]) {
            if (!card) continue;
            const matching = findShopProduct(card.name, products);
            if (matching) applyListing(card, matching);
          }
          if (result.plant_card?.overview && req.path === "/api/chat") {
            result.answer = [result.plant_card, ...(result.additional_cards || [])]
              .flatMap(card => Object.entries(card.overview).map(([heading, text]) => heading + "\n" + text))
              .join("\n\n");
          }
          if (!result.plant_card) {
            const mentioned = findShopProductMentionedIn(req.body?.question, products);
            if (mentioned) result.shop_product = shopProductData(mentioned);
          }
        } catch (error) { console.error("Could not match the assistant response to a shop product:", error.message); }
      } else if (upstream.ok && req.path === "/api/plant" && result.name) {
        try { await attachShopProduct(result); }
        catch (error) { console.error("Could not match the plant record to a shop product:", error.message); }
      }
      return res.status(upstream.status).type("application/json").json(result);
    }
    const payload = Buffer.from(await upstream.arrayBuffer());
    return res.status(upstream.status).set("content-type", type).send(payload);
  } catch (error) {
    console.error("Research AI request failed:", error.message);
    return res.status(503).json({ error: "The local plant assistant is unavailable. Check the AI service and its configured folder." });
  }
}

app.post(["/api/memory/feedback", "/api/cards", "/api/chat", "/api/plant", "/api/tts"], proxyAssistant);

app.get("/", (req, res) => res.render("listing/intro"));
app.get("/inventor", (req, res) => res.render("listing/inventor", { title: "Inventor" }));
app.get("/home", (req, res) => res.render("listing/home", { title: "A little more green, every day" }));

app.get("/ai-model-search", async (req, res) => {
  const query = String(req.query.q || "").replaceAll("\0", "").trim().slice(0, 100);
  // Direct search links can show the current shop entry while the AI loads.
  const preview = query ? await Listing.find({ removed: { $ne: true } })
    .select("name slug price").lean().then(rows => findShopProduct(query, rows))
    .catch(() => null) : null;
  res.render("listing/search", {
    title: "AI Plant Search", query, preview,
    chatModel: OLLAMA_MODEL === "qwen3:8b" ? "Qwen3 8B" : OLLAMA_MODEL,
  });
});

app.get("/about", (req, res) => res.render("listing/about", { title: "Our story" }));

app.get("/plant-notes", (req, res) => res.render("listing/notes", { title: "Plant notes" }));

function manage(req, res, next) {
  if (res.locals.canManage) return next();
  if (!res.locals.member) return res.redirect(303, "/account/login");
  res.status(403).send("Only store staff can manage plants.");
}

app.get("/listings/new", manage, (req, res) => {
  res.render("listing/new", { title: "Add a plant", listing: {}, error: "" });
});

app.post("/listings", manage, async (req, res) => {
  const position = await Listing.countDocuments() + 1;
  const { listing, error } = parseListing(req.body, position);
  if (error) return res.status(400).render("listing/new", { title: "Add a plant", listing, error });

  try {
    const newListing = await Listing.create(listing);
    res.redirect(`/listings/${newListing.slug}`);
  } catch (err) {
    if (err.code === 11000) {
      return res.status(409).render("listing/new", {
        title: "Add a plant",
        listing,
        error: "That plant URL is already in use. Choose a different name or URL.",
      });
    }
    throw err;
  }
});

app.get("/listings", async (req, res) => {
  const plants = await Listing.find({ removed: { $ne: true } }).sort({ position: 1, _id: 1 });
  plants.sort((a, b) => Number(Boolean(b.sourceId)) - Number(Boolean(a.sourceId)));
  res.render("listing/index", { plants, title: "Shop plants" });
});

app.get("/plants/:id", async (req, res) => {
  const plant = await Listing.findOne({ sourceId: req.params.id, removed: { $ne: true } });
  if (!plant) return res.status(404).render("listing/not-found", { title: "Plant not found" });
  res.render("listing/product", { plant, title: plant.name });
});

app.get("/listings/:slug/edit", manage, async (req, res) => {
  const listing = await Listing.findOne({ slug: req.params.slug, removed: { $ne: true } });
  if (!listing) return res.status(404).render("listing/not-found", { title: "Plant not found" });
  res.render("listing/edit", { listing, title: `Edit ${listing.name}`, error: "" });
});

app.put("/listings/:slug", manage, async (req, res) => {
  const currentListing = await Listing.findOne({ slug: req.params.slug, removed: { $ne: true } });
  if (!currentListing) return res.status(404).render("listing/not-found", { title: "Plant not found" });

  const { listing, error } = parseListing(req.body, currentListing.position);
  if (error) {
    return res.status(400).render("listing/edit", {
      listing: { ...currentListing.toObject(), ...listing, slug: currentListing.slug },
      title: `Edit ${currentListing.name}`,
      error,
    });
  }

  try {
    const updatedListing = await Listing.findOneAndUpdate(
      { slug: req.params.slug, removed: { $ne: true } },
      listing,
      { new: true, runValidators: true },
    );
    res.redirect(`/listings/${updatedListing.slug}`);
  } catch (err) {
    if (err.code === 11000) {
      return res.status(409).render("listing/edit", {
        listing: { ...currentListing.toObject(), ...listing, slug: currentListing.slug },
        title: `Edit ${currentListing.name}`,
        error: "That plant URL is already in use. Choose a different name or URL.",
      });
    }
    throw err;
  }
});

app.delete("/listings/:slug", manage, async (req, res) => {
  const deletedListing = await Listing.findOneAndUpdate({ slug: req.params.slug, removed: { $ne: true } }, { removed: true });
  if (!deletedListing) return res.status(404).render("listing/not-found", { title: "Plant not found" });
  res.redirect("/listings");
});

app.get("/listings/:slug", async (req, res) => {
  const plant = await Listing.findOne({ slug: req.params.slug, removed: { $ne: true } });
  if (!plant) return res.status(404).render("listing/not-found", { title: "Plant not found" });
  res.render("listing/product", { plant, title: plant.name });
});

app.use((err, req, res, next) => {
  if (err instanceof LocationError) return res.status(err.status).json({ error: err.message });
  if (req.is("application/json")) return res.status(err.status || 500).json({ error: "The request could not be completed. Please try again." });
  console.error("Hirvagaar request failed:", err.message);
  res.status(500).send("Something went wrong while loading the plant shop.");
});

async function startAssistant() {
  if (!existsSync(AI_SCRIPT)) throw new Error(`AI server.py was not found in ${AI_DIR}. Set HIRVAGAAR_AI_DIR.`);
  const child = spawn(AI_PYTHON, [AI_SCRIPT], {
    cwd: AI_DIR,
    env: {
      ...process.env,
      HIRVAGAAR_WORKER_KEY: workerKey,
      HIRVAGAAR_DATA_DIR: __dirname,
      HIRVAGAAR_ENRICHED_DATA: path.join(AI_DIR, "ultimate_plant_data_enriched.csv"),
      HIRVAGAAR_AI_HOST: "127.0.0.1",
      HIRVAGAAR_AI_PORT: String(AI_PORT),
    },
    stdio: ["ignore", "inherit", "inherit"],
  });
  assistantProcess = child;
  child.on("error", error => console.error("Could not start the Research AI process:", error.message));
  child.on("exit", (code, signal) => {
    if (!shuttingDown) console.error(`Research AI stopped (code ${code ?? "none"}, signal ${signal ?? "none"}).`);
  });

  const deadline = Date.now() + 300000;
  while (Date.now() < deadline) {
    if (child.exitCode !== null || child.signalCode) throw new Error("The Research AI process stopped during startup.");
    try {
      const response = await fetch(`${AI_ORIGIN}/health`, { signal: AbortSignal.timeout(500) });
      if (response.ok) {
        const health = await response.json();
        if (health.service === "hirvagaar-ai" && health.status === "ok") {
          console.log(`Research AI is ready on the internal port ${AI_PORT}.`);
          return;
        }
      }
    } catch {}
    await delay(150);
  }
  child.kill("SIGTERM");
  throw new Error(`The Research AI did not become ready on port ${AI_PORT}.`);
}

async function ollamaTags() {
  try {
    const response = await fetch(`${OLLAMA_ORIGIN}/api/tags`, { signal: AbortSignal.timeout(1000) });
    return response.ok ? (await response.json()).models || [] : null;
  } catch { return null; }
}

async function waitForOllama(timeoutMs = 60000) {
  const deadline = Date.now() + timeoutMs;
  while (Date.now() < deadline) {
    if (ollamaProcess?.exitCode !== null && ollamaProcess?.exitCode !== undefined) throw new Error("Ollama exited during startup.");
    const tags = await ollamaTags();
    if (tags) return tags;
    await delay(500);
  }
  throw new Error("Ollama did not become ready on port 11434.");
}

function runOllama(args, timeoutMs = 600000) {
  return new Promise((resolve, reject) => {
    const child = spawn(OLLAMA_BIN, args, { stdio: ["ignore", "inherit", "inherit"] });
    const timer = setTimeout(() => { child.kill("SIGTERM"); reject(new Error(`ollama ${args[0]} timed out.`)); }, timeoutMs);
    child.once("error", error => { clearTimeout(timer); reject(error); });
    child.once("exit", code => { clearTimeout(timer); code === 0 ? resolve() : reject(new Error(`ollama ${args[0]} exited with code ${code}.`)); });
  });
}

async function startOllama() {
  let tags = await ollamaTags();
  if (!tags) {
    ollamaProcess = spawn(OLLAMA_BIN, ["serve"], { stdio: ["ignore", "inherit", "inherit"] });
    ownsOllamaProcess = true;
    ollamaProcess.once("error", error => console.error("Could not start Ollama:", error.message));
    tags = await waitForOllama();
  }
  const modelPresent = tags.some(model => model.name === OLLAMA_MODEL || model.name.startsWith(`${OLLAMA_MODEL}:`));
  if (!modelPresent) {
    console.log(`Downloading required Ollama model ${OLLAMA_MODEL}…`);
    await runOllama(["pull", OLLAMA_MODEL]);
  }
  const warmup = await fetch(`${OLLAMA_ORIGIN}/api/generate`, {
    method: "POST", headers: { "content-type": "application/json" },
    body: JSON.stringify({ model: OLLAMA_MODEL, prompt: " ", stream: false, keep_alive: "30m", options: { num_predict: 1 } }),
    signal: AbortSignal.timeout(180000),
  });
  if (!warmup.ok) throw new Error(`Ollama could not warm up ${OLLAMA_MODEL} (HTTP ${warmup.status}).`);
  await warmup.arrayBuffer();
  const encoder = process.env.HIRVAGAAR_EMBED_MODEL ?? "all-minilm";
  if (encoder) {
    try {
      if (!tags.some(m => m.name === encoder || m.name.startsWith(encoder + ":"))) {
        await runOllama(["pull", encoder]);
      }
      const response = await fetch("http://127.0.0.1:11434/api/embed", {
        method: "POST", headers: { "content-type": "application/json" },
        body: JSON.stringify({ model: encoder, input: "plant care", keep_alive: "30m" }),
        signal: AbortSignal.timeout(30000),
      });
      if (!response.ok) throw new Error("Embedding service returned " + response.status);
      await response.arrayBuffer();
    } catch (error) {
      console.warn("Semantic memory unavailable. Recent context still works.", error.message);
    }
  }
  console.log(`Ollama and ${OLLAMA_MODEL} are ready.`);
}

async function start() {
  await mongoose.connect(MONGO_URL);
  await Promise.all([ensureCatalog(), require("./models/order").init(), require("./models/account").init()]);
  await startOllama();
  await startAssistant();
  console.log("Connected to the Hirvagaar database.");
  expressServer = app.listen(PORT, () => console.log(`Hirvagaar is listening on port ${PORT}.`));
}

module.exports = app;
if (require.main === module) {
  process.once("SIGINT", shutdown);
  process.once("SIGTERM", shutdown);
  process.once("SIGUSR2", shutdown);
  start().catch((error) => {
  console.error("Could not start Hirvagaar. Check that MongoDB is available and MONGODB_URI is correct.", error);
  assistantProcess?.kill("SIGTERM");
  if (ownsOllamaProcess) ollamaProcess?.kill("SIGTERM");
  mongoose.disconnect();
  process.exitCode = 1;
  });
}

function parseListing(body, position) {
  const name = String(body.name || "").trim();
  const slugSource = String(body.slug || name).trim();
  const slug = slugSource.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "");
  const image = String(body.image || "").trim();
  const priceInput = String(body.price ?? "").trim();
  const categories = (Array.isArray(body.categories) ? body.categories : [body.categories])
    .filter((category) => ["easy", "low-light", "pet-friendly", "indoor", "flowers"].includes(category));
  const price = Number(priceInput);
  const allowedBackgrounds = ["sage", "peach", "lilac", "yellow", "mint", "rose"];
  const background = allowedBackgrounds.includes(body.background) ? body.background : "sage";
  const validImage = image.startsWith("/images/") && !image.startsWith("//")
    ? true
    : isSecureImageUrl(image);

  const listing = {
    category: body.category === "Tree" ? "Tree" : "Plant",
    storePickup: body.storePickup === "on",
    watering: String(body.watering || "").trim().slice(0, 100),
    potSuitability: String(body.potSuitability || "").trim().slice(0, 80),
    edible: body.edible === "yes" ? true : body.edible === "no" ? false : null,
    name: name.slice(0, 80),
    slug,
    tagline: String(body.tagline || "").trim().slice(0, 120),
    description: String(body.description || "").trim().slice(0, 1500),
    image,
    price,
    categories: [...new Set(categories)],
    careNote: String(body.careNote || "").trim().slice(0, 140),
    badge: String(body.badge || "NEW ARRIVAL").trim().slice(0, 40),
    background,
    position,
  };

  if (!listing.name || !listing.slug || !listing.tagline || !listing.description) {
    return { listing, error: "Add a name, URL, short description, and plant details." };
  }
  if (!priceInput || !Number.isFinite(price) || price < 0) {
    return { listing, error: "Enter a valid price of zero or more." };
  }
  if (image && !validImage) {
    return { listing, error: "Use an HTTPS image URL or a local path beginning with /images/." };
  }
  if (!listing.careNote) {
    return { listing, error: "Add a short plant-care note." };
  }

  return { listing, error: "" };
}

function isSecureImageUrl(value) {
  try {
    return new URL(value).protocol === "https:";
  } catch {
    return false;
  }
}
