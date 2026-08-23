const I18n = {
  supported: ["en", "sc", "tc"],
  storageKey: "travel-survey-lang",
  dict: {},
  lang: "en",

  async init() {
    this.lang = this.resolveLang();
    localStorage.setItem(this.storageKey, this.lang);
    const response = await fetch(`/assets/i18n/${this.lang}.json?v=2`);
    this.dict = await response.json();
    this.apply();
    this.bindSwitcher();
  },

  resolveLang() {
    const query = new URLSearchParams(window.location.search).get("lang");
    if (this.supported.includes(query)) {
      return query;
    }
    const saved = localStorage.getItem(this.storageKey);
    if (this.supported.includes(saved)) {
      return saved;
    }
    const browser = (navigator.language || "").toLowerCase();
    if (browser.startsWith("zh-tw") || browser.startsWith("zh-hk") || browser === "zh-hant") {
      return "tc";
    }
    if (browser.startsWith("zh")) {
      return "sc";
    }
    return "en";
  },

  t(key, vars = {}) {
    let value = this.dict[key] || key;
    Object.entries(vars).forEach(([name, replacement]) => {
      value = value.replaceAll(`{${name}}`, replacement);
    });
    return value;
  },

  countryName(code) {
    return this.dict.countries?.[code] || code;
  },

  apply() {
    document.documentElement.lang = this.lang === "en" ? "en" : this.lang === "sc" ? "zh-Hans" : "zh-Hant";
    document.querySelectorAll("[data-i18n]").forEach((el) => {
      el.textContent = this.t(el.dataset.i18n);
    });
    document.querySelectorAll("[data-i18n-html]").forEach((el) => {
      el.innerHTML = this.t(el.dataset.i18nHtml);
    });
    document.querySelectorAll("nav a[href]").forEach((link) => {
      const url = new URL(link.getAttribute("href"), window.location.origin);
      const current = new URLSearchParams(window.location.search);
      current.forEach((value, key) => {
        if (!url.searchParams.has(key)) {
          url.searchParams.append(key, value);
        }
      });
      url.searchParams.set("lang", this.lang);
      link.setAttribute("href", `${url.pathname}${url.search}`);
    });
    const select = document.querySelector("#lang");
    if (select) {
      select.value = this.lang;
    }
  },

  bindSwitcher() {
    const select = document.querySelector("#lang");
    if (!select) {
      return;
    }
    select.addEventListener("change", () => {
      const url = new URL(window.location.href);
      url.searchParams.set("lang", select.value);
      window.location.assign(url.toString());
    });
  },

  currentQueryParams() {
    const params = {};
    const search = new URLSearchParams(window.location.search);
    for (const key of search.keys()) {
      const values = search.getAll(key);
      params[key] = values.length > 1 ? values : values[0];
    }
    return params;
  },
};
