(() => {
  const form = document.querySelector(".plant-query");
  const input = form.elements.q;
  const results = document.getElementById("search-results");
  const backButton = document.querySelector(".search-back");
  let pending;

  const make = (tag, className, text) => {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text != null) node.textContent = String(text);
    return node;
  };
  const httpsUrl = value => {
    try { const url = new URL(value); return url.protocol === "https:" ? url.href : ""; }
    catch { return ""; }
  };
  const imageUrl = value => value && (value.startsWith("/images/") || httpsUrl(value)) ? value : "";

  function addAnswer(container, answer) {
    if (!answer) return;
    const box = make("section", "local-assistant");
    box.append(make("p", "assistant-label", "AI answer"));
    const body = make("p", "assistant-copy", answer.replace(/\*\*(.*?)\*\*/g, "$1").replace(/^#{1,6}\s+/gm, ""));
    body.style.whiteSpace = "pre-wrap";
    box.append(body);
    container.append(box);
  }

  function addProductLink(parent, product) {
    if (!product?.slug) return;
    const link = make("a", "shop-result");
    link.href = `/listings/${encodeURIComponent(product.slug)}`;
    link.textContent = `View ${product.name || "product"} details${product.price != null ? ` · ₹${Number(product.price).toLocaleString("en-IN")}` : ""} ↗`;
    parent.append(link);
  }

  function addPlantCard(parent, plant) {
    if (!plant) return;
    const card = make("article", "plant-result plant-record");
    const identity = make("div", "plant-identity");
    const details = make("div", "plant-notes");
    identity.append(make("h2", "", plant.name || "Plant details"));
    showPlantGallery(identity, plant, make, imageUrl, httpsUrl);
    if (plant.overview) {
      const overview = make("div", "catalog-overview");
      for (const [heading, content] of Object.entries(plant.overview)) {
        const section = make("section");
        section.append(make("h3", "", heading), make("p", "", content));
        overview.append(section);
      }
      details.append(overview);
    }
    const raw = make("details", "catalog-records");
    raw.append(make("summary", "", "Full plant records and sources"));
    if (plant.catalog?.source) raw.append(make("p", "", plant.catalog.source));
    const type = [...new Set([plant.category, plant.entity_kind, plant.group_name].filter(value => value && value !== "Unknown"))];
    if (type.length) raw.append(make("p", "plant-category", type.join(" · ")));
    if (plant.description) raw.append(make("p", "", plant.description));
    const facts = [
      ["Record ID", plant.record_id],
      ["Local names", plant.local_names],
      ["Suitable soil", plant.soil],
      ["Growing season", plant.growing_season],
      ["Height", plant.height],
      ["Soil pH", plant.soil_ph_class],
      ["Fruiting", plant.is_fruiting, true],
      ["Suitable soil", plant.qwen_suitable_soil, true],
      ["Growing season", plant.qwen_growing_season, true],
      ["Height", plant.qwen_height_estimate, true],
      ["Soil pH", plant.qwen_soil_ph_class, true],
      ["Model-inferred fields", plant.inferred_fields?.replace(/[\[\]"]/g, "").replaceAll("_", " ")],
      ["Watering", plant.watering, true],
      ["Region", plant.region, false],
    ].filter(([, value]) => value && value !== "Unknown");
    if (facts.length) {
      const list = make("dl");
      for (const [label, value, estimated] of facts) {
        list.append(make("dt", "", label + (estimated ? " · estimate" : "")));
        list.append(make("dd", "", value));
      }
      raw.append(list);
    }
    for (const [source, rows] of Object.entries(plant.sections || {})) {
      const section = make("details", "plant-source");
      section.open = rows.length < 10 && !["Workbook photographs", "Wikimedia Commons", "Image credits"].includes(source);
      section.append(make("summary", "", source + (rows.length > 1 ? " (" + rows.length + ")" : "")));
      for (const row of rows) {
        const list = make("dl");
        for (const [label, value] of Object.entries(row)) {
          const title = label === "Herbal properties" ? "Traditional uses · unverified" : label;
          const dd = make("dd");
          const href = httpsUrl(value);
          if (href) {
            const link = make("a", "", title);
            link.href = href;
            link.target = "_blank";
            link.rel = "noopener noreferrer";
            dd.append(link);
          } else dd.textContent = value;
          list.append(make("dt", "", title), dd);
        }
        section.append(list);
      }
      raw.append(section);
    }
    if (raw.childElementCount > 1) details.append(raw);
    card.append(identity, details);
    parent.append(card);
  }

  function addShopProduct(parent, product) {
    if (!product?.slug) return;
    const card = make("article", "plant-result shop-product-result");
    const identity = make("div", "plant-identity");
    const details = make("div", "plant-notes");
    identity.append(make("p", "plant-category", "Shop product"), make("h2", "", product.name || "Shop product"));
    const image = imageUrl(product.image);
    if (image) { const img = make("img"); img.src = image; img.alt = product.name || "Plant"; img.loading = "lazy"; img.onerror = () => img.remove(); identity.append(img); }
    if (product.tagline) details.append(make("p", "", product.tagline));
    if (product.price != null) details.append(make("p", "product-price", `₹${Number(product.price).toLocaleString("en-IN")}`));
    if (product.description) details.append(make("p", "", product.description));
    for (const [label, value] of [["Product ID", product.sourceId], ["Category", product.category],
      ["Collections", product.categories?.join(", ")], ["Badge", product.badge],
      ["Benefits", product.benefits?.join(" · ")],
      ["Store pickup", product.storePickup == null ? "" : product.storePickup ? "Available" : "Unavailable"],
      ["Edible (catalog flag)", product.edible == null ? "" : product.edible ? "Yes" : "No"],
      ["Watering", product.watering], ["Pot suitability", product.potSuitability], ["Care note", product.careNote]]) {
      if (value) details.append(make("p", "", `${label}: ${value}`));
    }
    addProductLink(details, product);
    card.append(identity, details);
    parent.append(card);
  }

  function render(payload) {
    const cards = [payload.plant_card, ...(payload.additional_cards || [])].filter(Boolean);
    for (const card of cards) addPlantCard(results, card);
    const answer = make("div", "answer-slot");
    results.append(answer);
    if (!payload.plant_card?.overview) addAnswer(answer, payload.answer);
    if (payload.memory?.recall_tier) {
      const panel = make("div", "recall-feedback");
      panel.setAttribute("aria-live", "polite");
      const message = make("span", "", "Did I recall the right plant?");
      panel.append(message);
      for (const helpful of [true, false]) {
        const button = make("button", "", helpful ? "Yes" : "No");
        button.type = "button";
        button.onclick = async () => {
          const controls = panel.querySelectorAll("button");
          controls.forEach(b => b.disabled = true);
          try {
            const response = await fetch("/api/memory/feedback", {
              method: "POST", headers: { "content-type": "application/json" },
              body: JSON.stringify({ turn: payload.memory.turn, helpful }),
            });
            if (!response.ok) throw new Error();
            panel.replaceChildren(make("span", "", helpful ? "Feedback saved." : "Feedback saved. Enter the plant name to correct the search."));
          } catch {
            message.textContent = "Could not save feedback.";
            controls.forEach(b => b.disabled = false);
          }
        };
        panel.append(button);
      }
      results.append(panel);
    }
    const products = new Map();
    for (const product of [...cards.map(card => card.shop_product), payload.shop_product]) {
      if (product?.slug) products.set(product.slug, product);
    }
    for (const product of products.values()) addShopProduct(results, product);
  }

  backButton.addEventListener("click", () => {
    if (history.length > 1) history.back();
    else location.assign("/home");
  });

  async function display(url, push = true) {
    pending?.abort();
    const query = url.searchParams.get("q")?.trim() || "";
    if (push && url.href !== location.href) history.pushState(null, "", url);
    input.value = query; input.blur();
    document.body.classList.toggle("search-landing", !query);
    document.body.classList.toggle("search-active", !!query);
    window.scrollTo({ top: 0, behavior: "instant" }); results.replaceChildren();
    if (!query) return;
    const request = pending = new AbortController();
    const options = {
      method: "POST", headers: { "content-type": "application/json" }, signal: request.signal,
      body: JSON.stringify({ question: query }),
    };
    try {
      const response = await fetch("/api/chat", options);
      const payload = await response.json();
      if (!response.ok) throw new Error(payload.error || "The plant assistant could not answer.");
      if (request.signal.aborted) return;
      render(payload);
    } catch (error) {
      if (!request.signal.aborted) {
        const alert = make("p", "search-error", error.message || "Search unavailable. Please try again.");
        alert.setAttribute("role", "alert");
        results.append(alert);
      }
    }
  }

  form.addEventListener("submit", event => {
    event.preventDefault();
    const url = new URL(form.action, location.origin);
    const query = input.value.trim();
    if (query) url.searchParams.set("q", query);
    display(url);
  });
  results.addEventListener("click", event => {
    const link = event.target.closest("a[data-clear]");
    if (!link) return;
    event.preventDefault(); display(new URL(link.href));
  });
  window.addEventListener("popstate", () => display(new URL(location.href), false));
  if (new URLSearchParams(location.search).has("q")) display(new URL(location.href), false);
})();
