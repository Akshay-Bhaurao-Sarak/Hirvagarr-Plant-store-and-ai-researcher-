const test = require("node:test");
const assert = require("node:assert/strict");
const {plantPhotos} = require("../public/js/plant-image");
const valid = value => value?.startsWith("/") || value?.startsWith("https://") ? value : "";

test("gallery includes each source, preserves credits and removes duplicate URLs", () => {
  const photos = plantPhotos({
    wikimedia_thumb_url: "https://thumb.wikimedia.org/mango.jpg",
    wikimedia_original_url: "https://upload.wikimedia.org/mango.jpg",
    wikimedia_credit: "Photographer", wikimedia_license: "CC BY",
    images: [{src: "/images/mango.jpg"}, {src: "/images/mango.jpg"}, {src: "javascript:alert()"}],
    shop_product: {image: "/images/product.jpg"}
  }, valid);
  assert.equal(photos.length, 3);
  assert.equal(photos[0].author, "Photographer");
  assert.equal(photos[0].license, "CC BY");
  assert.equal(photos[1].src, "/images/mango.jpg");
});
