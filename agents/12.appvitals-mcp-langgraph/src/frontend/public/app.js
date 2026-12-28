// Helpers for all pages, and the choice of the page.
// Every text goes in through textContent, never innerHTML: titles can contain code.

const NO_CONNECTION = "I can't reach AppVitals. Is the web server still running?";
const NO_LOCK = "Another AppVitals is collecting. You can read, but not refresh.";
const SCORES = {
  overall: "Overall",
  reliability: "Reliability",
  sla: "SLA",
  security: "Security",
  web: "Web",
};
const SOURCES = {
  icm: "Incidents (IcM)",
  slo: "SLO results",
  ado: "Requests (Azure DevOps)",
  s360: "S360",
  governance: "Vulnerabilities (governance)",
  web: "Web compliance",
};

// A source that was added later has no title here
function sourceName(source) {
  return SOURCES[source] ?? source;
}

const view = document.getElementById("view");
let lastShown = 0; // counts the pages, so that a slow one can't replace a newer one
let me = { role: "everyone", has_lock: true };

// --- requests ---

async function request(path, body) {
  const options = {};
  if (body) {
    options.method = "POST";
    options.headers = { "Content-Type": "application/json" };
    options.body = JSON.stringify(body);
  }
  let response;
  try {
    response = await fetch(`/api${path}`, options);
  } catch {
    throw new Error(NO_CONNECTION);
  }
  if (response.status === 204) {
    return null;
  }
  const answer = await response.json().catch(() => ({}));
  if (!response.ok) {
    const notFound = response.status === 404 ? "This doesn't exist, or no longer." : "Something went wrong.";
    throw new Error(answer.text || notFound);
  }
  return answer;
}

// --- building blocks ---

function element(tag, className = "", text = "", children = []) {
  const made = document.createElement(tag);
  made.className = className;
  made.textContent = text;
  made.append(...children);
  return made;
}

function makeLink(address, text) {
  const link = element("a", "", text);
  link.href = address;
  return link;
}

function appLink(app) {
  return makeLink(`#/app/${app.id}`, app.name);
}

function recordLink(appId, source, record, text = record) {
  return makeLink(`#/record/${appId}/${source}/${encodeURIComponent(record)}`, text);
}

// A button that is disabled and says so while `action` runs. An error appears beside it.
function makeButton(text, busyText, action) {
  const button = element("button", "", text);
  button.type = "button";
  const message = element("span", "failure");
  message.setAttribute("role", "alert");
  button.addEventListener("click", async () => {
    button.disabled = true;
    button.textContent = busyText;
    message.textContent = "";
    try {
      await action();
    } catch (error) {
      message.textContent = error.message;
    }
    button.disabled = false;
    button.textContent = text;
  });
  return element("span", "action", "", [button, message]);
}

// `rows` are lists of cells, each a text or an element. The first cell of a row is its header.
function makeTable(caption, headers, rows) {
  const headCells = headers.map((header) => {
    const cell = element("th", "", header);
    cell.scope = "col";
    return cell;
  });
  const head = element("thead", "", "", [element("tr", "", "", headCells)]);
  const body = element("tbody", "", "", rows.map(makeRow));
  const table = element("table", "", "", [element("caption", "", caption), head, body]);
  const box = element("div", "wide", "", [table]);
  if (rows.length === 0) {
    box.append(element("p", "muted", "Nothing to show."));
  }
  return box;
}

function makeRow(cells) {
  const made = cells.map((content, position) => {
    const cell = element(position === 0 ? "th" : "td");
    if (position === 0) {
      cell.scope = "row";
    }
    cell.append(content);
    return cell;
  });
  return element("tr", "", "", made);
}

function makeDetails(title, content) {
  return element("details", "", "", [element("summary", "", title), content]);
}

// --- texts ---

function countText(count, one, many) {
  return `${count} ${count === 1 ? one : many}`;
}

// "2026-12-27" -> "27 Dec 2026"
function showDay(day) {
  return new Date(day).toLocaleDateString("en-GB", { dateStyle: "medium", timeZone: "UTC" });
}

function showTime(time) {
  const options = { dateStyle: "medium", timeStyle: "short", timeZone: "UTC" };
  return `${new Date(time).toLocaleString("en-GB", options)} UTC`;
}

function showChange(change) {
  if (change === null) {
    return "–";
  }
  if (change === "not_comparable") {
    return "new rules";
  }
  return change > 0 ? `+${change}` : String(change).replace("-", "−");
}

// The number and the word, never only the color
function showScore(score) {
  if (score.state === "not_applicable") {
    return element("span", "muted", "Doesn't apply");
  }
  if (score.value === null) {
    return element("span", "muted", "No data");
  }
  const parts = [element("span", `score ${score.color}`, `${score.value} ${score.color}`)];
  if (score.state === "stale") {
    parts.push(element("span", "muted", ` stale since ${showDay(score.as_of)}`));
  }
  return element("span", "", "", parts);
}

function showMarks(app) {
  const marks = [];
  if (app.several_problems) {
    marks.push(`${app.red_scores} problems`);
  }
  if (app.incomplete) {
    marks.push("Incomplete");
  }
  return element("span", "", "", marks.map((mark) => element("span", "mark", mark)));
}

// --- filters, which work in the browser and stay in the address ---

const FILTERS = { organization: "Organization", team: "Team", tier: "Tier", color: "Color" };

// Calls `showApps` with the applications that fit, now and after each choice
function makeFilters(apps, showApps) {
  const chosen = readAddress().filters;
  const labels = Object.entries(FILTERS).map(([name, title]) => {
    const values = [...new Set(apps.map((app) => String(app[name] ?? "no data")))].sort();
    const options = values.map((value) => new Option(value, value));
    const select = element("select", "", "", [new Option("All", ""), ...options]);
    select.value = values.includes(chosen.get(name)) ? chosen.get(name) : "";
    select.addEventListener("change", () => {
      if (select.value) {
        chosen.set(name, select.value);
      } else {
        chosen.delete(name);
      }
      const page = location.hash.split("?")[0] || "#/";
      history.replaceState(null, "", chosen.size > 0 ? `${page}?${chosen}` : page);
      update();
    });
    return element("label", "", title, [select]);
  });

  function update() {
    const fits = (app) => [...chosen].every(([name, value]) => String(app[name] ?? "no data") === value);
    showApps(apps.filter(fits));
  }

  update();
  return element("div", "filters", "", labels);
}

// --- pages ---

const VIEWS = {
  "": showPortfolio,
  app: showApplication,
  record: showRecord,
  reliability: showReliability,
  compliance: showCompliance,
  changes: showChanges,
  quality: showQuality,
  reports: showReports,
};

// "#/app/live-chat?tier=1" -> its parts and its filters
function readAddress() {
  const [path, query] = location.hash.replace(/^#\/?/, "").split("?");
  const known = new URLSearchParams(query);
  const filters = new URLSearchParams([...known].filter(([name]) => name in FILTERS));
  return { parts: path.split("/"), filters };
}

async function showMe() {
  me = await request("/me");
  document.getElementById("role").textContent = `Role: ${me.role}`;
  document.getElementById("no-lock").textContent = me.has_lock ? "" : NO_LOCK;
}

async function showView(notes = []) {
  const [name, ...rest] = readAddress().parts;
  lastShown += 1;
  const number = lastShown;
  view.replaceChildren(element("p", "muted", "Loading …"));
  for (const link of document.querySelectorAll("nav a")) {
    link.setAttribute("aria-current", link.hash === `#/${name}` ? "page" : "false");
  }
  let content;
  try {
    if (!Object.hasOwn(VIEWS, name)) {
      throw new Error("This page doesn't exist.");
    }
    await showMe();
    content = await VIEWS[name](...rest);
  } catch (error) {
    content = [element("p", "failure", error.message)];
  }
  if (number !== lastShown) {
    return;
  }
  if (notes.length > 0) {
    const lines = notes.map((note) => element("li", "", note));
    content.unshift(element("ul", "notice", "", lines));
  }
  view.replaceChildren(...content);
  view.focus({ preventScroll: true });
  window.scrollTo(0, 0);
}

window.addEventListener("hashchange", () => showView());
showView();
