const collections = {
  2: "https://belleze.com/collections/2-piece-modular-sideboards",
  3: "https://belleze.com/collections/3-piece-modular-sideboards",
  4: "https://belleze.com/collections/4-piece-modular-sideboards"
};

// Static prototype prices only. Replace with Shopify Liquid product pricing
// from product handles before production; do not use front-end JSON requests
// as the default production price source.
const products = {
  2: [
    {
      title: "Jagger Fluted 3-Drawer Dressers (2-Piece)",
      price: "$509.99",
      label: "Jagger pick",
      note: "Strong choice for compact walls that need concealed drawer storage.",
      url: "https://belleze.com/products/jagger-set-of-2-fluted-modular-sideboard-cabinet-with-3-drawers",
      image: "https://belleze.com/cdn/shop/files/014-HG-41312-CAM_03.jpg?v=1776737931&width=800",
      alt: "Jagger two piece fluted modular sideboard"
    },
    {
      title: "Jagger Arched Glass Door Modular Sideboards (Set of 2)",
      price: "$509.99",
      label: "Glass door",
      note: "Works well when you want lighter visual storage and display.",
      url: "https://belleze.com/products/jagger-set-of-2-modular-sideboards-with-arched-glass-doors-and-adjustable-shelves",
      image: "https://belleze.com/cdn/shop/files/014-HG-42011-CAM_11d.jpg?v=1768889057&width=800",
      alt: "Jagger two piece glass door sideboard"
    },
    {
      title: "Bijou Arched Wood Doors Modular Sideboards (Set of 2)",
      price: "$509.99",
      label: "Wood door",
      note: "Good for softer, closed storage in living rooms or entryways.",
      url: "https://belleze.com/products/bijou-arched-wood-doors-modular-sideboards-set-of-2",
      image: "https://belleze.com/cdn/shop/files/014-HG-42016-CAM_07d.jpg?v=1774337641&width=800",
      alt: "Bijou two piece arched wood sideboard"
    },
    {
      title: "33\" Arched Fluted Door Modular Sideboards (Set of 2)",
      price: "$469.99",
      label: "Fluted front",
      note: "A compact fluted option for smaller storage walls.",
      url: "https://belleze.com/products/belleze-set-of-2-33-modular-sideboards-with-arched-fluted-doors",
      image: "https://belleze.com/cdn/shop/files/014-HG-42007-CAB_04d_3039689a-54c3-4893-9c5c-8806ff8a4867.jpg?v=1764914767&width=800",
      alt: "Two piece arched fluted modular sideboard"
    }
  ],
  3: [
    {
      title: "33\" Arched Fluted Door Modular Sideboards (Set of 3)",
      price: "$789.99",
      label: "Fluted front",
      note: "A balanced storage wall for dining rooms and medium living rooms.",
      url: "https://belleze.com/products/belleze-set-of-3-33-modular-sideboards-with-arched-fluted-doors",
      image: "https://belleze.com/cdn/shop/files/014-HG-42007-CAM_05d_74cdf93f-8d7f-4525-a2fa-c3a9cd99746d.jpg?v=1764916056&width=800",
      alt: "Three piece arched fluted modular sideboard"
    },
    {
      title: "Jagger Modern Modular Buffet Cabinet Set (3-Piece)",
      price: "$779.99",
      label: "Jagger pick",
      note: "Best middle option when you want varied storage and a composed buffet look.",
      url: "https://belleze.com/products/jagger-3-piece-modular-sideboard-buffet-with-2-glass-cabinets-and-1-drawer-buffet-cabinet",
      image: "https://belleze.com/cdn/shop/files/014-HG-40011_41312-CAM_01.jpg?v=1763020178&width=800",
      alt: "Jagger three piece modular buffet cabinet"
    },
    {
      title: "Jagger Glass Door Modular Sideboard Cabinet System (3-Piece)",
      price: "$759.99",
      label: "Glass door",
      note: "Good for rooms where display storage should feel lighter.",
      url: "https://belleze.com/products/jagger-set-of-3-modular-sideboards-with-arched-glass-doors-and-adjustable-shelves",
      image: "https://belleze.com/cdn/shop/files/014-HG-42011-EB_12d.jpg?v=1768356679&width=800",
      alt: "Jagger three piece glass door sideboard"
    },
    {
      title: "Bijou Arched Wood Doors Modular Sideboards (Set of 3)",
      price: "$759.99",
      label: "Wood door",
      note: "Best for closed storage with a softer arched profile.",
      url: "https://belleze.com/products/bijou-arched-wood-doors-modular-sideboards-set-of-3",
      image: "https://belleze.com/cdn/shop/files/014-HG-42016-EB_10d.jpg?v=1774338236&width=800",
      alt: "Bijou three piece arched wood sideboard"
    }
  ],
  4: [
    {
      title: "Jagger Fluted 3-Drawer Dressers (4-Piece)",
      price: "$999.99",
      label: "Jagger pick",
      note: "Strong long-wall option with repeated drawer storage.",
      url: "https://belleze.com/products/jagger-set-of-4-fluted-modular-sideboard-cabinet-with-3-drawers",
      image: "https://belleze.com/cdn/shop/files/014-HG-41312-CAM_14_613978f4-a623-4b4e-8540-c4481d93f5e8.jpg?v=1768376165&width=800",
      alt: "Jagger four piece fluted modular sideboard"
    },
    {
      title: "Bijou Modern Modular Media Console Set (4-Piece)",
      price: "$1,039.99",
      label: "Media-friendly",
      note: "Works when the wall needs storage and a broader media-console effect.",
      url: "https://belleze.com/products/bijou-modular-sideboard-cabinet-4-piece",
      image: "https://belleze.com/cdn/shop/files/014-HG-42016-C_1B2C_01d.jpg?v=1778220138&width=800",
      alt: "Bijou four piece modular media console"
    },
    {
      title: "Jagger Arched Glass Door Modular Sideboards (Set of 4)",
      price: "$999.99",
      label: "Glass door",
      note: "Long-wall storage with a lighter, display-friendly look.",
      url: "https://belleze.com/products/jagger-set-of-4-modular-sideboards-with-arched-glass-doors-and-adjustable-shelves",
      image: "https://belleze.com/cdn/shop/files/014-HG-42011-EB_39d.jpg?v=1770617983&width=800",
      alt: "Jagger four piece glass door sideboard"
    },
    {
      title: "33\" Arched Fluted Door Modular Sideboards (Set of 4)",
      price: "$1,039.99",
      label: "Fluted front",
      note: "Strongest fluted setup for larger dining or living room walls.",
      url: "https://belleze.com/products/belleze-set-of-4-33-modular-sideboards-with-arched-fluted-doors",
      image: "https://belleze.com/cdn/shop/files/014-HG-42007-CAM_03d_8e5ccf12-4a6f-4444-9038-17dc67db94ff.jpg?v=1764915972&width=800",
      alt: "Four piece arched fluted modular sideboard"
    }
  ]
};

const layoutFeatures = {
  2: {
    title: "The Compact Wall Edit",
    copy: "A focused sideboard layout for entryways, apartments, and shorter storage walls.",
    cta: "Shop 2-Piece Sets",
    image: "https://cdn.shopify.com/s/files/1/0571/8428/8845/files/500kb-7_e7c9194b-03cf-4580-afd3-09cb8ba9e612.jpg?v=1780553783&width=1680"
  },
  3: {
    title: "The Balanced Room Edit",
    copy: "A middle-size layout with enough storage presence for dining rooms and everyday living spaces.",
    cta: "Shop 3-Piece Sets",
    image: "https://cdn.shopify.com/s/files/1/0571/8428/8845/files/500kb-3_67c2a55e-0392-4d00-8e1c-ead356e9dd13.jpg?v=1780545219&width=1680"
  },
  4: {
    title: "The Long Wall Edit",
    copy: "A wider modular run for open layouts, large rooms, and maximum surface storage.",
    cta: "Shop 4-Piece Sets",
    image: "https://cdn.shopify.com/s/files/1/0571/8428/8845/files/500kb-7_e7c9194b-03cf-4580-afd3-09cb8ba9e612.jpg?v=1780553783&width=1680"
  }
};

const panels = document.querySelector("#product-panels");
const tabButtons = Array.from(document.querySelectorAll(".tab-button"));

function productCard(product, collectionUrl) {
  return `
    <article class="product-card">
      <img src="${product.image}" alt="${product.alt}" loading="lazy">
      <div class="product-body">
        <span class="product-label">${product.label}</span>
        <h3>${product.title}</h3>
        <p class="price">${product.price}</p>
        <p>${product.note}</p>
        <a class="primary-link" href="${product.url}" target="_blank" rel="noopener">View Product</a>
      </div>
    </article>
  `;
}

function renderProducts(activeTab = "3") {
  panels.innerHTML = Object.keys(products)
    .map((key) => {
      const isActive = key === activeTab;
      const cards = products[key].map((product) => productCard(product, collections[key])).join("");
      const feature = layoutFeatures[key];
      return `
        <section
          class="product-panel"
          id="panel-${key}"
          role="tabpanel"
          aria-labelledby="tab-${key}"
          ${isActive ? "" : "hidden"}
        >
          <div class="layout-feature">
            <img src="${feature.image}" alt="" loading="lazy" aria-hidden="true">
            <div class="layout-feature-copy">
              <h3>${feature.title}</h3>
              <p>${feature.copy}</p>
              <a href="${collections[key]}" target="_blank" rel="noopener">${feature.cta}</a>
            </div>
          </div>
          <div class="product-grid">${cards}</div>
        </section>
      `;
    })
    .join("");
}

function activateTab(tab) {
  tabButtons.forEach((button) => {
    const isActive = button.dataset.tab === tab;
    button.classList.toggle("is-active", isActive);
    button.setAttribute("aria-selected", String(isActive));
  });

  document.querySelectorAll(".product-panel").forEach((panel) => {
    panel.hidden = panel.id !== `panel-${tab}`;
  });
}

renderProducts("3");

tabButtons.forEach((button) => {
  button.addEventListener("click", () => activateTab(button.dataset.tab));
  button.addEventListener("keydown", (event) => {
    const current = tabButtons.indexOf(button);
    let next = current;

    if (event.key === "ArrowRight") next = (current + 1) % tabButtons.length;
    if (event.key === "ArrowLeft") next = (current - 1 + tabButtons.length) % tabButtons.length;

    if (next !== current) {
      event.preventDefault();
      tabButtons[next].focus();
      activateTab(tabButtons[next].dataset.tab);
    }
  });
});

document.querySelectorAll(".faq-item button").forEach((button) => {
  button.addEventListener("click", () => {
    const item = button.closest(".faq-item");
    const isOpen = item.classList.toggle("is-open");
    button.setAttribute("aria-expanded", String(isOpen));
  });
});
