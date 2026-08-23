const MIN_POLL_MS = 30000;
let totalsChart;
let selectionChart;
let hourlyChart;
let hourlySelectionChart;
let lastFetchAt = 0;

function selectionSizes(distribution) {
  return (distribution || []).map((row) => row.countries_selected);
}

async function startResults() {
  await I18n.init();
  const refresh = document.querySelector("#refresh");
  refresh.addEventListener("click", () => loadResults(true));
  await loadResults(true);
}

async function loadResults(force = false) {
  const now = Date.now();
  if (!force && now - lastFetchAt < MIN_POLL_MS) {
    return;
  }
  lastFetchAt = now;
  const refresh = document.querySelector("#refresh");
  refresh.disabled = true;
  try {
    const data = await Api.getResults(24);
    renderTotals(data);
    renderTop((data.country_totals || []).slice(0, 3));
    renderTotalsChart(data.country_totals || []);
    renderSelectionChart(data.selection_distribution || []);
    renderHourlyChart(data.last_24_hours || []);
    renderHourlySelectionChart(data.last_24_hours || []);
  } catch (_error) {
    document.querySelector("#status").textContent = I18n.t("status_failed");
  } finally {
    refresh.disabled = false;
  }
}

function renderTotals(data) {
  document.querySelector("#participants-value").textContent = data.totals.participants;
  document.querySelector("#selections-value").textContent = data.totals.country_selections;
  const summary = `${I18n.t("participants")}: ${data.totals.participants}. ${I18n.t("country_selections")}: ${data.totals.country_selections}.`;
  document.querySelector("#chart-summary").textContent = summary;
}

function renderTop(topCountries) {
  const list = document.querySelector("#top-countries");
  list.replaceChildren();
  if (!topCountries.length) {
    const item = document.createElement("li");
    item.textContent = I18n.t("empty_results");
    list.append(item);
    return;
  }
  topCountries.forEach((item) => {
    const li = document.createElement("li");
    li.textContent = `${I18n.countryName(item.country_code)} — ${item.votes}`;
    list.append(li);
  });
}

function renderTotalsChart(countryTotals) {
  const el = document.querySelector("#totals-chart");
  totalsChart = totalsChart || window.echarts.init(el);
  const names = countryTotals.map((row) => I18n.countryName(row.country_code));
  const values = countryTotals.map((row) => row.votes);
  totalsChart.setOption({
    tooltip: { trigger: "axis" },
    xAxis: { type: "category", data: names, axisLabel: { rotate: 35 } },
    yAxis: { type: "value", minInterval: 1 },
    series: [{ type: "bar", data: values, name: I18n.t("all_votes") }],
  }, true);
}

function selectionLabel(size) {
  return I18n.t("selection_size_n", { n: size });
}

function renderSelectionChart(distribution) {
  const el = document.querySelector("#selection-chart");
  selectionChart = selectionChart || window.echarts.init(el);
  const sizes = selectionSizes(distribution);
  const bySize = Object.fromEntries(
    distribution.map((row) => [row.countries_selected, row.participants])
  );
  selectionChart.setOption({
    tooltip: { trigger: "axis" },
    xAxis: {
      type: "category",
      data: sizes.map(selectionLabel),
    },
    yAxis: { type: "value", minInterval: 1 },
    series: [
      {
        type: "bar",
        name: I18n.t("participants"),
        data: sizes.map((size) => bySize[size] || 0),
      },
    ],
  }, true);
}

function renderHourlyChart(buckets) {
  const el = document.querySelector("#hourly-chart");
  hourlyChart = hourlyChart || window.echarts.init(el);
  const hours = buckets.map((bucket) => formatLocalBucket(bucket.bucket_start));
  const codes = new Set();
  buckets.forEach((bucket) => {
    (bucket.countries || []).forEach((row) => codes.add(row.country_code));
  });
  const series = [...codes].map((code) => ({
    name: I18n.countryName(code),
    type: "line",
    stack: "votes",
    areaStyle: {},
    data: buckets.map((bucket) => {
      const match = (bucket.countries || []).find((row) => row.country_code === code);
      return match ? match.votes : 0;
    }),
  }));
  hourlyChart.setOption({
    tooltip: { trigger: "axis" },
    legend: { type: "scroll" },
    grid: { left: 16, right: 16, top: 48, bottom: 24, containLabel: true },
    xAxis: {
      type: "category",
      data: hours,
      axisLabel: { rotate: 45, margin: 16, hideOverlap: false },
    },
    yAxis: { type: "value", minInterval: 1 },
    series: series.length
      ? series
      : [{ name: I18n.t("participants"), type: "line", data: buckets.map((bucket) => bucket.participants) }],
  }, true);
}

function renderHourlySelectionChart(buckets) {
  const el = document.querySelector("#hourly-selection-chart");
  hourlySelectionChart = hourlySelectionChart || window.echarts.init(el);
  const hours = buckets.map((bucket) => formatLocalBucket(bucket.bucket_start));
  const sizes = selectionSizes(buckets[0]?.selection_distribution);
  const series = sizes.map((size) => ({
    name: selectionLabel(size),
    type: "bar",
    stack: "selection",
    data: buckets.map((bucket) => {
      const match = (bucket.selection_distribution || []).find(
        (row) => row.countries_selected === size
      );
      return match ? match.participants : 0;
    }),
  }));
  hourlySelectionChart.setOption({
    tooltip: { trigger: "axis" },
    legend: { type: "scroll" },
    grid: { left: 16, right: 16, top: 48, bottom: 24, containLabel: true },
    xAxis: {
      type: "category",
      data: hours,
      axisLabel: { rotate: 45, margin: 16, hideOverlap: false },
    },
    yAxis: { type: "value", minInterval: 1 },
    series,
  }, true);
}

function formatLocalBucket(iso) {
  const date = new Date(iso);
  const locale = document.documentElement.lang || undefined;
  return new Intl.DateTimeFormat(locale, {
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
  }).format(date);
}

window.addEventListener("resize", () => {
  totalsChart?.resize();
  selectionChart?.resize();
  hourlyChart?.resize();
  hourlySelectionChart?.resize();
});

startResults();
