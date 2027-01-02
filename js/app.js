/* ==========================================================================
   Places & Pieces — Client-Side Renderer (GitHub Pages Static Compatible)
   ========================================================================== */

(() => {
  "use strict";

  const escapeHtml = (value) => {
    if (value === null || value === undefined) return "";
    return String(value)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  };

  const formatDate = (isoDate, fallbackDisplay) => {
    if (fallbackDisplay) return fallbackDisplay;
    if (!isoDate) return "";
    const parts = String(isoDate).split("-").map(Number);
    if (parts.length === 3 && !parts.some(Number.isNaN)) {
      const dt = new Date(parts[0], parts[1] - 1, parts[2]);
      return dt.toLocaleDateString("en-US", {
        year: "numeric",
        month: "short",
        day: "numeric",
      });
    }
    return isoDate;
  };

  const resolveMediaPath = (slug, src) => {
    if (!src) return "";
    if (/^(https?:)?\/\//i.test(src) || src.startsWith("places/") || src.startsWith("./places/")) {
      return src;
    }
    return `places/${encodeURIComponent(slug)}/${src.replace(/^\.?\//, "")}`;
  };

  const fetchJson = async (url) => {
    const response = await fetch(url, { cache: "no-cache" });
    if (!response.ok) {
      throw new Error(`HTTP ${response.status} while loading ${url}`);
    }
    return response.json();
  };

  /* ------------------------------------------------------------------------
     Theme Controller (Light / Dark Archival Field Dossier)
     ------------------------------------------------------------------------ */

  const initThemeToggle = () => {
    const STORAGE_KEY = "places-pieces-theme";
    const toggleBtn = document.getElementById("theme-toggle");
    const root = document.documentElement;
    const mediaQuery = window.matchMedia ? window.matchMedia("(prefers-color-scheme: dark)") : null;

    const getStoredTheme = () => {
      try {
        const val = localStorage.getItem(STORAGE_KEY);
        return val === "dark" || val === "light" ? val : null;
      } catch {
        return null;
      }
    };

    const resolveInitialTheme = () => {
      const stored = getStoredTheme();
      if (stored) return stored;
      return mediaQuery && mediaQuery.matches ? "dark" : "light";
    };

    const applyTheme = (theme, persist = false) => {
      const resolved = theme === "dark" ? "dark" : "light";
      root.setAttribute("data-theme", resolved);

      if (toggleBtn) {
        const isDark = resolved === "dark";
        toggleBtn.setAttribute("aria-checked", String(isDark));
        toggleBtn.setAttribute("aria-label", isDark ? "Switch to light mode" : "Switch to dark mode");
        toggleBtn.setAttribute("title", isDark ? "Switch to light mode" : "Switch to dark mode");
      }

      if (persist) {
        try {
          localStorage.setItem(STORAGE_KEY, resolved);
        } catch {
          // Ignore storage quota or private mode restrictions
        }
      }
    };

    applyTheme(resolveInitialTheme(), false);

    if (toggleBtn) {
      toggleBtn.addEventListener("click", () => {
        const current = root.getAttribute("data-theme") === "dark" ? "dark" : "light";
        applyTheme(current === "dark" ? "light" : "dark", true);
      });
    }

    if (mediaQuery && typeof mediaQuery.addEventListener === "function") {
      mediaQuery.addEventListener("change", (event) => {
        if (!getStoredTheme()) {
          applyTheme(event.matches ? "dark" : "light", false);
        }
      });
    }
  };

  /* ------------------------------------------------------------------------
     Lightbox Controller (Place Page)
     ------------------------------------------------------------------------ */

  const lightbox = (() => {
    let items = [];
    let currentIndex = 0;

    const el = document.getElementById("lightbox");
    const imgEl = document.getElementById("lightbox-img");
    const capEl = document.getElementById("lightbox-caption");
    const closeBtn = document.getElementById("lightbox-close");
    const prevBtn = document.getElementById("lightbox-prev");
    const nextBtn = document.getElementById("lightbox-next");

    if (!el) return { open: () => {} };

    const render = () => {
      const current = items[currentIndex];
      if (!current) return;
      imgEl.src = current.src;
      imgEl.alt = current.alt || "";
      capEl.textContent = current.caption || "";
      capEl.classList.toggle("hidden", !current.caption);
      const multiple = items.length > 1;
      prevBtn.classList.toggle("hidden", !multiple);
      nextBtn.classList.toggle("hidden", !multiple);
    };

    const close = () => {
      el.classList.add("hidden");
      document.body.style.overflow = "";
    };

    const step = (delta) => {
      if (items.length <= 1) return;
      currentIndex = (currentIndex + delta + items.length) % items.length;
      render();
    };

    closeBtn.addEventListener("click", close);
    prevBtn.addEventListener("click", () => step(-1));
    nextBtn.addEventListener("click", () => step(1));

    el.addEventListener("click", (event) => {
      if (event.target === el) close();
    });

    document.addEventListener("keydown", (event) => {
      if (el.classList.contains("hidden")) return;
      if (event.key === "Escape") close();
      if (event.key === "ArrowLeft") step(-1);
      if (event.key === "ArrowRight") step(1);
    });

    return {
      open(galleryItems, startIndex = 0) {
        items = galleryItems;
        currentIndex = Math.max(0, Math.min(startIndex, items.length - 1));
        render();
        el.classList.remove("hidden");
        document.body.style.overflow = "hidden";
      },
    };
  })();

  /* ------------------------------------------------------------------------
     Home Page
     ------------------------------------------------------------------------ */

  const initHomePage = async () => {
    const gridEl = document.getElementById("places-grid");
    const filtersEl = document.getElementById("category-filters");
    const searchEl = document.getElementById("place-search");
    const statsEl = document.getElementById("header-stats");
    const statusEl = document.getElementById("status-banner");

    let allPlaces = [];
    let activeCategory = "All";
    let query = "";

    const renderPlaces = () => {
      const normalizedQuery = query.trim().toLowerCase();
      const filtered = allPlaces.filter((place) => {
        const categories = Array.isArray(place.categories) ? place.categories : [];
        const matchesCat =
          activeCategory === "All" ||
          categories.some((c) => c.toLowerCase() === activeCategory.toLowerCase());
        if (!matchesCat) return false;
        if (!normalizedQuery) return true;
        const haystack = [
          place.title,
          place.location,
          place.summary,
          ...categories,
        ]
          .filter(Boolean)
          .join(" ")
          .toLowerCase();
        return haystack.includes(normalizedQuery);
      });

      if (allPlaces.length === 0) {
        gridEl.innerHTML = "";
        statusEl.classList.remove("hidden");
        statusEl.innerHTML = `
          <div class="empty-state" style="border:none;padding:0.5rem 0;">
            <h2>Your field log is ready for its first place</h2>
            <p>
              Drop a folder of raw photos into <code>inbox/</code> and run the processing workflow.
              Optimized photos, exhibit cards, and historical context will appear here automatically.
            </p>
          </div>
        `;
        return;
      }

      if (filtered.length === 0) {
        gridEl.innerHTML = "";
        statusEl.classList.remove("hidden");
        statusEl.innerHTML = `
          <p style="margin:0;">No places match your current filter. Try clearing the search or switching categories.</p>
        `;
        return;
      }

      statusEl.classList.add("hidden");
      gridEl.innerHTML = filtered
        .map((place) => {
          const slug = encodeURIComponent(place.slug);
          const cover = resolveMediaPath(place.slug, place.coverImage);
          const categories = Array.isArray(place.categories) ? place.categories : [];
          const catalogIndex = allPlaces.indexOf(place) + 1;
          const catalogCode = `FILE ${String(catalogIndex).padStart(2, "0")}`;
          const counts = [];
          if (typeof place.itemCount === "number") {
            counts.push(`${place.itemCount} ${place.itemCount === 1 ? "piece" : "pieces"}`);
          }
          if (typeof place.photoCount === "number") {
            counts.push(`${place.photoCount} photos`);
          }

          return `
            <a class="place-card" href="place.html?slug=${slug}">
              <div class="place-card-ledger">
                <span class="catalog-stamp">${escapeHtml(catalogCode)}</span>
                ${place.visitDate ? `<span class="place-card-date">${escapeHtml(formatDate(place.visitDate, place.visitDateDisplay))}</span>` : ""}
              </div>
              <div class="place-card-media">
                ${cover ? `<img src="${escapeHtml(cover)}" alt="${escapeHtml(place.title)}" loading="lazy">` : ""}
              </div>
              <div class="place-card-body">
                ${place.location ? `<div class="place-card-location">${escapeHtml(place.location)}</div>` : ""}
                <h2 class="place-card-title">${escapeHtml(place.title)}</h2>
                ${place.summary ? `<p class="place-card-summary">${escapeHtml(place.summary)}</p>` : ""}
                <div class="place-card-footer">
                  <div class="tag-list">
                    ${categories.map((cat) => `<span class="tag">${escapeHtml(cat)}</span>`).join("")}
                  </div>
                  ${counts.length ? `<span class="card-counts">${escapeHtml(counts.join(" · "))}</span>` : ""}
                </div>
              </div>
            </a>
          `;
        })
        .join("");
    };

    const renderCategoryFilters = () => {
      const catSet = new Set();
      allPlaces.forEach((place) => {
        (place.categories || []).forEach((c) => catSet.add(c));
      });
      const categories = ["All", ...Array.from(catSet).sort()];

      if (categories.length <= 1) {
        filtersEl.innerHTML = "";
        return;
      }

      filtersEl.innerHTML = categories
        .map(
          (cat) =>
            `<button type="button" class="pill${cat === activeCategory ? " active" : ""}" data-category="${escapeHtml(cat)}">${escapeHtml(cat)}</button>`
        )
        .join("");

      filtersEl.querySelectorAll(".pill").forEach((btn) => {
        btn.addEventListener("click", () => {
          activeCategory = btn.dataset.category;
          filtersEl.querySelectorAll(".pill").forEach((b) => {
            b.classList.toggle("active", b === btn);
          });
          renderPlaces();
        });
      });
    };

    searchEl.addEventListener("input", (event) => {
      query = event.target.value;
      renderPlaces();
    });

    try {
      const data = await fetchJson("places/index.json");
      const places = Array.isArray(data) ? data : data.places || [];
      allPlaces = places.slice().sort((a, b) =>
        String(b.visitDate || "").localeCompare(String(a.visitDate || ""))
      );

      statsEl.textContent =
        allPlaces.length === 0
          ? "0 places logged"
          : `${allPlaces.length} ${allPlaces.length === 1 ? "place" : "places"} logged`;

      renderCategoryFilters();
      renderPlaces();
    } catch (err) {
      statusEl.classList.remove("hidden");
      statusEl.innerHTML = `
        <div class="empty-state" style="border:none;padding:0.5rem 0;">
          <h2>Unable to load places manifest</h2>
          <p>
            If you opened <code>index.html</code> directly via <code>file://</code>, your browser blocks local JSON requests.
            Preview through a local static server or view the live site on GitHub Pages.
          </p>
        </div>
      `;
      console.error(err);
    }
  };

  /* ------------------------------------------------------------------------
     Place Detail Page
     ------------------------------------------------------------------------ */

  const normalizeSpecs = (specs) => {
    if (!specs) return [];
    if (Array.isArray(specs)) {
      return specs.filter((s) => s && s.label && s.value);
    }
    if (typeof specs === "object") {
      return Object.entries(specs).map(([label, value]) => ({ label, value }));
    }
    return [];
  };

  const normalizeInfoBoards = (item) => {
    if (Array.isArray(item.infoBoards)) return item.infoBoards;
    if (item.infoBoard && item.infoBoard.src) return [item.infoBoard];
    return [];
  };

  const initPlacePage = async () => {
    const root = document.getElementById("place-root");
    const params = new URLSearchParams(window.location.search);
    const slug = params.get("slug");

    if (!slug) {
      root.innerHTML = `
        <div class="container place-section">
          <div class="empty-state">
            <h2>No place selected</h2>
            <p><a class="footer-link" href="index.html">Return to all places</a> to pick a destination.</p>
          </div>
        </div>
      `;
      return;
    }

    try {
      const place = await fetchJson(`places/${encodeURIComponent(slug)}/data.json`);
      document.title = `${place.title} — Places & Pieces`;

      const items = Array.isArray(place.items) ? place.items : [];
      const atmosphere = Array.isArray(place.atmosphere) ? place.atmosphere : [];
      const coverSrc = resolveMediaPath(slug, place.coverImage);
      const visitDateText = formatDate(place.visitDate, place.visitDateDisplay);
      const placeCategories = Array.isArray(place.categories) ? place.categories : [];

      const itemCategorySet = new Set();
      items.forEach((item) => {
        if (item.category) itemCategorySet.add(item.category);
      });
      const itemCategories = ["All", ...Array.from(itemCategorySet)];

      root.innerHTML = `
        <section class="place-hero">
          ${coverSrc ? `<img class="place-hero-bg" src="${escapeHtml(coverSrc)}" alt="">` : ""}
          <div class="place-hero-scrim" aria-hidden="true"></div>
          <div class="container place-hero-content">
            <div class="place-meta-row">
              ${place.location ? `<span class="place-meta-item">${escapeHtml(place.location)}</span>` : ""}
              ${visitDateText ? `<span class="place-meta-item">&middot; ${escapeHtml(visitDateText)}</span>` : ""}
              <span class="place-meta-item">&middot; ${items.length} ${items.length === 1 ? "piece" : "pieces"}</span>
            </div>
            <h1 class="place-hero-title">${escapeHtml(place.title)}</h1>
            ${place.summary ? `<p class="place-hero-summary">${escapeHtml(place.summary)}</p>` : ""}
            ${
              placeCategories.length
                ? `<div class="tag-list hero-tags">${placeCategories
                    .map((cat) => `<span class="tag">${escapeHtml(cat)}</span>`)
                    .join("")}</div>`
                : ""
            }
          </div>
        </section>

        ${
          items.length
            ? `
          <section class="place-section">
            <div class="container">
              <div class="section-header">
                <div>
                  <h2 class="section-title">Featured Pieces</h2>
                  <p class="section-subtitle">Grouped multi-angle views, specs, stories, and archival comparisons.</p>
                </div>
                ${
                  itemCategories.length > 2
                    ? `<div class="filter-pills" id="item-filters" role="group" aria-label="Filter items by category">
                        ${itemCategories
                          .map(
                            (cat, idx) =>
                              `<button type="button" class="pill${idx === 0 ? " active" : ""}" data-category="${escapeHtml(cat)}">${escapeHtml(cat)}</button>`
                          )
                          .join("")}
                      </div>`
                    : ""
                }
              </div>
              <div id="items-list" class="items-list"></div>
            </div>
          </section>
        `
            : ""
        }

        ${
          atmosphere.length
            ? `
          <section class="place-section atmosphere-section">
            <div class="container">
              <div class="section-header">
                <div>
                  <h2 class="section-title">Atmosphere &amp; Highlights</h2>
                  <p class="section-subtitle">Wide shots, architecture, and moments from around the venue.</p>
                </div>
              </div>
              <div class="atmosphere-grid" id="atmosphere-grid">
                ${atmosphere
                  .map((photo, idx) => {
                    const src = resolveMediaPath(slug, photo.src);
                    return `
                      <figure class="atmosphere-card">
                        <img
                          src="${escapeHtml(src)}"
                          alt="${escapeHtml(photo.alt || photo.caption || place.title)}"
                          loading="lazy"
                          data-atmo-index="${idx}"
                        >
                        ${photo.caption ? `<figcaption>${escapeHtml(photo.caption)}</figcaption>` : ""}
                      </figure>
                    `;
                  })
                  .join("")}
              </div>
            </div>
          </section>
        `
            : ""
        }
      `;

      // Bind Atmosphere lightbox
      if (atmosphere.length) {
        const atmoGallery = atmosphere.map((p) => ({
          src: resolveMediaPath(slug, p.src),
          alt: p.alt || p.caption || place.title,
          caption: p.caption || "",
        }));
        root.querySelectorAll("[data-atmo-index]").forEach((img) => {
          img.addEventListener("click", () => {
            lightbox.open(atmoGallery, Number(img.dataset.atmoIndex));
          });
        });
      }

      // Render and bind Item Cards
      const itemsListEl = document.getElementById("items-list");
      let activeItemCategory = "All";

      const renderItems = () => {
        if (!itemsListEl) return;
        const visibleItems =
          activeItemCategory === "All"
            ? items
            : items.filter(
                (it) =>
                  String(it.category || "").toLowerCase() ===
                  activeItemCategory.toLowerCase()
              );

        itemsListEl.innerHTML = visibleItems
          .map((item, cardIdx) => {
            const photos = Array.isArray(item.photos) ? item.photos : [];
            const specs = normalizeSpecs(item.specs);
            const funFacts = Array.isArray(item.funFacts) ? item.funFacts : [];
            const infoBoards = normalizeInfoBoards(item);
            const archival = item.archival && item.archival.src ? item.archival : null;
            const firstPhoto = photos[0] || null;
            const firstPhotoSrc = firstPhoto ? resolveMediaPath(slug, firstPhoto.src) : "";
            const cardUid = `item-${cardIdx}`;
            const itemIndex = items.indexOf(item) + 1;
            const itemCatalogCode = `NO. ${String(itemIndex).padStart(2, "0")}`;

            return `
              <article class="item-card" data-card-uid="${cardUid}">
                <div class="item-layout">
                  <div class="item-gallery" data-gallery>
                    <div class="gallery-stage">
                      ${
                        firstPhotoSrc
                          ? `<img class="gallery-main-img" src="${escapeHtml(firstPhotoSrc)}" alt="${escapeHtml(firstPhoto.alt || item.title)}" data-main-img>`
                          : ""
                      }
                      ${
                        photos.length > 1
                          ? `
                            <button type="button" class="gallery-nav gallery-prev" data-prev aria-label="Previous angle">&#8249;</button>
                            <button type="button" class="gallery-nav gallery-next" data-next aria-label="Next angle">&#8250;</button>
                            <span class="gallery-counter" data-counter>1 / ${photos.length}</span>
                          `
                          : ""
                      }
                    </div>
                    <div class="gallery-caption-bar" data-caption>
                      ${escapeHtml((firstPhoto && firstPhoto.caption) || "")}
                    </div>
                    ${
                      photos.length > 1
                        ? `
                          <div class="gallery-thumbs">
                            ${photos
                              .map(
                                (p, i) => `
                                  <button type="button" class="thumb-btn${i === 0 ? " active" : ""}" data-thumb="${i}" aria-label="View photo ${i + 1}">
                                    <img src="${escapeHtml(resolveMediaPath(slug, p.src))}" alt="" loading="lazy">
                                  </button>
                                `
                              )
                              .join("")}
                          </div>
                        `
                        : ""
                    }
                  </div>

                  <div class="item-details">
                    <div>
                      <div class="item-head-meta">
                        <span class="catalog-stamp">${escapeHtml(itemCatalogCode)}</span>
                        ${item.category ? `<span class="item-category-badge">${escapeHtml(item.category)}</span>` : ""}
                        ${item.era ? `<span class="item-era-badge">${escapeHtml(item.era)}</span>` : ""}
                      </div>
                      <h3 class="item-title">${escapeHtml(item.title)}</h3>
                      ${item.subtitle ? `<p class="item-subtitle">${escapeHtml(item.subtitle)}</p>` : ""}
                    </div>

                    ${
                      specs.length
                        ? `
                          <div class="specs-grid">
                            ${specs
                              .map(
                                (sp) => `
                                  <div class="spec-chip">
                                    <span class="spec-label">${escapeHtml(sp.label)}</span>
                                    <span class="spec-value">${escapeHtml(sp.value)}</span>
                                  </div>
                                `
                              )
                              .join("")}
                          </div>
                        `
                        : ""
                    }

                    ${item.story ? `<p class="item-story">${escapeHtml(item.story)}</p>` : ""}

                    ${
                      funFacts.length
                        ? `
                          <div class="fun-facts">
                            <h4 class="fun-facts-title">Notable Details &amp; Facts</h4>
                            <ul>
                              ${funFacts.map((fact) => `<li>${escapeHtml(fact)}</li>`).join("")}
                            </ul>
                          </div>
                        `
                        : ""
                    }

                    ${
                      infoBoards.length || archival
                        ? `
                          <div class="item-actions">
                            ${
                              infoBoards.length
                                ? `<button type="button" class="action-btn" data-toggle-drawer="info-${cardUid}" aria-expanded="false">
                                    View Original Info Board${infoBoards.length > 1 ? `s (${infoBoards.length})` : ""}
                                  </button>`
                                : ""
                            }
                            ${
                              archival
                                ? `<button type="button" class="action-btn" data-toggle-drawer="archival-${cardUid}" aria-expanded="false">
                                    Then &amp; Now (${escapeHtml(archival.year || "Archival")})
                                  </button>`
                                : ""
                            }
                          </div>
                        `
                        : ""
                    }
                  </div>
                </div>

                ${
                  infoBoards.length
                    ? `
                      <div class="item-drawer hidden" id="info-${cardUid}">
                        <div class="drawer-header">
                          <h4 class="drawer-title">Original Info Board${infoBoards.length > 1 ? "s" : ""}</h4>
                        </div>
                        <div class="info-board-grid">
                          ${infoBoards
                            .map((board, bIdx) => {
                              const bSrc = resolveMediaPath(slug, board.src);
                              return `
                                <figure class="info-board-figure">
                                  <img
                                    src="${escapeHtml(bSrc)}"
                                    alt="${escapeHtml(board.alt || `Info board for ${item.title}`)}"
                                    loading="lazy"
                                    data-board-idx="${bIdx}"
                                  >
                                  ${board.caption ? `<figcaption>${escapeHtml(board.caption)}</figcaption>` : ""}
                                </figure>
                              `;
                            })
                            .join("")}
                        </div>
                      </div>
                    `
                    : ""
                }

                ${
                  archival
                    ? `
                      <div class="item-drawer hidden" id="archival-${cardUid}">
                        <div class="drawer-header">
                          <h4 class="drawer-title">Then &amp; Now Comparison</h4>
                        </div>
                        <div class="then-now-grid">
                          <figure class="then-now-card">
                            <div class="then-now-plate-bar">
                              <span class="plate-index">Plate I</span>
                              <span class="then-now-pill then">Then &middot; ${escapeHtml(archival.year || "Archival")}</span>
                            </div>
                            <div class="then-now-plate-frame">
                              <div class="then-now-media">
                                <img
                                  src="${escapeHtml(resolveMediaPath(slug, archival.src))}"
                                  alt="${escapeHtml(archival.caption || `Archival photo of ${item.title}`)}"
                                  loading="lazy"
                                  data-compare-idx="0"
                                >
                              </div>
                            </div>
                            <figcaption class="then-now-caption">
                              ${escapeHtml(archival.caption || "")}
                              ${
                                archival.source
                                  ? `<span class="then-now-source">Source: ${
                                      archival.sourceUrl
                                        ? `<a href="${escapeHtml(archival.sourceUrl)}" target="_blank" rel="noopener noreferrer">${escapeHtml(archival.source)}</a>`
                                        : escapeHtml(archival.source)
                                    }</span>`
                                  : ""
                              }
                            </figcaption>
                          </figure>
                          ${
                            firstPhotoSrc
                              ? `
                                <figure class="then-now-card">
                                  <div class="then-now-plate-bar">
                                    <span class="plate-index">Plate II</span>
                                    <span class="then-now-pill">Now &middot; ${escapeHtml(visitDateText || "Visit")}</span>
                                  </div>
                                  <div class="then-now-plate-frame">
                                    <div class="then-now-media">
                                      <img
                                        src="${escapeHtml(firstPhotoSrc)}"
                                        alt="${escapeHtml(firstPhoto.alt || item.title)}"
                                        loading="lazy"
                                        data-compare-idx="1"
                                      >
                                    </div>
                                  </div>
                                  <figcaption class="then-now-caption">
                                    ${escapeHtml(firstPhoto.caption || `Photographed at ${place.title}.`)}
                                  </figcaption>
                                </figure>
                              `
                              : ""
                          }
                        </div>
                      </div>
                    `
                    : ""
                }
              </article>
            `;
          })
          .join("");

        // Wire up each item's gallery carousel, drawers, and lightbox
        visibleItems.forEach((item, cardIdx) => {
          const cardEl = itemsListEl.querySelector(`[data-card-uid="item-${cardIdx}"]`);
          if (!cardEl) return;

          const photos = (item.photos || []).map((p) => ({
            src: resolveMediaPath(slug, p.src),
            alt: p.alt || item.title,
            caption: p.caption || "",
          }));

          let photoIndex = 0;
          const mainImg = cardEl.querySelector("[data-main-img]");
          const captionEl = cardEl.querySelector("[data-caption]");
          const counterEl = cardEl.querySelector("[data-counter]");
          const thumbs = cardEl.querySelectorAll("[data-thumb]");

          const setPhoto = (index) => {
            if (!photos.length || !mainImg) return;
            photoIndex = (index + photos.length) % photos.length;
            const current = photos[photoIndex];
            mainImg.src = current.src;
            mainImg.alt = current.alt;
            if (captionEl) captionEl.textContent = current.caption;
            if (counterEl) counterEl.textContent = `${photoIndex + 1} / ${photos.length}`;
            thumbs.forEach((btn, i) => btn.classList.toggle("active", i === photoIndex));
          };

          const prevBtn = cardEl.querySelector("[data-prev]");
          const nextBtn = cardEl.querySelector("[data-next]");
          if (prevBtn) prevBtn.addEventListener("click", () => setPhoto(photoIndex - 1));
          if (nextBtn) nextBtn.addEventListener("click", () => setPhoto(photoIndex + 1));
          thumbs.forEach((btn) => {
            btn.addEventListener("click", () => setPhoto(Number(btn.dataset.thumb)));
          });

          if (mainImg) {
            mainImg.addEventListener("click", () => lightbox.open(photos, photoIndex));
          }

          // Info board lightbox
          const infoBoards = normalizeInfoBoards(item).map((b) => ({
            src: resolveMediaPath(slug, b.src),
            alt: b.alt || `Info board for ${item.title}`,
            caption: b.caption || "Original info board",
          }));
          cardEl.querySelectorAll("[data-board-idx]").forEach((img) => {
            img.addEventListener("click", () => {
              lightbox.open(infoBoards, Number(img.dataset.boardIdx));
            });
          });

          // Then & Now lightbox
          if (item.archival && item.archival.src) {
            const compareGallery = [
              {
                src: resolveMediaPath(slug, item.archival.src),
                alt: item.archival.caption || `Archival photo of ${item.title}`,
                caption: `${item.archival.year ? `(${item.archival.year}) ` : ""}${item.archival.caption || ""}`,
              },
            ];
            if (photos[0]) compareGallery.push(photos[0]);
            cardEl.querySelectorAll("[data-compare-idx]").forEach((img) => {
              img.addEventListener("click", () => {
                lightbox.open(compareGallery, Number(img.dataset.compareIdx));
              });
            });
          }

          // Drawer toggles
          cardEl.querySelectorAll("[data-toggle-drawer]").forEach((btn) => {
            btn.addEventListener("click", () => {
              const targetId = btn.dataset.toggleDrawer;
              const drawer = document.getElementById(targetId);
              if (!drawer) return;
              const willOpen = drawer.classList.contains("hidden");
              drawer.classList.toggle("hidden", !willOpen);
              btn.setAttribute("aria-expanded", String(willOpen));
            });
          });
        });
      };

      renderItems();

      // Wire up item category filter pills
      const itemFiltersEl = document.getElementById("item-filters");
      if (itemFiltersEl) {
        itemFiltersEl.querySelectorAll(".pill").forEach((btn) => {
          btn.addEventListener("click", () => {
            activeItemCategory = btn.dataset.category;
            itemFiltersEl.querySelectorAll(".pill").forEach((b) => {
              b.classList.toggle("active", b === btn);
            });
            renderItems();
          });
        });
      }
    } catch (err) {
      root.innerHTML = `
        <div class="container place-section">
          <div class="empty-state">
            <h2>Place not found</h2>
            <p>Could not load data for <code>${escapeHtml(slug)}</code>. <a class="footer-link" href="index.html">Return to all places</a>.</p>
          </div>
        </div>
      `;
      console.error(err);
    }
  };

  /* ------------------------------------------------------------------------
     Bootstrap
     ------------------------------------------------------------------------ */

  initThemeToggle();

  const page = document.body.dataset.page;
  if (page === "home") {
    initHomePage();
  } else if (page === "place") {
    initPlacePage();
  }
})();
