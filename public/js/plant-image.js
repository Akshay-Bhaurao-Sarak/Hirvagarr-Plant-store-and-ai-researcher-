function plantPhotos(plant, imageUrl) {
  const wiki = {
    src: plant.wikimedia_thumb_url || plant.wikimedia_original_url,
    original: plant.wikimedia_original_url, author: plant.wikimedia_credit,
    source: plant.wikimedia_page_url, license: plant.wikimedia_license,
  };
  const photos = new Map();
  for (const item of [wiki, ...(plant.images || []), { src: plant.shop_product?.image, author: "Shop catalog" }]) {
    const src = imageUrl(item.src);
    if (!src || photos.has(src)) continue;
    photos.set(src, { ...item, src });
  }
  return [...photos.values()];
}

function showPlantGallery(parent, plant, make, imageUrl, httpsUrl) {
  const photos = plantPhotos(plant, imageUrl);
  if (!photos.length) return;
  const gallery = make("section", "plant-gallery");
  gallery.setAttribute("aria-label", plant.name + " photos");
  const figure = make("figure");
  figure.setAttribute("aria-live", "polite");
  let index = 0;
  function arrow(direction, label) {
    const button = make("button", "gallery-arrow");
    button.type = "button";
    button.setAttribute("aria-label", label);
    button.onclick = () => {
      index = (index + direction + photos.length) % photos.length;
      draw(direction);
    };
    return button;
  }
  const left = arrow(-1, "Previous photo");
  const right = arrow(1, "Next photo");
  gallery.append(left, figure, right);
  parent.append(gallery);

  function draw(direction) {
    left.hidden = right.hidden = photos.length < 2;
    const photo = photos[index];
    const link = make("a", "gallery-frame");
    link.href = imageUrl(photo.original) || photo.src;
    link.target = "_blank";
    link.rel = "noopener noreferrer";
    const img = make("img");
    img.alt = plant.name + (photo.label ? " · " + photo.label : "");
    img.onerror = () => {
      // Ignore responses from photos the user already navigated past.
      if (figure.firstChild !== link) return;
      if (link.href !== img.src) {
        img.src = link.href;
        return;
      }
      photos.splice(index, 1);
      if (!photos.length) return gallery.remove();
      index = (index + (direction < 0 ? -1 : 0) + photos.length) % photos.length;
      draw(direction);
    };
    link.append(img);
    const caption = make("figcaption", "image-credit");
    const source = httpsUrl(photo.source);
    const credit = make(source ? "a" : "span", "", photo.author || photo.label || "Image source");
    if (source) {
      credit.href = source;
      credit.target = "_blank";
      credit.rel = "noopener noreferrer";
    }
    caption.append(credit);
    if (photo.license && !photo.author?.includes(photo.license)) caption.append(" · " + photo.license);
    figure.replaceChildren(link, caption);
    img.src = photo.src;
  }
  draw(1);
}

if (typeof module !== "undefined") module.exports = { plantPhotos, showPlantGallery };
