const varieties = require("./apple-varieties.json");
const media = require("./plant-media.json");
const extension = "https://extension.umn.edu/garden-and-home/yard-and-garden/gardening-in-minnesota/growing-";

function picture(id, label) {
  return { ...media[id], src: "/images/library/" + id + ".jpg", label };
}

function appleProfile(name) {
  const key = name.toLowerCase().replace(/ apple$/, "").replaceAll("'", "").replaceAll(" ", "-").replace("macintosh", "mcintosh");
  const variety = varieties[key];
  const crab = key === "dolgo" || key === "candied-apple-flowering-crab";
  const fruit = ({ zestar: "zestar-apple", "golden-delicious": "golden-on-tree" })[key] || key;
  const photos = [];
  if (!crab) {
    photos.push(media[fruit] ? picture(fruit, ["lodi", "golden-russet"].includes(key) ? "Fruit illustration" : "Variety fruit")
      : picture("appleTree", "Example apple fruit"));
  }
  photos.push(picture("apple-tree-full", "Example apple tree"));
  const sources = {
    "Apple care · UMN": extension + "apples",
    "Indian growing conditions · NHB": "https://www.nhb.gov.in/report_files/apple/APPLE.htm"
  };
  let pollination = "Specific fertility unverified. Check for a compatible apple or crabapple flowering at the same time.";
  if (variety) sources["Variety · Orange Pippin"] = "https://www.orangepippin.com/varieties/apples/" + key;
  if (variety?.group) {
    const partner = variety.triploid
      ? "Triploid and a poor pollen donor. Plant with two fertile, compatible apple varieties that bloom together so all three can crop."
      : variety.fertility === "Self-fertile" ? "Can set fruit alone. Another compatible apple blooming nearby can improve yield."
      : variety.fertility === "Partially self-fertile" ? "Can set some fruit alone. For a better crop, add a compatible apple with overlapping bloom."
      : "Needs pollen from a different, compatible apple or crabapple flowering at the same time.";
    pollination = variety.fertility + ". " + partner + " Orange Pippin flowering group " + variety.group + ".";
  }
  const facts = {
    Harvest: crab ? "Crabapple · flowers and small fruit on branches. Food use unverified here." : "Fruit on branches. Bees carry pollen between blossoms, then fertilized flowers develop into apples.",
    Pollination: pollination,
    Uses: variety?.uses?.filter(use => use !== "Dual purpose").join(" · "),
    "Weekly water": "About 25 mm including rain during active growth. Water deeply if the soil is drying out. Adjust for tree age and drainage.",
    Temperature: "21–24 °C during growth in Himalayan orchards. Winter chill requirements vary by cultivar.",
    Soil: "Well-drained soil, pH 6–7. Avoid standing water.",
    Sunlight: "At least 8 hours of direct sun daily.",
    Fertilizer: "Check soil nutrients and annual shoot growth first. The variety name alone cannot determine an NPK dose."
  };
  return { photos, facts, sources, note: "General apple care · check local climate and rootstock before planting." };
}

const weekly = "About 25 mm per week including rainfall for garden beds. Check soil moisture more often in hot weather or sandy soil.";
const crops = {
  Carrot: {
    pictures: [["carrot", "Taproot"], ["carrotTree", "Seedlings"]],
    Harvest: "The underground taproot thickens in the first season. Harvest before flowering for fresh eating, cooking or juice.",
    Temperature: "Cool season. Hot soil can reduce root quality.",
    Soil: "Deep, loose, stone-free sandy loam with good drainage.",
    "Weekly water": weekly,
    sources: { "UMN Extension": extension + "carrots-and-parsnips" }
  },
  Potato: {
    pictures: [["potato", "Tubers"]],
    Harvest: "Underground stems swell into tubers for cooking. Grow from certified seed potatoes. Flower pollination is unnecessary for tuber formation.",
    Temperature: "Cool season. Hot soil slows tuber formation.",
    Soil: "Loose, slightly acidic, well-drained soil. Hill soil over forming tubers to exclude light.",
    "Weekly water": weekly,
    sources: { "UMN Extension": extension + "potatoes" }
  },
  "Tomato Plant": {
    pictures: [["tomato", "Fruit"], ["tomatoTree", "On the vine"]],
    Harvest: "Fruit develops in clusters above ground. Use ripe tomatoes fresh, cooked or juiced.",
    Pollination: "Flowers are self-fertile. Wind or buzzing bees help release pollen.",
    Temperature: "Warm season. Transplant after frost when nights stay above 10 °C.",
    Soil: "Well-drained soil rich in organic matter, pH 6–7.",
    "Weekly water": weekly,
    sources: { "UMN Extension": extension + "tomatoes" }
  },
  Sugarcane: {
    pictures: [["cane", "Cut stems"], ["caneTree", "Growing cane"]],
    Harvest: "Above-ground stems store sugar. Crush mature stalks for juice, jaggery or sugar. New shoots grow from buds on stem cuttings.",
    Temperature: "Warm, frost-free conditions for active growth.",
    Soil: "Deep, well-drained soil with good moisture retention.",
    Watering: "Demand peaks during stem elongation and falls during ripening. Adjust irrigation for rain and crop stage.",
    sources: { "Sugarcane cultivation": "https://www.intelligentsia-international.org/DOE2012/7_internal_presentations/III_DOE_702_Gomes_101005.pdf" }
  },
  "Tea Plant": {
    pictures: [["tea", "Shoot tip"], ["tea-plant", "Tea plant"]],
    Harvest: "Pluck young leaves and buds from new shoots. Processing produces different teas for brewing. No fruit set is required.",
    Temperature: "20–27 °C",
    Soil: "Organic-rich, well-drained acidic soil, pH 4.5–5.5.",
    Watering: "Keep evenly moist. Check rainfall and soil moisture during dry spells.",
    sources: { "Tamil Nadu Agricultural University": "https://agritech.tnau.ac.in/horticulture/horti_plantation%20crops_tea.html" }
  }
};
const produce = new Map([
  ["Mango", ["whole-mango", "Fruit on branches · fresh, pickled or blended into drinks."]],
  ["Guava", ["guava", "Fruit on branches · fresh fruit, juice or jelly."]],
  ["Banana", ["banana", "Fruit in bunches · eaten fresh or cooked, depending on the variety."]],
  ["Lemon", ["lemon", "Fruit on branches · juice and zest for drinks and cooking."]],
  ["Orange", ["sweet-orange", "Fruit on branches · fresh segments or juice."]],
  ["Pomegranate", ["whole-pomegranate", "Fruit on branches · juicy arils eaten fresh or pressed for juice."]],
  ["pineapple guava", ["feijoa-sellowiana", "Fruit on a shrub · scoop out ripe pulp for eating fresh."]]
]);

module.exports = function plantProfile(record) {
  const name = record.common_name || "";
  if (name === "Apple") return appleProfile(name);
  if (record.scientific_name?.startsWith("Malus '") && name.includes("Apple")) return appleProfile(name);
  if (Object.hasOwn(crops, name)) {
    const { pictures, sources, ...facts } = crops[name];
    return { photos: pictures.map(args => picture(...args)), facts, sources };
  }
  const key = name.replace(/ (Tree|Plant)$/, "");
  const fruit = produce.get(key);
  const photos = fruit ? [picture(fruit[0], "Fruit")] : [];
  const src = record.photo ? "/images/" + encodeURIComponent(record.photo) : record.product?.image;
  if (key === "Orange") photos.push(picture("orange-tree", "Orange tree"));
  else if (src) photos.push({ src, label: name });
  return { photos, facts: { Harvest: fruit?.[1] }, sources: {} };
};
