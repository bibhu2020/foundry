// One application, and one record.

const OUTCOMES = {
  done: "Updated",
  busy: "Is being collected right now",
  waiting: "Waits for a decision",
  checking: "Returned nothing. The whole source is being checked",
  failed: "Couldn't be read",
};
const SOURCE_STATUS = { fresh: "Up to date", stale: "Stale", never: "Not read yet" };
const DUE_STATUS = { overdue: "Overdue", due_soon: "Due soon", later: "Later" };

async function showApplication(id) {
  const app = await request(`/apps/${id}`);
  const about = `${app.organization}, team ${app.team}, tier ${app.tier}`;
  const content = [
    element("h2", "", app.name, [showMarks(app)]),
    element("p", "muted", about),
    makeActions(app),
  ];
  if (app.scores) {
    content.push(scoreTable(app), ...lostPoints(app));
  } else {
    content.push(element("p", "", "No data yet. The scores appear after the first collection."));
  }
  content.push(...trendSection(app.trend), ...openItems(app), sourceTable(app));
  return content;
}

// --- buttons ---

function makeActions(app) {
  const refresh = makeButton("Refresh now", "Reading the sources …", async () => {
    const shown = lastShown;
    const outcomes = await request(`/apps/${app.id}/refresh`, {});
    if (shown === lastShown) {
      await showView(Object.entries(outcomes).map(([source, outcome]) => `${sourceName(source)}: ${OUTCOMES[outcome]}`));
    }
  });
  refresh.querySelector("button").disabled = !me.has_lock;

  const form = makeWrongScoreForm(app);
  form.hidden = true;
  const open = element("button", "", "This score seems wrong");
  open.type = "button";
  open.setAttribute("aria-expanded", "false");
  open.addEventListener("click", () => {
    form.hidden = !form.hidden;
    open.setAttribute("aria-expanded", String(!form.hidden));
    if (!form.hidden) {
      form.querySelector("select").focus();
    }
  });
  const buttons = element("div", "toolbar", "", [refresh, element("span", "action", "", [open])]);
  return element("div", "", "", [buttons, form]);
}

function makeWrongScoreForm(app) {
  const options = Object.entries(SCORES).map(([name, title]) => new Option(title, name));
  const select = element("select", "", "", options);
  const comment = element("textarea");
  comment.required = true;
  comment.maxLength = 1000;
  comment.rows = 4;
  const saved = element("p");
  saved.setAttribute("role", "status");
  const form = element("form", "wrong-score");
  const send = makeButton("Send", "Sending …", async () => {
    saved.textContent = "";
    if (!form.reportValidity()) {
      return;
    }
    await request(`/apps/${app.id}/wrong-score`, { score: select.value, comment: comment.value });
    comment.value = "";
    saved.textContent = "Saved. Thank you.";
  });
  form.addEventListener("submit", (event) => event.preventDefault());
  form.append(
    element("label", "", "Which score?", [select]),
    element("label", "", "What is wrong?", [comment]),
    element("p", "muted", "Please don't write names of persons. CVE numbers and email addresses are removed."),
    send,
    saved,
  );
  return form;
}

// --- scores ---

function scoreTable(app) {
  const rows = Object.entries(SCORES).map(([name, title]) => {
    const score = app.scores[name];
    return [title, showScore(score), showChange(score.change)];
  });
  const since = app.compared_with ? `Since ${showDay(app.compared_with)}` : "7 days";
  return makeTable(`Scores of ${showDay(app.date)}`, ["Score", "Value", since], rows);
}

function lostPoints(app) {
  const tables = [];
  for (const [name, parts] of Object.entries(app.parts)) {
    for (const part of parts) {
      const rows = part.lost.map((line) => [line.reason, `−${line.points}`, showLineRecords(app, line)]);
      const partTitle = parts.length > 1 ? `${SCORES[name]}, ${part.name}` : SCORES[name];
      const title = `${partTitle}: ${part.value} of 100`;
      if (rows.length > 0) {
        tables.push(makeTable(title, ["Reason", "Points", "Records"], rows));
      }
    }
  }
  if (app.left_out > 0) {
    const records = countText(app.left_out, "record was", "records were");
    tables.push(element("p", "", `${records} left out of the scores, because a date is missing.`));
  }
  const nothing = element("p", "", "No points were lost.");
  return [element("h3", "", "Lost points"), ...(tables.length > 0 ? tables : [nothing])];
}

function showLineRecords(app, line) {
  if (line.records.length === 0) {
    return element("span", "muted", "Only for the security role");
  }
  const links = line.records.map((record) => element("li", "", "", [recordLink(app.id, line.source, record)]));
  return element("ul", "records", "", links);
}

function trendSection(trend) {
  if (trend.length === 0) {
    return [];
  }
  const days = daysUntil(Date.now(), 90);
  const charts = Object.entries(SCORES).map(([name, title]) => drawTrend(title, days, trend, name));
  const rows = trend.toReversed().map((day) => {
    const values = Object.keys(SCORES).map((name) => String(day.values[name] ?? "–"));
    return [showDay(day.date), ...values, String(day.rules_version)];
  });
  const table = makeTable("Values of each day", ["Day", ...Object.values(SCORES), "Rules version"], rows);
  return [
    element("h3", "", "Last 90 days"),
    element("div", "charts", "", charts),
    makeDetails("Show the values as a table", table),
  ];
}

// --- open items and sources ---

function openItems(app) {
  const content = [element("h3", "", "Open items")];
  for (const { name, open } of app.sources) {
    if (name === "slo") {
      continue; // daily results have no open items
    }
    if (open.hidden) {
      content.push(element("p", "", `${sourceName(name)}: ${open.count}. Details are only for the security role.`));
    } else if (open.count === 0) {
      content.push(element("p", "", `${sourceName(name)}: none`));
    } else {
      content.push(makeDetails(`${sourceName(name)}: ${open.count}`, openTable(app, name, open.items)));
    }
  }
  return content;
}

function openTable(app, source, items) {
  const rows = items.map((item) => [
    recordLink(app.id, source, item.record),
    item.title,
    String(item.severity ?? "–"),
    item.since ? showDay(item.since) : "–",
    showDue(item),
  ]);
  return makeTable(sourceName(source), ["Record", "Title", "Severity", "Since", "Due"], rows);
}

function showDue(item) {
  if (!item.due) {
    return "–";
  }
  const className = item.status === "later" ? "" : `due ${item.status}`;
  return element("span", className, `${DUE_STATUS[item.status]}, ${showTime(item.due)}`);
}

function sourceTable(app) {
  const rows = app.sources.map((source) => [
    sourceName(source.name),
    SOURCE_STATUS[source.status],
    source.read_at ? showTime(source.read_at) : "–",
    source.ids.length > 0 ? source.ids.join(", ") : "Only for the security role",
  ]);
  return makeTable("Sources", ["Source", "Status", "Last read", "IDs in the source"], rows);
}

// --- one record ---

async function showRecord(appId, source, record) {
  const shown = await request(`/records/${appId}/${source}/${record}`); // still encoded
  const rows = [];
  let items = null;
  for (const [name, value] of Object.entries(shown.record)) {
    if (Array.isArray(value)) {
      items = value;
    } else {
      rows.push([fieldName(name), showValue(value)]);
    }
  }
  const content = [
    element("h2", "", `${sourceName(source)}: ${shown.record.id}`),
    element("p", "", "Record of ", [makeLink(`#/app/${appId}`, shown.app)]),
    makeTable(`As collected on ${showTime(shown.collected_at)}`, ["Field", "Value"], rows),
  ];
  if (items && items.length > 0) {
    const names = Object.keys(items[0]);
    const itemRows = items.map((item) => names.map((name) => showValue(item[name])));
    content.push(makeTable("Issues", names.map(fieldName), itemRows));
  }
  return content;
}

// "fix_by" -> "Fix by"
function fieldName(name) {
  const text = name.replaceAll("_", " ").replace(/\b(id|cve)\b/, (word) => word.toUpperCase());
  return text.charAt(0).toUpperCase() + text.slice(1);
}

function showValue(value) {
  if (value === null) {
    return "–";
  }
  const isTime = /^\d{4}-\d\d-\d\dT/.test(value); // such as 2026-12-27T10:00:00+00:00
  return isTime ? showTime(value) : String(value);
}
