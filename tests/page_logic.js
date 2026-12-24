// Runs the real script from index.html without a browser, so the tests can compare it with fog_check.py.
// Reads {config, cases, request_spots, last_checks, mornings} as JSON from stdin and prints what the page works out.
const fs = require("fs");
const path = require("path");
const vm = require("vm");

const input = JSON.parse(fs.readFileSync(0, "utf8"));
const html = fs.readFileSync(path.join(__dirname, "..", "index.html"), "utf8");
const script = html.match(/<script>([\s\S]*?)<\/script>/)[1];

const element = { addEventListener() {}, classList: { add() {} } };
const page = vm.createContext({
  document: { getElementById: () => element, addEventListener() {} },
  window: { matchMedia: () => element },
  fetch: () => new Promise(() => {}), // the page starts loading by itself; leave it waiting
  setTimeout() {}, localStorage: { getItem: () => null },
  URLSearchParams, AbortController, Intl, input
});
vm.runInContext(script, page);
vm.runInContext("C = input.config", page);

page.pageRows = vm.runInContext(`(({ spots, forecasts, now }) => {
  const [date] = nextMornings(forecasts[0].daily, now);
  const m = buildMorning(groupByGrid(spots, forecasts), date, now);
  return {
    sunrise: m.sunrise, fog: m.fog, mist: m.mist, empty: m.empty,
    rows: m.rows.map(r => ({
      names: r.spots.map(s => s.name), label: r.label, sky: r.sky, rime: r.rime, hits: r.hits.map(h => h.time)
    }))
  };
})`, page);

(async () => {
  const cases = input.cases.map(page.pageRows);
  const lastChecks = vm.runInContext("input.last_checks.map(c => lastCheck(c.rows, c.now))", page);
  const mornings = vm.runInContext("input.mornings.map(c => nextMornings(c.daily, c.now))", page);
  // First answer 400, as if Open-Meteo no longer accepted "visibility"
  const requests = [];
  page.fetch = async url => {
    requests.push(url);
    return requests.length === 1 ? { status: 400, ok: false } : { status: 200, ok: true, json: async () => [] };
  };
  page.spots = input.request_spots;
  await vm.runInContext("fetchForecast(spots)", page);
  console.log(JSON.stringify({ cases, lastChecks, mornings, requests }));
})();
