// The weekly reports.

const PARTS = {
  executive: "Executive summary",
  product_feedback: "Product feedback",
  content_gaps: "Content gaps",
  ai_risks: "AI risks",
};
const LEFT_OUT = {
  review: "in review",
  held: "held back",
  failed: "failed",
  set_aside: "set aside",
  removed: "removed",
};

async function showReport(week, part) {
  const shown = part in PARTS ? part : "executive";
  const { reports, waiting } = await request("/reports");
  const content = [element("h2", "", "Weekly report")];
  if (waiting) {
    content.push(element("p", "notice", waiting));
  }
  if (reports.length === 0) {
    return content;
  }
  const report = await request(`/reports/${week || reports[0].week}`);
  content.push(makeWeekChoice(reports, report, shown));
  if (report.changed) {
    content.push(element("p", "notice", "Results of this week have changed since the report was written."));
  }
  content.push(makeTabs(report.week, shown));
  if (shown in report.texts) {
    content.push(makeText(shown, report), ...makeTables(shown, report));
  } else {
    const advice = report.can_rebuild ? " Rebuild the report to add it." : "";
    content.push(element("p", "notice", `This part didn't exist yet when the report was written.${advice}`));
  }
  content.push(element("p", "muted", describeLeftOut(report.figures.all)));
  content.push(makeStars({ kind: "report", target: report.week, stars: report.stars }));
  return content;
}

// Links, so that "back" from a conversation returns to the same tab
function makeTabs(week, shown) {
  const links = Object.entries(PARTS).map(([name, title]) => {
    const link = makeLink(`#reports/${week}/${name}`, title);
    link.setAttribute("aria-current", name === shown ? "page" : "false");
    return link;
  });
  const tabs = element("nav", "tabs", "", links);
  tabs.setAttribute("aria-label", "Parts of the report");
  return tabs;
}

function makeTables(name, report) {
  const { products, figures } = report;
  if (name === "product_feedback") {
    const describe = ({ product, type, severity }) => `${products[product]}: ${type}, severity ${severity}`;
    return [makeRows("Complaints and suggestions", "feedback", describe, report)];
  }
  const pages = makeRows("Pages behind claims that weren't found there", "unsupported", ({ page }) => page, report);
  if (name === "content_gaps") {
    const describe = ({ product, topics }) => `${products[product]}: ${topics.join("; ")}`;
    return [makeRows("Topics missing on the pages", "missing_topics", describe, report), pages];
  }
  if (name === "ai_risks") {
    const { claims_checked: checked, not_checked: notChecked } = figures.all;
    const text = `Claims compared with their pages: ${checked}. Answers that couldn't be compared: ${notChecked}.`;
    const refusals = makeRows("Declined or redirected without need", "refusals", ({ kind }) => words(kind), report);
    return [refusals, pages, element("p", "muted", text)];
  }
  return [
    makeHealthBox(report),
    makeBars("What customers wanted", "by_intent", report),
    makeBars("Whether they got it", "by_outcome", report),
  ];
}

function makeWeekChoice(reports, report, shown) {
  const select = element("select");
  select.id = "week";
  for (const { week, start, end } of reports) {
    const option = element("option", "", showDays(start, end));
    option.value = week;
    option.selected = week === report.week;
    select.append(option);
  }
  select.addEventListener("change", () => {
    location.hash = `#reports/${select.value}/${shown}`;
  });
  const label = element("label", "", "Week");
  label.htmlFor = "week";
  const row = element("div", "toolbar", "", [label, select]);
  if (report.can_rebuild) {
    row.append(makeButton("Rebuild", "Writing the report…", () => rebuild(report.week)));
  }
  return row;
}

async function rebuild(week) {
  await request(`/reports/${week}/rebuild`, {});
  if (location.hash.startsWith(`#reports/${week}`)) {
    await showView("The report is up to date.");
  } else {
    location.hash = `#reports/${week}`;
  }
}

// "14 Dec – 20 Dec 2026"
function showDays(start, end) {
  const first = new Date(start).toLocaleDateString("en-GB", { day: "numeric", month: "short", timeZone: "UTC" });
  const last = new Date(end).toLocaleDateString("en-GB", { dateStyle: "medium", timeZone: "UTC" });
  return `${first} – ${last}`;
}

function makeText(name, { texts, left_out_texts: leftOutTexts }) {
  const section = element("section", "text", "", [element("h3", "", PARTS[name])]);
  if (leftOutTexts.includes(name)) {
    section.append(element("p", "notice", "The text didn't pass its checks, so only the figures are shown."));
  }
  let number = 1;
  for (const { text, keys } of texts[name]) {
    const paragraph = element("p", "", text);
    addLinks(paragraph, keys, number);
    number += keys.length;
    section.append(paragraph);
  }
  return section;
}

// [1] [2] ..., starting with `first`
function addLinks(place, keys, first = 1) {
  keys.forEach((key, position) => {
    const number = first + position;
    const link = makeLink(`#conversation/${key}`, `[${number}]`);
    link.setAttribute("aria-label", `Conversation ${number}`);
    place.append(" ", link);
  });
}

// The bots first, then both together
function listGroups(figures) {
  const bots = Object.keys(figures).filter((name) => name !== "all");
  return bots.length === 1 ? bots : [...bots.sort(), "all"];
}

// "+3" or "−2 points". Empty if there is nothing to compare with
function showChange(change, unit = "") {
  if (change === null || change === undefined) {
    return "";
  }
  if (change === 0) {
    return "no change";
  }
  return `${change > 0 ? "+" : "−"}${Math.abs(change)}${unit}`;
}

// These figures always stand together: "didn't need a person" alone would hide customers who gave up
function makeHealthBox({ figures, changes }, before = "the week before") {
  const rows = [
    ["Didn't need a person", "without_person_percent"],
    ["Solved", "solved_percent"],
    ["High frustration", "high_frustration_percent"],
  ];
  const groups = listGroups(figures);
  const head = element("tr", "", "", [element("td"), ...groups.map((group) => makeHead("col", botName(group)))]);
  const body = [head];
  for (const [title, field] of rows) {
    const cells = groups.map((group) => {
      const value = figures[group][field];
      const cell = element("td", "", "", [element("strong", "", value === null ? "–" : `${value}%`)]);
      cell.append(" ", element("span", "change", showChange(changes?.[group]?.[field], " points")));
      return cell;
    });
    body.push(element("tr", "", "", [makeHead("row", title), ...cells]));
  }
  const counts = groups.map((group) => {
    const cell = element("td", "", `${figures[group].counted} `);
    cell.append(element("span", "change", showChange(changes?.[group]?.counted)));
    return cell;
  });
  body.push(element("tr", "", "", [makeHead("row", "Conversations counted"), ...counts]));
  const caption = element("caption", "", changes ? `At a glance, with the change since ${before}` : "At a glance");
  return element("table", "health", "", [caption, element("tbody", "", "", body)]);
}

function makeHead(scope, text) {
  const head = element("th", "", text);
  head.scope = scope;
  return head;
}

function makeBars(title, field, { figures, changes }) {
  const groups = listGroups(figures).filter((group) => group !== "all");
  const names = Object.keys(figures.all[field]).sort((a, b) => figures.all[field][b] - figures.all[field][a]);
  const highest = Math.max(1, ...groups.flatMap((group) => Object.values(figures[group][field])));
  const head = element("tr", "", "", [element("td"), ...groups.map((group) => makeHead("col", botName(group)))]);
  const rows = names.map((name) => {
    const cells = groups.map((group) => {
      const count = figures[group][field][name] || 0;
      const bar = element("span", "bar");
      bar.style.width = `${(70 * count) / highest}%`; // the rest is for the number
      const change = element("span", "change", showChange(changes?.[group]?.[field]?.[name]));
      return element("td", "", "", [bar, element("span", "", ` ${count} `), change]);
    });
    return element("tr", "", "", [makeHead("row", words(name)), ...cells]);
  });
  return element("table", "bars", "", [element("caption", "", title), element("tbody", "", "", [head, ...rows])]);
}

// A list of the figures: what it is about, the count of each bot, and the conversations
function makeRows(title, field, describe, { figures, changes }) {
  const rows = figures.all[field];
  const caption = element("caption", "", title);
  if (rows.length === 0) {
    const none = element("tr", "", "", [element("td", "", "None this week.")]);
    return element("table", "", "", [caption, element("tbody", "", "", [none])]);
  }
  const groups = listGroups(figures).filter((group) => group !== "all");
  const heads = [...groups.map(botName), "Conversations"].map((text) => makeHead("col", text));
  const body = [element("tr", "", "", [element("td"), ...heads])];
  for (const row of rows) {
    const name = rowName(row);
    const cells = groups.map((group) => {
      const same = figures[group][field].find((other) => rowName(other) === name);
      const cell = element("td", "", `${same ? same.count : 0} `);
      cell.append(element("span", "change", changes ? showChange(changes[group]?.[field]?.[name] ?? 0) : ""));
      return cell;
    });
    const links = element("td");
    addLinks(links, row.keys);
    body.push(element("tr", "", "", [makeHead("row", describe(row)), ...cells, links]));
  }
  return element("table", "rows", "", [caption, element("tbody", "", "", body)]);
}

// The name of a row in the changes, such as "aks complaint high"
function rowName({ kind, product, type, severity, page }) {
  return [kind, product, type, severity, page].filter(Boolean).join(" ");
}

function describeLeftOut({ left_out: leftOut, empty }) {
  const parts = Object.entries(leftOut)
    .filter(([, count]) => count > 0)
    .map(([status, count]) => `${count} ${LEFT_OUT[status]}`);
  return `Left out: ${parts.join(", ") || "none"}. ${empty} opened without text.`;
}
