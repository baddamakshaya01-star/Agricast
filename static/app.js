/* AgriCast AI Frontend Controller — Seamless Landing -> Sidebar Portal */

const I18N = window.AGRICAST_I18N;

const SOIL_INFO = {
  "Alluvial": { ph: "6.5 - 7.8", drainage: "Well-drained & fertile", waterRetention: "High", tip: "Ideal for Rice, Wheat, Potato, and Mustard with balanced NPK." },
  "Black Cotton": { ph: "7.2 - 8.5", drainage: "Slow drainage (clay-rich)", waterRetention: "Very High", tip: "Holds moisture deeply; excellent for Cotton, Soybean, Chickpea, and Onion." },
  "Clay Loam": { ph: "6.0 - 7.5", drainage: "Moderate", waterRetention: "High", tip: "Nutrient-rich soil supporting Paddy, Wheat, and Soybean." },
  "Loamy": { ph: "6.2 - 7.4", drainage: "Balanced aeration & moisture", waterRetention: "Medium-High", tip: "All-rounder soil suitable for cereals, oilseeds, and vegetables." },
  "Red Loamy": { ph: "5.8 - 7.0", drainage: "Fast drainage", waterRetention: "Medium", tip: "Great for Tomato, Maize, Onion, and ground-level horticulture with drip irrigation." },
  "Sandy Loam": { ph: "6.0 - 7.5", drainage: "Rapid drainage", waterRetention: "Low-Medium", tip: "Suits Potato, Mustard, Chickpea, and Onion; needs frequent light irrigation." },
};

const state = {
  lang: localStorage.getItem("agricast_lang") || "en",
  meta: null,
  lastRecommend: null,
  lastForecast: null,
  lastSim: null,
  expandedCrop: null,
  activeView: "home",
  selectedSoil: "Alluvial",
  alertFilter: "all",
  alertsCache: [],
  slideIdx: 0,
  slideTimer: null,
  slidePaused: false,
};

const SLIDE_DURATION_MS = 6000;

function t(key) { return (I18N.ui[state.lang] && I18N.ui[state.lang][key]) || I18N.ui.en[key] || key; }
function tLand(key) { return (I18N.landing[state.lang] && I18N.landing[state.lang][key]) || I18N.landing.en[key] || key; }
function tNav(key) { return (I18N.nav[state.lang] && I18N.nav[state.lang][key]) || I18N.nav.en[key] || key; }
function trDict(dictName, key) {
  const entry = I18N[dictName] && I18N[dictName][key];
  return entry ? (entry[state.lang] || entry.en || key) : key;
}
function monthName(m) {
  const arr = I18N.months[state.lang] || I18N.months.en;
  return arr[m] || I18N.months.en[m] || String(m);
}
const fmtINR = (val) => `₹${Number(val || 0).toLocaleString("en-IN", { maximumFractionDigits: 0 })}`;

async function apiGet(url) {
  const res = await fetch(url);
  const data = await res.json();
  if (!res.ok) throw new Error(data.error || `Request failed (${res.status})`);
  return data;
}

async function apiPost(url, payload) {
  const res = await fetch(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  const data = await res.json();
  if (!res.ok) throw new Error(data.error || `Request failed (${res.status})`);
  return data;
}

function populateSelect(el, items, selectedValue = null) {
  const prev = selectedValue !== null ? String(selectedValue) : el.value;
  el.innerHTML = "";
  items.forEach((item) => {
    const opt = document.createElement("option");
    opt.value = typeof item === "object" ? item.value : item;
    opt.textContent = typeof item === "object" ? item.label : item;
    el.appendChild(opt);
  });
  if (prev) el.value = prev;
}

function riskPill(risk) {
  const cls = risk === "Low" ? "pill-good" : risk === "Moderate" ? "pill-amber" : "pill-danger";
  return `<span class="pill ${cls}">${trDict("riskBadge", risk)}</span>`;
}

function applyStaticTranslations() {
  document.querySelectorAll("[data-i18n]").forEach((el) => { el.textContent = t(el.getAttribute("data-i18n")); });
  document.querySelectorAll("[data-i18n-land]").forEach((el) => { el.textContent = tLand(el.getAttribute("data-i18n-land")); });
  document.querySelectorAll("[data-i18n-nav]").forEach((el) => { el.textContent = tNav(el.getAttribute("data-i18n-nav")); });
  document.querySelectorAll("[data-i18n-about]").forEach((el) => {
    const k = el.getAttribute("data-i18n-about");
    el.textContent = (I18N.about[state.lang] && I18N.about[state.lang][k]) || I18N.about.en[k] || k;
  });
  updateTopbarHeader(state.activeView);
}

function refreshTranslatedDropdowns() {
  if (!state.meta) return;
  const regions = Object.keys(state.meta.regions).map((r) => ({ value: r, label: trDict("regions", r) }));
  const crops = state.meta.crops.map((c) => ({ value: c.name, label: trDict("crops", c.name) }));
  const months = Array.from({ length: 12 }, (_, i) => ({ value: i + 1, label: monthName(i + 1) }));
  const soils = state.meta.soils.map((s) => ({ value: s, label: trDict("soils", s) }));
  const waters = state.meta.water_levels.map((w) => ({ value: w, label: trDict("water", w) }));
  const risks = state.meta.risk_levels.map((r) => ({ value: r, label: trDict("risk", r) }));

  populateSelect(document.getElementById("adv-region"), regions);
  populateSelect(document.getElementById("adv-month"), months);
  populateSelect(document.getElementById("adv-soil"), soils);
  populateSelect(document.getElementById("adv-water"), waters);
  populateSelect(document.getElementById("adv-risk"), risks);
  populateSelect(document.getElementById("fc-crop"), crops);
  populateSelect(document.getElementById("fc-region"), regions);
  populateSelect(document.getElementById("sim-crop"), crops);
  populateSelect(document.getElementById("sim-region"), regions);
  populateSelect(document.getElementById("sim-month"), months);
}

/* ---------------- SEAMLESS LANDING <-> APP PORTAL ---------------- */
function enterDashboard(targetView = "home") {
  const landing = document.getElementById("landing-screen");
  const shell = document.getElementById("app-shell");
  switchView(targetView);

  if (!landing.classList.contains("active")) {
    window.scrollTo({ top: 0, behavior: "smooth" });
    return;
  }
  landing.classList.add("exiting");
  setTimeout(() => {
    landing.classList.remove("active", "exiting");
    shell.classList.add("active");
    window.scrollTo({ top: 0, behavior: "instant" });
  }, 330);
}

function returnToLanding() {
  const landing = document.getElementById("landing-screen");
  const shell = document.getElementById("app-shell");
  shell.classList.add("exiting");
  setTimeout(() => {
    shell.classList.remove("active", "exiting");
    landing.classList.add("active");
    document.querySelectorAll(".pop-anim").forEach((el) => el.classList.remove("in-view"));
    window.scrollTo({ top: 0, behavior: "instant" });
    initPopAnimations();
    animateStatCounters();
  }, 300);
}

function updateTopbarHeader(view) {
  const map = {
    home: ["homeTitle", "homeSub"],
    crops: ["tabRecommend", "allCropsSub"],
    soil: ["soilTitle", "soilSub"],
    weather: ["simTitle", "simSub"],
    prices: ["fcChartTitle", "fcChartSub"],
    reports: ["reportsTitle", "reportsSub"],
    alerts: ["alertsTitle", "alertsSub"],
  };
  const [tk, sk] = map[view] || map.home;
  const titleEl = document.getElementById("view-page-title");
  const subEl = document.getElementById("view-page-sub");
  if (titleEl) titleEl.textContent = I18N.nav[state.lang]?.[tk] ? tNav(tk) : t(tk);
  if (subEl) subEl.textContent = I18N.nav[state.lang]?.[sk] ? tNav(sk) : t(sk);
}

function switchView(viewId) {
  state.activeView = viewId;
  document.querySelectorAll(".side-link[data-view]").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.view === viewId);
  });
  document.querySelectorAll(".view-panel").forEach((p) => {
    p.classList.toggle("active", p.id === `view-${viewId}`);
  });
  updateTopbarHeader(viewId);
  document.getElementById("app-sidebar").classList.remove("mobile-open");
}

function initNavigation() {
  document.getElementById("enter-portal-btn").addEventListener("click", () => enterDashboard("home"));
  document.getElementById("cta-banner-enter").addEventListener("click", () => enterDashboard("home"));
  document.getElementById("cta-home").addEventListener("click", () => enterDashboard("home"));
  document.getElementById("cta-recommend").addEventListener("click", () => enterDashboard("crops"));
  document.getElementById("cta-forecast").addEventListener("click", () => enterDashboard("prices"));
  document.getElementById("back-to-landing-btn").addEventListener("click", returnToLanding);
  document.getElementById("topbar-landing-btn").addEventListener("click", returnToLanding);
  document.getElementById("sidebar-brand-home").addEventListener("click", returnToLanding);

  const aboutReadMoreBtn = document.getElementById("btn-about-readmore");
  const aboutExpandedDetails = document.getElementById("about-expanded-details");
  const readMoreText = document.getElementById("readmore-text");
  if (aboutReadMoreBtn && aboutExpandedDetails) {
    aboutReadMoreBtn.addEventListener("click", () => {
      const isVisible = aboutExpandedDetails.style.display !== "none";
      aboutExpandedDetails.style.display = isVisible ? "none" : "block";
      if (readMoreText) {
        const lang = state.lang || "en";
        const moreStr = (I18N.about[lang] && I18N.about[lang].readMoreBtn) || "Read More";
        const lessStr = (I18N.about[lang] && I18N.about[lang].readLessBtn) || "Read Less";
        readMoreText.textContent = isVisible ? moreStr : lessStr;
      }
    });
  }

  const aboutDashBtn = document.getElementById("btn-about-dashboard");
  if (aboutDashBtn) {
    aboutDashBtn.addEventListener("click", () => enterDashboard("home"));
  }

  document.querySelectorAll("[data-jump-view]").forEach((btn) => {
    btn.addEventListener("click", () => enterDashboard(btn.dataset.jumpView));
  });

  document.querySelectorAll(".side-link[data-view]").forEach((btn) => {
    btn.addEventListener("click", () => switchView(btn.dataset.view));
  });

  document.getElementById("sidebar-collapse-btn").addEventListener("click", () => {
    document.getElementById("app-sidebar").classList.toggle("collapsed");
  });
  document.getElementById("mobile-menu-btn").addEventListener("click", () => {
    document.getElementById("app-sidebar").classList.toggle("mobile-open");
  });
}

/* ---------------- HERO SLIDESHOW & LIVE TICKER ---------------- */
function initParticles() {
  const wrap = document.getElementById("hero-particles");
  if (!wrap) return;
  wrap.innerHTML = "";
  for (let i = 0; i < 8; i++) {
    const p = document.createElement("span");
    p.className = "grain-particle";
    p.style.left = `${(i * 12.3 + 6) % 96}%`;
    p.style.animationDuration = `${10 + (i % 4) * 2.5}s`;
    p.style.animationDelay = `${(i % 4) * 1.4}s`;
    p.style.width = "5px";
    p.style.height = "5px";
    wrap.appendChild(p);
  }
}

function initSlideshow() {
  const stage = document.getElementById("slides-stage");
  const dotsWrap = document.getElementById("slide-dots");
  stage.innerHTML = "";
  dotsWrap.innerHTML = "";

  I18N.slides.forEach((s, idx) => {
    const frame = document.createElement("div");
    frame.className = `slide-frame ${idx === 0 ? "active" : ""}`;
    frame.innerHTML = `<img src="${s.image}" alt="${s.title.en}" loading="${idx === 0 ? "eager" : "lazy"}" />`;
    stage.appendChild(frame);

    const dot = document.createElement("button");
    dot.type = "button";
    dot.className = `slide-dot ${idx === 0 ? "active" : ""}`;
    dot.addEventListener("click", () => goToSlide(idx));
    dotsWrap.appendChild(dot);
  });

  document.getElementById("slide-prev").addEventListener("click", () => goToSlide((state.slideIdx - 1 + I18N.slides.length) % I18N.slides.length));
  document.getElementById("slide-next").addEventListener("click", () => goToSlide((state.slideIdx + 1) % I18N.slides.length));

  const hero = document.getElementById("hero-slideshow");
  hero.addEventListener("mouseenter", () => { state.slidePaused = true; });
  hero.addEventListener("mouseleave", () => { state.slidePaused = false; restartProgressAnim(); });

  updateSlideCopy(0);
  startSlideTimer();
}

function updateSlideCopy(idx) {
  const s = I18N.slides[idx];
  const copy = document.getElementById("hero-slide-copy");
  copy.classList.remove("animate-in");
  void copy.offsetWidth;
  document.getElementById("slide-tag").textContent = s.tag[state.lang] || s.tag.en;
  document.getElementById("slide-title").textContent = s.title[state.lang] || s.title.en;
  document.getElementById("slide-subtitle").textContent = s.subtitle[state.lang] || s.subtitle.en;
  copy.classList.add("animate-in");
}

function restartProgressAnim() {
  const bar = document.getElementById("slide-progress");
  if (!bar) return;
  bar.style.transition = "none";
  bar.style.width = "0%";
  void bar.offsetWidth;
  bar.style.transition = `width ${SLIDE_DURATION_MS}ms linear`;
  bar.style.width = "100%";
}

function goToSlide(idx) {
  state.slideIdx = idx;
  document.querySelectorAll(".slide-frame").forEach((el, i) => el.classList.toggle("active", i === idx));
  document.querySelectorAll(".slide-dot").forEach((el, i) => el.classList.toggle("active", i === idx));
  updateSlideCopy(idx);
  restartProgressAnim();
  startSlideTimer();
}

function startSlideTimer() {
  if (state.slideTimer) clearInterval(state.slideTimer);
  restartProgressAnim();
  state.slideTimer = setInterval(() => {
    if (!state.slidePaused) goToSlide((state.slideIdx + 1) % I18N.slides.length);
  }, SLIDE_DURATION_MS);
}

function renderMandiTicker() {
  if (!state.meta?.latest_snapshot) return;
  const track = document.getElementById("mandi-ticker-track");
  const seen = new Set();
  const items = [];
  state.meta.latest_snapshot.forEach((row) => {
    if (!seen.has(row.crop)) { seen.add(row.crop); items.push(row); }
  });

  const buildItemHtml = (row) => {
    const up = row.demand_index >= 62;
    return `<div class="ticker-item" data-crop="${row.crop}" data-region="${row.region}">
      <span><strong>${trDict("crops", row.crop)}</strong> (${row.region.split(" ")[0]})</span>
      <span class="${up ? "ticker-up" : "ticker-down"}">${fmtINR(row.modal_price)}${t("perQtl")} ${up ? "&#9650;" : "&#9660;"}</span>
    </div>`;
  };

  track.innerHTML = items.map(buildItemHtml).join("") + items.map(buildItemHtml).join("");
  track.querySelectorAll(".ticker-item").forEach((el) => {
    el.addEventListener("click", () => {
      document.getElementById("fc-crop").value = el.dataset.crop;
      document.getElementById("fc-region").value = el.dataset.region;
      enterDashboard("prices");
      runForecast();
    });
  });
}

function initFontControls() {
  document.querySelectorAll(".font-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll(".font-btn").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      document.documentElement.classList.remove("font-sm", "font-lg");
      if (btn.dataset.size === "sm") document.documentElement.classList.add("font-sm");
      if (btn.dataset.size === "lg") document.documentElement.classList.add("font-lg");
    });
  });
}

function buildLocalizedReasons(item, inp) {
  const list = [];
  list.push(item.in_season ? `✅ ${t("inSeasonTag")}: ${t("reasonSuit")}` : `⚠️ ${t("offSeasonTag")}: ${t("reasonOffSeason")}`);
  const cropCfg = state.meta?.crops.find((c) => c.name === item.crop);
  if (cropCfg) {
    const wLevels = { Low: 1, Medium: 2, High: 3 };
    list.push((wLevels[inp.water_availability] || 2) >= (wLevels[cropCfg.water_need] || 2) ? `💧 ${t("reasonWaterOk")}` : `💧 ${t("reasonWaterLow")}`);
  }
  if (item.msp_inr_qtl > 0) list.push(`🛡️ ${t("mspProtected")} (${fmtINR(item.msp_inr_qtl)}${t("perQtl")}): ${t("reasonMsp")}`);
  if (item.perishability === "High") {
    list.push(`⏳ ${t("reasonPerish")}`);
  } else if (item.best_sell_month_name !== item.harvest_month_name && item.best_sell_price > item.forecast_harvest_price) {
    const bestMIdx = I18N.months.en.indexOf(item.best_sell_month_name);
    const bestMLocal = bestMIdx > 0 ? monthName(bestMIdx) : item.best_sell_month_name;
    list.push(`📦 ${t("reasonStore")} ${bestMLocal} ${t("reasonStore2")} ${fmtINR(item.best_sell_price)}${t("perQtl")}`);
  }
  return list;
}

/* ---------------- ADVISOR, HOME & CROP ENCYCLOPEDIA ---------------- */
async function runAdvisor() {
  const payload = {
    region: document.getElementById("adv-region").value,
    sowing_month: Number(document.getElementById("adv-month").value),
    land_acres: Number(document.getElementById("adv-acres").value) || 5,
    soil_type: document.getElementById("adv-soil").value,
    water_availability: document.getElementById("adv-water").value,
    risk_tolerance: document.getElementById("adv-risk").value,
  };
  const data = await apiPost("/api/recommend", payload);
  state.lastRecommend = data;
  state.selectedSoil = payload.soil_type;
  document.getElementById("active-farm-pill").textContent = `${trDict("regions", payload.region).split(" (")[0]} • ${monthName(payload.sowing_month)} • ${payload.land_acres} ac`;
  renderAdvisorResults(data);
  renderSoilGuide();
  renderReportsAndAlerts();
}

function buildHeroMarkup(data) {
  const top = data.top_recommendation;
  const inp = data.inputs;
  const reasons = buildLocalizedReasons(top, inp).slice(0, 3);
  return `
    <div class="hero-top">
      <div>
        <div class="hero-kicker">&#11088; ${t("topPickLabel")}</div>
        <div class="hero-title">
          <h2>${trDict("crops", top.crop)}</h2>
          <span class="pill pill-good">${trDict("categories", top.category)}</span>
          ${top.msp_inr_qtl > 0 ? `<span class="pill pill-msp">${t("mspProtected")}: ${fmtINR(top.msp_inr_qtl)}</span>` : ""}
          ${riskPill(top.risk_level)}
        </div>
        <p class="muted" style="margin-top:6px;">
          ${t("sowLabel")}: <strong>${monthName(inp.sowing_month)}</strong> &rarr; ${t("harvestLabel")}: <strong>${monthName(top.harvest_month)}</strong> (${top.duration_months} ${t("monthsUnit")})
        </p>
      </div>
      <div class="score-badge"><span>${t("scoreLabel")}</span><strong>${top.decision_score}/100</strong></div>
    </div>
    <div class="hero-metrics" style="grid-template-columns:repeat(4,minmax(120px,1fr));">
      <div class="metric-box"><small>${t("kpiPrice")}</small><strong>${fmtINR(top.forecast_harvest_price)}${t("perQtl")}</strong></div>
      <div class="metric-box"><small>${t("kpiRevenue")}</small><strong>${fmtINR(top.gross_revenue_acre)}</strong></div>
      <div class="metric-box"><small>${t("kpiCost")}</small><strong>${fmtINR(top.cultivation_cost_acre)}</strong></div>
      <div class="metric-box"><small>${t("kpiProfit")} (${inp.land_acres} ${t("acresUnit")}: ${fmtINR(top.total_net_profit)})</small><strong class="${top.net_profit_acre >= 0 ? "text-pos" : "text-neg"}">${fmtINR(top.net_profit_acre)}</strong></div>
    </div>
    <ul class="reason-list">${reasons.map((r) => `<li>${r}</li>`).join("")}</ul>
  `;
}

function renderAdvisorResults(data) {
  const html = buildHeroMarkup(data);
  document.getElementById("advisor-hero").innerHTML = html;
  document.getElementById("home-hero-slot").innerHTML = html;

  drawProfitComparisonSVG(document.getElementById("profit-compare-svg"), data.recommendations);

  const port = data.portfolio;
  const inp = data.inputs;
  document.getElementById("portfolio-subtitle").textContent = t("portfolioSub");
  document.getElementById("portfolio-kpis").innerHTML = `
    <div><span class="muted">${t("blendedProfit")}:</span> <strong class="text-pos">${fmtINR(port.total_expected_profit)}</strong></div>
    <div><span class="muted">${t("blendedRoi")}:</span> <strong>${port.blended_roi_pct}%</strong></div>
  `;
  const barHtml = port.allocations
    .map((a, idx) => `<div class="portfolio-seg seg-${idx}" style="width:${a.share_pct}%">${trDict("crops", a.crop)} (${a.share_pct}%)</div>`)
    .join("");
  const cardsHtml = port.allocations
    .map((a) => `<div class="portfolio-mini"><strong>${trDict("crops", a.crop)}</strong><br/><span>${a.acres} ${t("acresUnit")} (${a.share_pct}%) &bull; <strong class="text-pos">${fmtINR(a.expected_profit)}</strong></span></div>`)
    .join("");
  document.getElementById("portfolio-visual").innerHTML = `<div class="portfolio-bar">${barHtml}</div><div class="portfolio-cards">${cardsHtml}</div>`;

  renderRecommendationsTable();
  renderCropDirectory();
}

function renderCropDirectory() {
  if (!state.meta?.crops) return;
  document.getElementById("crop-directory-grid").innerHTML = state.meta.crops
    .map(
      (c) => `
      <div class="dir-card">
        <strong>${trDict("crops", c.name)}</strong>
        <span class="pill pill-good" style="margin-bottom:6px;">${trDict("categories", c.category)}</span>
        <div class="muted">Seasons: ${c.seasons.join(", ")} &bull; ${c.duration_months}m</div>
        <div>Temp: ${c.ideal_temp_min}&ndash;${c.ideal_temp_max}&deg;C &bull; Rain: ${c.ideal_rain_monthly_mm}mm/mo</div>
        <div>Water: ${trDict("water", c.water_need).split(" (")[0]} &bull; Yield: ${c.avg_yield_qtl_acre} qtl/ac</div>
      </div>`
    )
    .join("");
}

function drawProfitComparisonSVG(container, recs) {
  const inSeason = recs.filter((r) => r.in_season);
  const topList = (inSeason.length >= 4 ? inSeason : recs).slice(0, 6);
  const width = 860, height = 240, pad = { top: 20, right: 20, bottom: 42, left: 66 };
  const plotW = width - pad.left - pad.right, plotH = height - pad.top - pad.bottom;
  const maxV = Math.max(...topList.map((r) => Math.max(r.gross_revenue_acre, r.cultivation_cost_acre, r.net_profit_acre, 10000))) * 1.1;
  const yAt = (v) => pad.top + plotH - (Math.max(0, v) / maxV) * plotH;

  let grid = "";
  for (let i = 0; i <= 4; i++) {
    const v = (maxV * i) / 4;
    const y = yAt(v);
    grid += `<line x1="${pad.left}" y1="${y}" x2="${width - pad.right}" y2="${y}" stroke="#e7ece6" stroke-width="1"/>`;
    grid += `<text x="${pad.left - 8}" y="${y + 4}" text-anchor="end" font-size="11" fill="#64748b">${fmtINR(v)}</text>`;
  }

  const groupW = plotW / topList.length, barW = Math.min(22, groupW * 0.22);
  let bars = "";
  topList.forEach((item, idx) => {
    const cx = pad.left + (idx + 0.5) * groupW;
    [{ v: item.gross_revenue_acre, color: "#3b82f6" }, { v: item.cultivation_cost_acre, color: "#e11d48" }, { v: Math.max(0, item.net_profit_acre), color: "#177849" }].forEach((b, bi) => {
      const bx = cx + (bi - 1.5) * (barW + 3) + 1.5;
      const by = yAt(b.v);
      bars += `<rect class="anim-bar" style="animation-delay:${idx * 60 + bi * 35}ms" x="${bx}" y="${by}" width="${barW}" height="${Math.max(2, pad.top + plotH - by)}" rx="3" fill="${b.color}" opacity="0.9"/>`;
    });
    bars += `<text x="${cx}" y="${height - 16}" text-anchor="middle" font-size="11.5" font-weight="700" fill="#18271c">${trDict("crops", item.crop).split(" (")[0]}</text>`;
  });
  container.innerHTML = `<svg viewBox="0 0 ${width} ${height}" width="100%" height="100%">${grid}${bars}</svg>`;
}

function renderRecommendationsTable() {
  if (!state.lastRecommend) return;
  const onlyInSeason = document.getElementById("filter-in-season").checked;
  let rows = state.lastRecommend.recommendations.filter((r) => (!onlyInSeason ? true : r.in_season));
  if (rows.length === 0) rows = state.lastRecommend.recommendations;

  const tbody = document.querySelector("#recommendations-table tbody");
  tbody.innerHTML = "";
  rows.forEach((item) => {
    const tr = document.createElement("tr");
    if (!item.in_season) tr.className = "row-offseason";
    tr.style.cursor = "pointer";
    tr.innerHTML = `
      <td><strong>#${item.rank}</strong></td>
      <td><strong>${trDict("crops", item.crop)}</strong><br/><span class="muted">${trDict("categories", item.category)}</span></td>
      <td>${monthName(item.harvest_month)} (${item.duration_months}m)</td>
      <td><strong>${fmtINR(item.forecast_harvest_price)}</strong>${t("perQtl")}</td>
      <td>${fmtINR(item.gross_revenue_acre)}</td>
      <td class="muted">${fmtINR(item.cultivation_cost_acre)}</td>
      <td class="${item.net_profit_acre >= 0 ? "text-pos" : "text-neg"}">${fmtINR(item.net_profit_acre)}</td>
      <td><strong>${item.suitability_score}%</strong></td>
      <td>${riskPill(item.risk_level)}</td>
      <td><button type="button" class="btn-sm jump-fc-btn">${t("btnViewPrice")}</button></td>
    `;
    tr.addEventListener("click", (e) => {
      if (e.target.classList.contains("jump-fc-btn")) {
        e.stopPropagation();
        document.getElementById("fc-crop").value = item.crop;
        document.getElementById("fc-region").value = state.lastRecommend.inputs.region;
        switchView("prices");
        runForecast();
        return;
      }
      state.expandedCrop = state.expandedCrop === item.crop ? null : item.crop;
      renderRecommendationsTable();
    });
    tbody.appendChild(tr);

    if (state.expandedCrop === item.crop) {
      const det = document.createElement("tr");
      det.className = "row-detail";
      det.innerHTML = `<td colspan="10"><strong>${trDict("crops", item.crop)}</strong> &bull; ${item.expected_yield_qtl_acre} qtl/ac &bull; ${item.expected_grow_temp_c}&deg;C, ${item.expected_grow_rain_mm}mm/mo<ul class="reason-list">${buildLocalizedReasons(item, state.lastRecommend.inputs).map((r) => `<li>${r}</li>`).join("")}</ul></td>`;
      tbody.appendChild(det);
    }
  });
}

/* ---------------- SOIL GUIDE VIEW ---------------- */
function renderSoilGuide() {
  if (!state.meta?.soils) return;
  const strip = document.getElementById("soil-selector-strip");
  strip.innerHTML = "";
  state.meta.soils.forEach((soil) => {
    const info = SOIL_INFO[soil] || { waterRetention: "Medium" };
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = `soil-card-btn ${state.selectedSoil === soil ? "active" : ""}`;
    btn.innerHTML = `<strong>${trDict("soils", soil)}</strong><small>Moisture: ${info.waterRetention}</small>`;
    btn.addEventListener("click", () => { state.selectedSoil = soil; renderSoilGuide(); });
    strip.appendChild(btn);
  });

  const info = SOIL_INFO[state.selectedSoil] || {};
  const matchingCrops = state.meta.crops.filter((c) => c.suitable_soils.includes(state.selectedSoil));
  document.getElementById("soil-detail-card").innerHTML = `
    <div class="card-header">
      <h3>${trDict("soils", state.selectedSoil)}</h3>
      <p class="muted">${info.tip || ""}</p>
    </div>
    <div class="hero-metrics" style="grid-template-columns:repeat(3,1fr);">
      <div class="metric-box"><small>Soil pH Range</small><strong>${info.ph || "6.5 - 7.5"}</strong></div>
      <div class="metric-box"><small>Drainage</small><strong>${info.drainage || "Moderate"}</strong></div>
      <div class="metric-box"><small>Water Retention</small><strong>${info.waterRetention || "Medium"}</strong></div>
    </div>
    <p style="margin-top:14px;font-size:0.86rem;"><strong>Suitable Crops (${matchingCrops.length}):</strong> ${matchingCrops.map((c) => trDict("crops", c.name)).join(", ")}</p>
  `;

  const recs = state.lastRecommend?.recommendations || [];
  const scored = state.meta.crops
    .map((c) => {
      const match = c.suitable_soils.includes(state.selectedSoil);
      const rec = recs.find((r) => r.crop === c.name);
      const fitPct = match ? (rec ? Math.min(100, Math.round(rec.suitability_score)) : 90) : 45;
      return { name: c.name, fitPct, profit: rec ? rec.net_profit_acre : 0, match };
    })
    .sort((a, b) => b.fitPct - a.fitPct);

  document.getElementById("soil-crops-list").innerHTML = scored
    .map((s) => `<div><div class="bar-item-head"><span><strong>${trDict("crops", s.name)}</strong> ${s.match ? "✅" : ""}</span><strong>${s.fitPct}% Fit (${fmtINR(s.profit)}/ac)</strong></div><div class="bar-track"><div class="bar-fill" style="width:${s.fitPct}%"></div></div></div>`)
    .join("");
}

/* ---------------- FORECAST TAB ---------------- */
async function runForecast() {
  const crop = document.getElementById("fc-crop").value;
  const region = document.getElementById("fc-region").value;
  const horizon = Number(document.getElementById("fc-horizon").value);
  const wrap = document.getElementById("fc-svg-wrap");
  if (wrap) wrap.style.opacity = "0.4";
  try {
    const data = await apiPost("/api/forecast", { crop, region, horizon });
    state.lastForecast = data;
    renderForecast(data);
  } catch (err) {
    console.error("Forecast error:", err);
  } finally {
    if (wrap) wrap.style.opacity = "1";
  }
}

function renderForecast(data) {
  const ens = data.metrics.ensemble;
  const deltaCls = data.expected_change_pct >= 0 ? "text-pos" : "text-neg";
  const sign = data.expected_change_pct >= 0 ? "+" : "";
  const best = data.forecast.reduce((a, b) => (b.ensemble > a.ensemble ? b : a), data.forecast[0]);
  const avgRain = (data.forecast.reduce((s, f) => s + f.expected_rain_mm, 0) / data.forecast.length).toFixed(0);
  const avgTemp = (data.forecast.reduce((s, f) => s + f.expected_temp_c, 0) / data.forecast.length).toFixed(1);

  document.getElementById("fc-kpis").innerHTML = `
    <div class="kpi-card"><small>${t("fcLatestPrice")}</small><div class="kpi-val">${fmtINR(data.latest_price)}${t("perQtl")}</div><div class="kpi-sub">${data.latest_date.slice(0, 7)}</div></div>
    <div class="kpi-card"><small>${t("fcExpectedRate")}</small><div class="kpi-val">${fmtINR(data.avg_forecast_price)}${t("perQtl")}</div><div class="kpi-sub ${deltaCls}">${sign}${data.expected_change_pct}%</div></div>
    <div class="kpi-card"><small>${t("fcBestSell")}</small><div class="kpi-val">${monthName(best.month)} (${fmtINR(best.ensemble)})</div><div class="kpi-sub">${data.crop_profile?.msp_inr_qtl ? `${t("mspProtected")}: ${fmtINR(data.crop_profile.msp_inr_qtl)}` : t("noMsp")}</div></div>
    <div class="kpi-card"><small>${t("fcWeatherAvg")}</small><div class="kpi-val">${avgRain} mm / ${avgTemp}&deg;C</div><div class="kpi-sub">MAPE: ${ens.mape_pct}% &bull; R&sup2;: ${ens.r2}</div></div>
  `;

  document.getElementById("fc-chart-title").textContent = `${trDict("crops", data.crop)} — ${trDict("regions", data.region)}`;
  drawForecastSVG(document.getElementById("fc-svg-wrap"), data.history.slice(-18), data.forecast, [], data.crop_profile?.msp_inr_qtl || 0, document.getElementById("fc-tooltip"));
  drawSeasonalSVG(document.getElementById("seasonal-svg-wrap"), data.seasonal_index);

  document.querySelector("#forecast-ledger-table tbody").innerHTML = data.forecast
    .map((pt) => `<tr><td><strong>${monthName(pt.month)} ${pt.date.slice(0, 4)}</strong></td><td><strong>${fmtINR(pt.ensemble)}</strong></td><td class="muted">${fmtINR(pt.ci80_low)} - ${fmtINR(pt.ci80_high)}</td><td>${pt.expected_rain_mm} mm</td><td>${pt.expected_temp_c}&deg;C</td></tr>`)
    .join("");

  document.getElementById("feature-importance-bars").innerHTML = data.feature_importance
    .map((f) => `<div><div class="bar-item-head"><span>${f.group}</span><strong>${f.importance_pct}%</strong></div><div class="bar-track"><div class="bar-fill" style="width:${Math.min(100, f.importance_pct * 1.35)}%"></div></div></div>`)
    .join("");

  const modelList = [
    { key: "ensemble", label: "Ensemble", w: "100%" },
    { key: "gbdt", label: "GBDT", w: `${Math.round(data.model_weights.gbdt * 100)}%` },
    { key: "ridge", label: "Ridge", w: `${Math.round(data.model_weights.ridge * 100)}%` },
    { key: "holt_winters", label: "Holt-Winters", w: `${Math.round(data.model_weights.holt_winters * 100)}%` },
  ];
  document.querySelector("#model-metrics-table tbody").innerHTML = modelList
    .map((m) => { const mt = data.metrics[m.key]; return `<tr><td><strong>${m.label}</strong></td><td>${m.w}</td><td>${fmtINR(mt.mae)}</td><td>${mt.mape_pct}%</td><td>${mt.r2}</td></tr>`; })
    .join("");

  apiGet(`/api/market-history?crop=${encodeURIComponent(data.crop)}&region=${encodeURIComponent(data.region)}&months=12`).then((mktData) => {
    const maxP = Math.max(...mktData.regional_comparison.map((r) => r.modal_price), 1);
    document.getElementById("exp-region-bars").innerHTML = mktData.regional_comparison
      .map((r) => `<div><div class="bar-item-head"><span><strong>${trDict("regions", r.region)}</strong></span><strong>${fmtINR(r.modal_price)}${t("perQtl")}</strong></div><div class="bar-track"><div class="bar-fill" style="width:${(r.modal_price / maxP) * 100}%"></div></div><span class="muted">${r.market_hub} &bull; ${r.rainfall_mm}mm &bull; ${r.temp_c}&deg;C</span></div>`)
      .join("");
  });
}

function drawForecastSVG(container, history, forecast, baseline = [], msp = 0, tooltipEl = null, sowingInfo = null) {
  const width = 880, height = 290, pad = { top: 20, right: 24, bottom: 38, left: 66 };
  const plotW = width - pad.left - pad.right, plotH = height - pad.top - pad.bottom;
  const allSeries = [...history.map((h) => h.modal_price), ...forecast.map((f) => f.ci95_high), ...forecast.map((f) => f.ci95_low), ...baseline.map((b) => b.ensemble)];
  if (msp > 0) allSeries.push(msp);

  const minVal = Math.min(...allSeries) * 0.94, maxVal = Math.max(...allSeries) * 1.05;
  const totalPts = history.length + forecast.length;
  const xAt = (idx) => pad.left + (idx / Math.max(1, totalPts - 1)) * plotW;
  const yAt = (val) => pad.top + plotH - ((val - minVal) / Math.max(1, maxVal - minVal)) * plotH;

  let gridHtml = "";
  for (let i = 0; i <= 4; i++) {
    const val = minVal + ((maxVal - minVal) * i) / 4, y = yAt(val);
    gridHtml += `<line x1="${pad.left}" y1="${y}" x2="${width - pad.right}" y2="${y}" stroke="#e7ede9" stroke-width="1"/>`;
    gridHtml += `<text x="${pad.left - 8}" y="${y + 4}" text-anchor="end" font-size="11" fill="#64748b">${fmtINR(val)}</text>`;
  }

  const splitX = xAt(history.length - 1);
  gridHtml += `<line x1="${splitX}" y1="${pad.top}" x2="${splitX}" y2="${height - pad.bottom}" stroke="#94a3b8" stroke-dasharray="4 4" stroke-width="1"/>`;
  if (msp > 0 && msp >= minVal && msp <= maxVal) {
    const ym = yAt(msp);
    gridHtml += `<line x1="${pad.left}" y1="${ym}" x2="${width - pad.right}" y2="${ym}" stroke="#d97706" stroke-dasharray="6 4" stroke-width="1.5"/>`;
    gridHtml += `<text x="${width - pad.right - 4}" y="${ym - 5}" text-anchor="end" font-size="10.5" fill="#b45309" font-weight="700">MSP ${fmtINR(msp)}</text>`;
  }

  let sowingVisualHtml = "";
  if (sowingInfo && forecast[sowingInfo.sow_index] && forecast[sowingInfo.harvest_index]) {
    const sIdx = history.length + sowingInfo.sow_index;
    const hIdx = history.length + sowingInfo.harvest_index;
    const sx = xAt(sIdx), sy = yAt(forecast[sowingInfo.sow_index].ensemble);
    const hx = xAt(hIdx), hy = yAt(forecast[sowingInfo.harvest_index].ensemble);
    const bandW = Math.max(12, hx - sx);

    sowingVisualHtml = `
      <rect x="${sx}" y="${pad.top}" width="${bandW}" height="${plotH}" fill="rgba(22, 163, 74, 0.08)" rx="4"/>
      <text x="${sx + bandW / 2}" y="${pad.top + 13}" text-anchor="middle" font-size="9.5" font-weight="700" fill="#15803d">
        🌱 ${sowingInfo.sowing_month_name} Sow &rarr; 🌾 ${sowingInfo.harvest_month_name} Harvest (${sowingInfo.duration_months} mo)
      </text>
      <line x1="${sx}" y1="${pad.top + 16}" x2="${sx}" y2="${height - pad.bottom}" stroke="#16a34a" stroke-dasharray="3 3" stroke-width="1.8"/>
      <line x1="${hx}" y1="${pad.top + 16}" x2="${hx}" y2="${height - pad.bottom}" stroke="#d97706" stroke-dasharray="3 3" stroke-width="2"/>
      <circle cx="${sx}" cy="${sy}" r="6.5" fill="#16a34a" stroke="#ffffff" stroke-width="2"/>
      <circle cx="${hx}" cy="${hy}" r="7.5" fill="#d97706" stroke="#ffffff" stroke-width="2.5"/>
      <g transform="translate(${Math.max(pad.left + 35, Math.min(width - pad.right - 45, sx))}, ${Math.max(pad.top + 28, sy - 14)})">
        <rect x="-35" y="-12" width="70" height="18" rx="4" fill="#16a34a"/>
        <text x="0" y="1" text-anchor="middle" font-size="9.5" font-weight="700" fill="#ffffff">🌱 Sow: ${sowingInfo.sowing_month_name}</text>
      </g>
      <g transform="translate(${Math.max(pad.left + 50, Math.min(width - pad.right - 55, hx))}, ${Math.max(pad.top + 28, hy - 16)})">
        <rect x="-52" y="-14" width="104" height="22" rx="4" fill="#d97706"/>
        <text x="0" y="2" text-anchor="middle" font-size="10" font-weight="700" fill="#ffffff">🌾 Harvest: ${fmtINR(sowingInfo.harvest_forecast_price)}</text>
      </g>
    `;
  }

  const anchorIdx = history.length - 1, anchorVal = history[anchorIdx].modal_price;
  const buildBand = (loKey, hiKey) => {
    const topPts = [`${xAt(anchorIdx)},${yAt(anchorVal)}`], botPts = [`${xAt(anchorIdx)},${yAt(anchorVal)}`];
    forecast.forEach((f, i) => { const idx = history.length + i; topPts.push(`${xAt(idx)},${yAt(f[hiKey])}`); botPts.unshift(`${xAt(idx)},${yAt(f[loKey])}`); });
    return [...topPts, ...botPts].join(" ");
  };

  const histPath = history.map((h, i) => `${i === 0 ? "M" : "L"}${xAt(i)},${yAt(h.modal_price)}`).join(" ");
  const fcPath = [`M${xAt(anchorIdx)},${yAt(anchorVal)}`, ...forecast.map((f, i) => `L${xAt(history.length + i)},${yAt(f.ensemble)}`)].join(" ");
  const basePath = baseline.length === forecast.length ? [`M${xAt(anchorIdx)},${yAt(anchorVal)}`, ...baseline.map((b, i) => `L${xAt(history.length + i)},${yAt(b.ensemble)}`)].join(" ") : "";

  const combinedDates = [...history.map((h) => h.date), ...forecast.map((f) => f.date)];
  const step = Math.max(1, Math.floor(combinedDates.length / 7));
  let xLabels = "";
  combinedDates.forEach((d, i) => { if (i % step === 0 || i === combinedDates.length - 1) xLabels += `<text x="${xAt(i)}" y="${height - 12}" text-anchor="middle" font-size="10.5" fill="#64748b">${d.slice(0, 7)}</text>`; });

  const dotsHtml = [
    ...history.map((h, i) => `<circle class="pt-dot" data-kind="hist" data-idx="${i}" cx="${xAt(i)}" cy="${yAt(h.modal_price)}" r="3.5" fill="#334155" />`),
    ...forecast.map((f, i) => `<circle class="pt-dot" data-kind="fc" data-idx="${i}" cx="${xAt(history.length + i)}" cy="${yAt(f.ensemble)}" r="4.8" fill="#177849" stroke="#fff" stroke-width="1.5" />`),
  ].join("");

  container.innerHTML = `<svg viewBox="0 0 ${width} ${height}" width="100%" height="100%" preserveAspectRatio="xMidYMid meet">${gridHtml}<polygon points="${buildBand("ci95_low", "ci95_high")}" fill="rgba(23,120,73,0.11)"/><polygon points="${buildBand("ci80_low", "ci80_high")}" fill="rgba(23,120,73,0.22)"/>${sowingVisualHtml}<path class="anim-line" d="${histPath}" fill="none" stroke="#334155" stroke-width="2.4" stroke-linejoin="round"/>${basePath ? `<path d="${basePath}" fill="none" stroke="#64748b" stroke-width="2" stroke-dasharray="5 4"/>` : ""}<path class="anim-line" d="${fcPath}" fill="none" stroke="#177849" stroke-width="3" stroke-linejoin="round"/>${xLabels}${dotsHtml}</svg>`;

  if (tooltipEl) {
    container.querySelectorAll(".pt-dot").forEach((dot) => {
      dot.addEventListener("mouseenter", () => {
        const kind = dot.dataset.kind, idx = Number(dot.dataset.idx);
        if (kind === "hist") {
          const h = history[idx];
          tooltipEl.innerHTML = `<strong>${h.date.slice(0, 7)}</strong><br/>${fmtINR(h.modal_price)}${t("perQtl")}<br/>${h.rainfall_mm}mm &bull; ${h.temp_c}&deg;C`;
        } else {
          const f = forecast[idx];
          tooltipEl.innerHTML = `<strong>${monthName(f.month)} ${f.date.slice(0, 4)}</strong><br/><strong>${fmtINR(f.ensemble)}${t("perQtl")}</strong><br/>${fmtINR(f.ci80_low)} - ${fmtINR(f.ci80_high)}<br/>${f.expected_rain_mm}mm &bull; ${f.expected_temp_c}&deg;C`;
        }
        const rect = container.getBoundingClientRect(), dotRect = dot.getBoundingClientRect();
        tooltipEl.style.left = `${Math.min(rect.width - 210, Math.max(10, dotRect.left - rect.left + 10))}px`;
        tooltipEl.style.top = `${Math.max(10, dotRect.top - rect.top - 52)}px`;
        tooltipEl.classList.remove("hidden");
      });
      dot.addEventListener("mouseleave", () => tooltipEl.classList.add("hidden"));
    });
  }
}

function drawSeasonalSVG(container, seasonalIndex) {
  const width = 560, height = 215, pad = { top: 18, right: 16, bottom: 32, left: 42 };
  const plotW = width - pad.left - pad.right, plotH = height - pad.top - pad.bottom;
  const vals = seasonalIndex.map((s) => s.index);
  const minV = Math.min(75, Math.min(...vals) - 5), maxV = Math.max(120, Math.max(...vals) + 5);
  const yAt = (v) => pad.top + plotH - ((v - minV) / (maxV - minV)) * plotH;
  const barW = (plotW / 12) * 0.66, y100 = yAt(100);
  let bars = "";
  seasonalIndex.forEach((s, idx) => {
    const cx = pad.left + (idx + 0.5) * (plotW / 12), yVal = yAt(s.index), top = Math.min(yVal, y100), h = Math.max(3, Math.abs(yVal - y100));
    bars += `<rect class="anim-bar" style="animation-delay:${idx * 30}ms" x="${cx - barW / 2}" y="${top}" width="${barW}" height="${h}" rx="3" fill="${s.index >= 100 ? "#177849" : "#d97706"}" opacity="0.88"/>`;
    bars += `<text x="${cx}" y="${height - 10}" text-anchor="middle" font-size="10.5" fill="#475569">${monthName(s.month)}</text>`;
    bars += `<text x="${cx}" y="${top - 4}" text-anchor="middle" font-size="9.5" fill="#334155">${Math.round(s.index)}</text>`;
  });
  container.innerHTML = `<svg viewBox="0 0 ${width} ${height}" width="100%" height="100%"><line x1="${pad.left}" y1="${y100}" x2="${width - pad.right}" y2="${y100}" stroke="#64748b" stroke-dasharray="4 3" stroke-width="1.3"/><text x="${pad.left - 6}" y="${y100 + 4}" text-anchor="end" font-size="10.5" fill="#475569">100</text>${bars}</svg>`;
}

/* ---------------- WEATHER SIMULATOR ---------------- */
function bindSimSliders() {
  const pairs = [
    ["sim-rain", "val-rain", (v) => `${v > 0 ? "+" : ""}${v}%`],
    ["sim-temp", "val-temp", (v) => `${v > 0 ? "+" : ""}${Number(v).toFixed(1)}°C`],
    ["sim-demand", "val-demand", (v) => `${v > 0 ? "+" : ""}${v}%`],
    ["sim-cost", "val-cost", (v) => `${v > 0 ? "+" : ""}${v}%`],
  ];
  pairs.forEach(([id, outId, fmt]) => {
    const el = document.getElementById(id);
    el.addEventListener("input", (e) => {
      document.getElementById(outId).textContent = fmt(e.target.value);
    });
    el.addEventListener("change", () => {
      runSimulation();
    });
  });
  document.querySelectorAll("[data-preset]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const cfg = { drought: { rain: -35, temp: 2.5, demand: 10, cost: 5 }, monsoon: { rain: 35, temp: -1.5, demand: 0, cost: 5 }, demand: { rain: 0, temp: 0, demand: 25, cost: 5 }, reset: { rain: 0, temp: 0, demand: 0, cost: 0 } }[btn.dataset.preset];
      document.getElementById("sim-rain").value = cfg.rain;
      document.getElementById("sim-temp").value = cfg.temp;
      document.getElementById("sim-demand").value = cfg.demand;
      document.getElementById("sim-cost").value = cfg.cost;
      pairs.forEach(([id, outId, fmt]) => { document.getElementById(outId).textContent = fmt(document.getElementById(id).value); });
      runSimulation();
    });
  });
}

async function runSimulation() {
  const crop = document.getElementById("sim-crop").value;
  const region = document.getElementById("sim-region").value;
  const month = Number(document.getElementById("sim-month").value);
  const rain_shift_pct = Number(document.getElementById("sim-rain").value);
  const temp_shift_c = Number(document.getElementById("sim-temp").value);
  const demand_shift_pct = Number(document.getElementById("sim-demand").value);
  const cost_inflation_pct = Number(document.getElementById("sim-cost").value);

  const wrap = document.getElementById("sim-svg-wrap");
  if (wrap) wrap.style.opacity = "0.4";

  try {
    const [fcData, recData] = await Promise.all([
      apiPost("/api/forecast", { crop, region, sowing_month: month, rain_shift_pct, temp_shift_c, demand_shift_pct }),
      apiPost("/api/recommend", { region, sowing_month: month, soil_type: document.getElementById("adv-soil").value, water_availability: document.getElementById("adv-water").value, land_acres: Number(document.getElementById("adv-acres").value) || 5, risk_tolerance: document.getElementById("adv-risk").value, rain_shift_pct, temp_shift_c, demand_shift_pct, cost_inflation_pct }),
    ]);
    state.lastSim = { fcData, recData, crop };
    renderSimulation(state.lastSim);
  } catch (err) {
    console.error("Simulation error:", err);
  } finally {
    if (wrap) wrap.style.opacity = "1";
  }
}

function renderSimulation({ fcData, recData, crop }) {
  const si = fcData.sowing_info;
  const chartTitleEl = document.getElementById("sim-chart-title");
  if (chartTitleEl) {
    const sowLabel = si ? ` &bull; <span style="color:#15803d; font-weight:700;">🌱 Sow: ${si.sowing_month_name} &rarr; 🌾 Harvest: ${si.harvest_month_name}</span>` : "";
    chartTitleEl.innerHTML = `Normal Forecast vs Weather-Shock Forecast: <span style="color:#16a34a; font-weight:700;">${trDict("crops", crop)}</span> &bull; <span class="muted">${trDict("regions", fcData.region)}</span>${sowLabel}`;
  }

  const baseAvg = fcData.baseline_forecast?.length ? fcData.baseline_forecast.reduce((a, b) => a + b.ensemble, 0) / fcData.baseline_forecast.length : fcData.avg_forecast_price;
  const diffPct = ((fcData.avg_forecast_price - baseAvg) / Math.max(baseAvg, 1)) * 100;

  const harvestRate = si ? si.harvest_forecast_price : fcData.avg_forecast_price;
  const sowRate = si ? si.sow_forecast_price : fcData.latest_price;
  const sowMonthName = si ? si.sowing_month_name : monthName(document.getElementById("sim-month").value);
  const harvMonthName = si ? si.harvest_month_name : "";
  const seasonBadge = si ? (si.is_in_season ? `<span class="pill pill-good" style="font-size:0.7rem; padding:1px 5px;">In-Season</span>` : `<span class="pill pill-amber" style="font-size:0.7rem; padding:1px 5px;">Off-Season</span>`) : "";

  document.getElementById("sim-kpis").innerHTML = `
    <div class="kpi-card">
      <small>${si ? `Expected Harvest Rate (${harvMonthName})` : `${t("fcExpectedRate")} (${trDict("crops", crop)})`}</small>
      <div class="kpi-val">${fmtINR(harvestRate)}${t("perQtl")}</div>
      <div class="kpi-sub ${diffPct >= 0 ? "text-pos" : "text-neg"}">${diffPct >= 0 ? "+" : ""}${diffPct.toFixed(1)}% vs normal &bull; ${seasonBadge}</div>
    </div>
    <div class="kpi-card">
      <small>${t("topPickLabel")} (${sowMonthName} Sowing)</small>
      <div class="kpi-val">${trDict("crops", recData.top_recommendation.crop)}</div>
      <div class="kpi-sub">${recData.top_recommendation.decision_score}/100 match</div>
    </div>
    <div class="kpi-card">
      <small>${t("kpiProfit")} (${recData.top_recommendation.crop})</small>
      <div class="kpi-val">${fmtINR(recData.top_recommendation.net_profit_acre)}</div>
      <div class="kpi-sub">ROI ${recData.top_recommendation.roi_pct}%</div>
    </div>
    <div class="kpi-card">
      <small>${t("fcLatestPrice")} (${trDict("regions", fcData.region).split(" (")[0]})</small>
      <div class="kpi-val">${fmtINR(fcData.latest_price)}${t("perQtl")}</div>
      <div class="kpi-sub">${si ? `Sow rate: ${fmtINR(sowRate)}` : trDict("regions", fcData.region)}</div>
    </div>
  `;
  drawForecastSVG(document.getElementById("sim-svg-wrap"), fcData.history.slice(-14), fcData.forecast, fcData.baseline_forecast || [], fcData.crop_profile?.msp_inr_qtl || 0, null, si);
  document.querySelector("#sim-rank-table tbody").innerHTML = recData.recommendations.slice(0, 6)
    .map((r) => `<tr class="${r.in_season ? "" : "row-offseason"}"><td><strong>#${r.rank}</strong></td><td><strong>${trDict("crops", r.crop)}</strong></td><td>${fmtINR(r.forecast_harvest_price)}${t("perQtl")}</td><td class="${r.net_profit_acre >= 0 ? "text-pos" : "text-neg"}">${fmtINR(r.net_profit_acre)}</td><td>${r.roi_pct}%</td><td>${riskPill(r.risk_level)}</td></tr>`)
    .join("");
}

/* ---------------- NEWS, REPORTS & SMART ALERTS ---------------- */
function renderReportsAndAlerts() {
  if (!state.lastRecommend || !state.meta) return;
  const recs = state.lastRecommend.recommendations;
  const inp = state.lastRecommend.inputs;
  const inSeason = recs.filter((r) => r.in_season);
  const top = recs[0];
  const safest = [...inSeason].sort((a, b) => b.stability_score - a.stability_score)[0] || top;
  const highestDemand = [...recs].sort((a, b) => b.market_momentum_score - a.market_momentum_score)[0] || top;

  const snapRegion = state.meta.latest_snapshot.filter((s) => s.region === inp.region);
  const avgRain = snapRegion.length ? (snapRegion.reduce((a, b) => a + b.rainfall_mm, 0) / snapRegion.length).toFixed(1) : "45";
  const avgTemp = snapRegion.length ? (snapRegion.reduce((a, b) => a + b.temp_c, 0) / snapRegion.length).toFixed(1) : "24";

  // Build News & Reports Cards
  document.getElementById("reports-grid").innerHTML = `
    <article class="report-card">
      <span class="pill pill-good">Regional Mandi Bulletin • ${state.meta.latest_date.slice(0, 7)}</span>
      <h4>${trDict("regions", inp.region)} Harvest &amp; Profit Outlook</h4>
      <p>For <strong>${monthName(inp.sowing_month)}</strong> sowing on <strong>${trDict("soils", inp.soil_type)}</strong> soil, <strong>${trDict("crops", top.crop)}</strong> leads with an estimated harvest rate of <strong>${fmtINR(top.forecast_harvest_price)}${t("perQtl")}</strong> and net profit of <strong>${fmtINR(top.net_profit_acre)}/acre</strong>.</p>
      <button type="button" class="btn-sm" data-jump-view="crops">Open Full Table</button>
    </article>

    <article class="report-card">
      <span class="pill pill-msp">MSP &amp; Stability Advisory</span>
      <h4>Low-Risk Income Leader: ${trDict("crops", safest.crop)}</h4>
      <p>${safest.msp_inr_qtl > 0 ? `Backed by Govt. MSP of <strong>${fmtINR(safest.msp_inr_qtl)}/qtl</strong>, ` : ""}${trDict("crops", safest.crop)} carries a stability score of <strong>${safest.stability_score}/100</strong> with expected ROI of <strong>${safest.roi_pct}%</strong>.</p>
      <button type="button" class="btn-sm" data-jump-view="prices">Inspect Price Trend</button>
    </article>

    <article class="report-card">
      <span class="pill pill-amber">Demand Momentum Watch</span>
      <h4>Strongest Market Demand: ${trDict("crops", highestDemand.crop)}</h4>
      <p>Market momentum index is currently highest for <strong>${trDict("crops", highestDemand.crop)}</strong> (${highestDemand.market_momentum_score}/100), signaling firm post-harvest buyer demand across major hubs.</p>
      <button type="button" class="btn-sm" data-jump-view="prices">Check Hubs</button>
    </article>

    <article class="report-card">
      <span class="pill pill-good">Weather &amp; Moisture Brief</span>
      <h4>${inp.market_hub} Recent Weather Snapshot</h4>
      <p>Latest regional observations show average rainfall around <strong>${avgRain} mm</strong> and temperature near <strong>${avgTemp}&deg;C</strong>. Use the Climate Simulator to stress-test weak or heavy monsoon scenarios.</p>
      <button type="button" class="btn-sm" data-jump-view="weather">Run Weather What-If</button>
    </article>
  `;
  document.querySelectorAll("#reports-grid [data-jump-view]").forEach((b) => {
    b.addEventListener("click", () => switchView(b.dataset.jumpView));
  });

  // Build Dynamic Smart Alerts
  const alerts = [];
  alerts.push({
    type: "sowing",
    badge: t("inSeasonTag"),
    title: `${monthName(inp.sowing_month)} Sowing Window Open: ${inSeason.slice(0, 3).map((c) => trDict("crops", c.crop)).join(", ")}`,
    desc: `Best matched to ${trDict("soils", inp.soil_type)} soil in ${trDict("regions", inp.region).split(" (")[0]}. Top projected profit: ${fmtINR(top.net_profit_acre)}/acre.`,
    actionView: "crops",
  });

  recs.forEach((r) => {
    if (r.in_season && r.best_sell_month_name !== r.harvest_month_name && r.best_sell_price > r.forecast_harvest_price * 1.03) {
      alerts.push({
        type: "opportunity",
        badge: "Storage Gain",
        title: `Hold ${trDict("crops", r.crop)} until ${r.best_sell_month_name} for +${fmtINR(r.best_sell_price - r.forecast_harvest_price)}/qtl`,
        desc: `Harvest rate is projected at ${fmtINR(r.forecast_harvest_price)}/qtl, rising to ${fmtINR(r.best_sell_price)}/qtl post-harvest.`,
        actionView: "prices",
      });
    }
    if (r.in_season && r.risk_level === "High") {
      alerts.push({
        type: "risk",
        badge: trDict("riskBadge", "High"),
        title: `High Price Volatility Alert: ${trDict("crops", r.crop)}`,
        desc: `${trDict("crops", r.crop)} has no MSP floor and high perishability. Consider allocating part of your farm to ${trDict("crops", safest.crop)} for income safety.`,
        actionView: "crops",
      });
    }
  });

  state.alertsCache = alerts;
  document.getElementById("alerts-count-badge").textContent = String(alerts.length);
  renderFilteredAlerts();
}

function renderFilteredAlerts() {
  const filtered = state.alertsCache.filter((a) => state.alertFilter === "all" || a.type === state.alertFilter);
  const buildCard = (a) => `
    <div class="alert-item alert-${a.type}">
      <div>
        <span class="pill ${a.type === "risk" ? "pill-danger" : a.type === "sowing" ? "pill-amber" : "pill-good"}">${a.badge}</span>
        <h4 style="margin-top:6px;">${a.title}</h4>
        <p>${a.desc}</p>
      </div>
      <button type="button" class="btn-sm" data-alert-jump="${a.actionView}">Inspect &rarr;</button>
    </div>
  `;
  document.getElementById("alerts-full-list").innerHTML = filtered.map(buildCard).join("");
  document.getElementById("home-alerts-preview").innerHTML = state.alertsCache.slice(0, 3).map(buildCard).join("");

  document.querySelectorAll("[data-alert-jump]").forEach((btn) => {
    btn.addEventListener("click", () => switchView(btn.dataset.alertJump));
  });
}

function initReportAndAlertHandlers() {
  document.querySelectorAll("[data-alert-filter]").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll("[data-alert-filter]").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      state.alertFilter = btn.dataset.alertFilter;
      renderFilteredAlerts();
    });
  });

  document.getElementById("download-report-btn").addEventListener("click", () => {
    if (!state.lastRecommend) return;
    const headers = ["Rank", "Crop", "Category", "In_Season", "Harvest_Month", "Forecast_Price_INR_Qtl", "Revenue_Per_Acre", "Cost_Per_Acre", "Net_Profit_Per_Acre", "ROI_Pct", "Suitability_Score", "Risk"];
    const lines = [headers.join(",")];
    state.lastRecommend.recommendations.forEach((r) => {
      lines.push([r.rank, `"${r.crop}"`, r.category, r.in_season, r.harvest_month_name, r.forecast_harvest_price, r.gross_revenue_acre, r.cultivation_cost_acre, r.net_profit_acre, r.roi_pct, r.suitability_score, r.risk_level].join(","));
    });
    const blob = new Blob([lines.join("\n")], { type: "text/csv;charset=utf-8;" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `agricast_report_${state.lastRecommend.inputs.region.replace(/\s+/g, "_")}.csv`;
    a.click();
    URL.revokeObjectURL(url);
  });

  document.getElementById("print-report-btn").addEventListener("click", () => window.print());
}

async function triggerLiveSync() {
  const syncBtn = document.getElementById("sync-live-data-btn");
  const quickBtn = document.getElementById("quick-live-sync-btn");
  const statusEl = document.getElementById("live-sync-status");
  const badgeEl = document.getElementById("live-feed-badge");
  const apiKey = document.getElementById("agmark-api-key")?.value || "";

  if (syncBtn) {
    syncBtn.disabled = true;
    syncBtn.innerHTML = "&#8987; Fetching Live Feeds...";
  }
  if (quickBtn) {
    quickBtn.disabled = true;
    quickBtn.innerHTML = "&#8987; Syncing...";
  }
  if (statusEl) {
    statusEl.textContent = "Connecting to Open-Meteo & live mandi feed...";
    statusEl.className = "muted";
  }

  try {
    const res = await apiPost("/api/sync-live-data", { api_key: apiKey });
    if (statusEl) {
      statusEl.textContent = `✓ Synced ${res.records_synced} live records! (${res.weather_source})`;
      statusEl.className = "text-pos";
    }
    if (badgeEl) {
      badgeEl.textContent = `Live Synced (${res.latest_date})`;
    }

    if (res.regional_weather) {
      updateLiveWeatherCards(res.regional_weather);
    }

    await refreshHeaderBadges();
    await Promise.all([runAdvisor(), runForecast(), runSimulation()]);
  } catch (err) {
    if (statusEl) {
      statusEl.textContent = `Sync failed: ${err.message}`;
      statusEl.className = "text-neg";
    }
  } finally {
    if (syncBtn) {
      syncBtn.disabled = false;
      syncBtn.innerHTML = "&#9889; Fetch Live Data Now";
    }
    if (quickBtn) {
      quickBtn.disabled = false;
      quickBtn.innerHTML = "&#9889; Sync Real-Time Data";
    }
  }
}

function updateLiveWeatherCards(rw) {
  if (!rw) return;
  state.regionalWeather = rw;
  const setEl = (id, data) => {
    const el = document.getElementById(id);
    if (el && data) {
      el.textContent = `${data.temp_c}°C • ${data.rainfall_mm}mm rain • ${data.humidity_pct}% hum`;
      el.style.color = "#16a34a";
    }
  };
  setEl("live-temp-north", rw["North Plains"]);
  setEl("live-temp-central", rw["Central Plateau"]);
  setEl("live-temp-west", rw["Western Belt"]);
  setEl("live-temp-south", rw["Southern Basin"]);
  setEl("live-temp-east", rw["Eastern Delta"]);

  updateSimWeatherCard();
}

function updateSimWeatherCard(region) {
  region = region || document.getElementById("sim-region")?.value || "North Plains";
  const rw = state.regionalWeather?.[region];
  const hubEl = document.getElementById("sim-live-hub");
  const tempEl = document.getElementById("sim-live-temp");
  const rainEl = document.getElementById("sim-live-rain");
  const humEl = document.getElementById("sim-live-hum");
  const anomEl = document.getElementById("sim-live-anomaly");

  if (!rw) {
    if (hubEl && state.meta?.regions?.[region]) {
      hubEl.textContent = state.meta.regions[region].market_hub;
    }
    return;
  }

  if (hubEl) hubEl.textContent = rw.market_hub || region;
  if (tempEl) tempEl.textContent = `${rw.temp_c}°C`;
  if (rainEl) rainEl.textContent = `${rw.rainfall_mm} mm (30d)`;
  if (humEl) humEl.textContent = `${rw.humidity_pct}%`;
  if (anomEl) {
    const diff = Number(rw.temp_diff !== undefined ? rw.temp_diff : (rw.temp_c - (rw.normal_temp || 24)));
    anomEl.textContent = `${diff >= 0 ? "+" : ""}${diff.toFixed(1)}°C vs avg`;
    anomEl.style.color = diff > 1.5 ? "#dc2626" : diff < -1.5 ? "#0284c7" : "#16a34a";
  }
}

function applyLiveWeatherToSim() {
  const region = document.getElementById("sim-region").value;
  const rw = state.regionalWeather?.[region];
  if (!rw) return;

  const diff = Number(rw.temp_diff !== undefined ? rw.temp_diff : (rw.temp_c - (rw.normal_temp || 24)));
  const tempShift = Math.max(-3, Math.min(4, Math.round(diff * 2) / 2));

  const normalRain = Math.max(1, rw.normal_rain || 25);
  const rainPct = ((rw.rainfall_mm - normalRain) / normalRain) * 100;
  const rainShift = Math.max(-40, Math.min(40, Math.round(rainPct / 5) * 5));

  document.getElementById("sim-temp").value = tempShift;
  document.getElementById("sim-rain").value = rainShift;
  document.getElementById("val-temp").textContent = `${tempShift > 0 ? "+" : ""}${tempShift.toFixed(1)}°C`;
  document.getElementById("val-rain").textContent = `${rainShift > 0 ? "+" : ""}${rainShift}%`;

  runSimulation();
}

function initLiveSyncHandlers() {
  document.getElementById("sync-live-data-btn")?.addEventListener("click", triggerLiveSync);
  document.getElementById("quick-live-sync-btn")?.addEventListener("click", triggerLiveSync);
  document.getElementById("apply-live-weather-btn")?.addEventListener("click", applyLiveWeatherToSim);
}

function initUploadHandlers() {
  document.getElementById("csv-file-input").addEventListener("change", (e) => {
    const file = e.target.files?.[0];
    if (!file) return;
    const reader = new FileReader();
    reader.onload = () => { document.getElementById("csv-textarea").value = reader.result; };
    reader.readAsText(file);
  });

  document.getElementById("load-sample-csv").addEventListener("click", () => {
    document.getElementById("csv-textarea").value = [
      "date,region,crop,modal_price,rainfall_mm,temp_c,demand_index,arrivals_tonnes",
      "2026-12-01,North Plains,Wheat,2890,14,15.8,82,1950",
      "2026-12-01,North Plains,Chickpea (Chana),6450,14,15.8,86,1120",
    ].join("\n");
  });

  document.getElementById("upload-csv-btn").addEventListener("click", async () => {
    const status = document.getElementById("upload-status");
    try {
      const res = await apiPost("/api/upload-data", { csv_text: document.getElementById("csv-textarea").value });
      status.textContent = `Imported ${res.imported_rows} rows (Total: ${res.total_rows}).`;
      status.className = "text-pos";
      await refreshHeaderBadges();
      await Promise.all([runAdvisor(), runForecast(), runSimulation()]);
    } catch (err) {
      status.textContent = err.message;
      status.className = "text-neg";
    }
  });

  document.getElementById("reset-dataset-btn").addEventListener("click", async () => {
    const status = document.getElementById("upload-status");
    const res = await apiPost("/api/reset-data", {});
    status.textContent = `Reset (${res.total_rows} records).`;
    status.className = "muted";
    await refreshHeaderBadges();
    await Promise.all([runAdvisor(), runForecast(), runSimulation()]);
  });
}

async function refreshHeaderBadges() {
  const [health, live] = await Promise.all([
    apiGet("/api/health"),
    apiGet("/api/live-status").catch(() => null),
  ]);
  if (live?.regional_weather) {
    updateLiveWeatherCards(live.regional_weather);
  }
  const liveTag = live && live.live_synced ? " • 🟢 Open-Meteo Live" : "";
  document.getElementById("dataset-badge").textContent = `${health.records.toLocaleString("en-IN")} Records • ${health.latest_date.slice(0, 7)}${liveTag}`;
}

function renderLandingCoverageChips() {
  if (!state.meta) return;
  const cropWrap = document.getElementById("landing-crops-chips");
  const regWrap = document.getElementById("landing-regions-chips");
  if (!cropWrap || !regWrap) return;

  cropWrap.innerHTML = state.meta.crops
    .map((c) => `<button type="button" class="cov-chip" data-cov-crop="${c.name}">${trDict("crops", c.name)}</button>`)
    .join("");
  regWrap.innerHTML = Object.entries(state.meta.regions)
    .map(([r, info]) => `<button type="button" class="cov-chip" data-cov-region="${r}">${trDict("regions", r)} &bull; ${info.market_hub}</button>`)
    .join("");

  cropWrap.querySelectorAll("[data-cov-crop]").forEach((b) => {
    b.addEventListener("click", () => {
      document.getElementById("fc-crop").value = b.dataset.covCrop;
      enterDashboard("prices");
      runForecast();
    });
  });
  regWrap.querySelectorAll("[data-cov-region]").forEach((b) => {
    b.addEventListener("click", () => {
      document.getElementById("adv-region").value = b.dataset.covRegion;
      document.getElementById("fc-region").value = b.dataset.covRegion;
      enterDashboard("home");
      runAdvisor();
      runForecast();
    });
  });
}

function setLanguage(langCode) {
  state.lang = langCode;
  localStorage.setItem("agricast_lang", langCode);
  applyStaticTranslations();
  refreshTranslatedDropdowns();
  updateSlideCopy(state.slideIdx);
  renderMandiTicker();
  renderLandingCoverageChips();
  if (state.lastRecommend) renderAdvisorResults(state.lastRecommend);
  if (state.lastForecast) renderForecast(state.lastForecast);
  if (state.lastSim) renderSimulation(state.lastSim);
  renderSoilGuide();
  renderReportsAndAlerts();
}

function initPopAnimations() {
  const targets = document.querySelectorAll(".pop-anim");
  if (!("IntersectionObserver" in window)) {
    targets.forEach((el) => el.classList.add("in-view"));
    return;
  }
  const obs = new IntersectionObserver(
    (entries) => {
      entries.forEach((entry) => {
        if (entry.isIntersecting) {
          entry.target.classList.add("in-view");
          obs.unobserve(entry.target);
        }
      });
    },
    { threshold: 0.14 }
  );
  targets.forEach((el) => obs.observe(el));
}

function animateStatCounters() {
  document.querySelectorAll(".count-num[data-count]").forEach((el) => {
    const target = Number(el.dataset.count || 0);
    const suffix = el.dataset.suffix || "";
    const duration = 900;
    const start = performance.now();
    const tick = (now) => {
      const p = Math.min(1, (now - start) / duration);
      const eased = 1 - Math.pow(1 - p, 3);
      el.textContent = `${Math.round(target * eased).toLocaleString("en-IN")}${suffix}`;
      if (p < 1) requestAnimationFrame(tick);
    };
    requestAnimationFrame(tick);
  });
}

/* ---------------- BOOTSTRAP ---------------- */
async function init() {
  initNavigation();
  initFontControls();
  initParticles();
  initPopAnimations();
  animateStatCounters();
  initReportAndAlertHandlers();

  const langSelect = document.getElementById("lang-select");
  populateSelect(langSelect, I18N.languages.map((l) => ({ value: l.code, label: l.native })), state.lang);
  langSelect.addEventListener("change", (e) => setLanguage(e.target.value));

  const meta = await apiGet("/api/metadata");
  state.meta = meta;

  applyStaticTranslations();
  refreshTranslatedDropdowns();
  initSlideshow();
  renderMandiTicker();
  renderLandingCoverageChips();

  document.getElementById("adv-region").value = "North Plains";
  document.getElementById("adv-month").value = "11";
  document.getElementById("adv-soil").value = "Alluvial";
  document.getElementById("adv-water").value = "Medium";
  document.getElementById("adv-risk").value = "Balanced";
  document.getElementById("fc-crop").value = "Wheat";
  document.getElementById("fc-region").value = "North Plains";
  document.getElementById("sim-crop").value = "Wheat";
  document.getElementById("sim-region").value = "North Plains";
  document.getElementById("sim-month").value = "11";
  updateSimWeatherCard("North Plains");

  document.getElementById("advisor-form").addEventListener("submit", (e) => { e.preventDefault(); runAdvisor(); });
  document.getElementById("filter-in-season").addEventListener("change", renderRecommendationsTable);
  document.getElementById("fc-run-btn").addEventListener("click", runForecast);
  document.getElementById("sim-run-btn").addEventListener("click", runSimulation);

  // Weather & What-If reactive event bindings
  document.getElementById("sim-region").addEventListener("change", (e) => {
    updateSimWeatherCard(e.target.value);
    runSimulation();
  });
  document.getElementById("sim-crop").addEventListener("change", () => runSimulation());
  document.getElementById("sim-month").addEventListener("change", (e) => {
    document.getElementById("adv-month").value = e.target.value;
    runAdvisor();
    runSimulation();
  });

  // Crop Advisor reactive event bindings
  ["adv-region", "adv-month", "adv-soil", "adv-water", "adv-risk"].forEach((id) => {
    document.getElementById(id).addEventListener("change", (e) => {
      if (id === "adv-region") {
        document.getElementById("sim-region").value = e.target.value;
        document.getElementById("fc-region").value = e.target.value;
        updateSimWeatherCard(e.target.value);
        runForecast();
        runSimulation();
      } else if (id === "adv-month") {
        document.getElementById("sim-month").value = e.target.value;
        runSimulation();
      }
      runAdvisor();
    });
  });
  document.getElementById("adv-acres").addEventListener("input", () => runAdvisor());

  // Price Trends reactive event bindings
  document.getElementById("fc-region").addEventListener("change", () => runForecast());
  document.getElementById("fc-crop").addEventListener("change", () => runForecast());
  document.getElementById("fc-horizon").addEventListener("change", () => runForecast());

  bindSimSliders();
  initUploadHandlers();
  initLiveSyncHandlers();

  refreshHeaderBadges();
  Promise.all([runAdvisor(), runForecast(), runSimulation()]).catch((e) => console.error("Initial load:", e));
}

window.addEventListener("DOMContentLoaded", () => {
  init().catch((err) => {
    console.error(err);
    document.getElementById("home-hero-slot").innerHTML = `<p class="text-neg">Error: ${err.message}</p>`;
  });
});
