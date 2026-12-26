// The weekly reports.

const TITLES = { executive: "Executive summary" };
const LEFT_OUT = {
  review: "in review",
  held: "held back",
  failed: "failed",
  set_aside: "set aside",
  removed: "removed",
};

async function showReport(week) {
  const { reports, waiting } = await request("/reports");
  const content = [element("h2", "", "Weekly report")];
  if (waiting) {
    content.push(element("p", "notice", waiting));
  }
  if (reports.length === 0) {
    return content;
  }
  const report = await request(`/reports/${week || reports[0].week}`);
  content.push(makeWeekChoice(reports, report));
  if (report.changed) {
    content.push(element("p", "notice", "Results of this week have changed since the report was written."));
  }
  for (const [name, paragraphs] of Object.entries(report.texts)) {
    content.push(makeText(name, paragraphs, report.left_out_texts));
  }
  content.push(makeHealthBox(report));
  content.push(makeBars("What customers wanted", "by_intent", report));
  content.push(makeBars("Whether they got it", "by_outcome", report));
  content.push(element("p", "muted", describeLeftOut(report.figures.all)));
  return content;
}

function makeWeekChoice(reports, report) {
  const select = element("select");
  select.id = "week";
  for (const { week, start, end } of reports) {
    const option = element("option", "", showDays(start, end));
    option.value = week;
    option.selected = week === report.week;
    select.append(option);
  }
  select.addEventListener("change", () => {
    location.hash = `#reports/${select.value}`;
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
  if (location.hash === `#reports/${week}`) {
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

function makeText(name, paragraphs, leftOutTexts) {
  const section = element("section", "text", "", [element("h3", "", TITLES[name] || words(name))]);
  if (leftOutTexts.includes(name)) {
    section.append(element("p", "notice", "The text didn't pass its checks, so only the figures are shown."));
  }
  let number = 0;
  for (const { text, keys } of paragraphs) {
    const paragraph = element("p", "", text);
    for (const key of keys) {
      number += 1;
      const link = makeLink(`#conversation/${key}`, `[${number}]`);
      link.setAttribute("aria-label", `Conversation ${number}`);
      paragraph.append(" ", link);
    }
    section.append(paragraph);
  }
  return section;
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
function makeHealthBox({ figures, changes }) {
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
  const caption = element("caption", "", changes ? "At a glance, with the change since the week before" : "At a glance");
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

function describeLeftOut({ left_out: leftOut, empty }) {
  const parts = Object.entries(leftOut)
    .filter(([, count]) => count > 0)
    .map(([status, count]) => `${count} ${LEFT_OUT[status]}`);
  return `Left out: ${parts.join(", ") || "none"}. ${empty} opened without text.`;
}
