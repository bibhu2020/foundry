// The list of reports, one report, and its review.

const REPORT_STATUS = {
  draft: "Draft, not reviewed yet",
  approved: "Approved",
  withdrawn: "Withdrawn",
  replaced: "Replaced by a newer version",
};
const NO_TEXT = "This text was left out, because it didn't pass the checks. A reviewer can write it.";

async function showReports(period, id) {
  if (id) {
    return showReport(await request(`/reports/${period}/${id}`));
  }
  const reports = await request("/reports");
  return [
    element("h2", "", "Reports"),
    reportList("To review", reports, "draft"),
    reportList("Approved", reports, "approved"),
    reportList("Withdrawn", reports, "withdrawn"),
  ];
}

function reportList(title, reports, status) {
  const rows = [];
  for (const report of reports.filter((candidate) => candidate.status === status)) {
    const link = makeLink(`#/reports/${report.period}/${report.id}`, reportName(report));
    const cells = [link, report.period, String(report.version), showTime(report.created_at)];
    rows.push(status === "withdrawn" ? [...cells, report.withdrawn_reason] : cells);
  }
  const headers = ["Report", "Period", "Version", "Written"];
  return makeTable(title, status === "withdrawn" ? [...headers, "Reason"] : headers, rows);
}

function reportName(report) {
  return report.kind === "weekly" ? `Weekly report, ${report.organization}` : "Monthly report";
}

// --- one report ---

function showReport(report) {
  const { facts } = report;
  const apps = new Map(facts.apps.map((app) => [app.id, app]));
  const texts = new Map(report.texts.map((text) => [text.key, makeText(report, text)]));
  const content = [
    element("h2", "", `${reportName(report)}, ${report.period}`),
    element("p", "muted", describeMoment(report)),
    makeReview(report, texts),
    texts.get("summary").box,
  ];
  if (report.kind === "weekly") {
    content.push(...weeklyFacts(facts, apps, texts));
  } else {
    content.push(...monthlyFacts(report, apps, texts));
  }
  content.push(...missingData(facts, apps));
  return [element("article", report.kind, "", content)];
}

function describeMoment(report) {
  const { end, latest_result: latest } = report.facts.moment;
  const figures = `The figures count for the end of ${showDay(new Date(new Date(end) - 1))}.`;
  const missing = report.end.slice(0, 10) === nextDay(latest) ? "" : ` The latest results are of ${showDay(latest)}.`;
  return `${REPORT_STATUS[report.status]}, version ${report.version}. ${figures}${missing}`;
}

// "2026-12-27" -> "2026-12-28"
function nextDay(day) {
  return new Date(new Date(day).getTime() + 24 * 3600 * 1000).toISOString().slice(0, 10);
}

// A heading with the text, or with a field for it while the report is a draft
function makeText(report, { key, title, text }) {
  const heading = element("h3", "", title);
  if (report.status !== "draft") {
    return { box: element("section", "", "", [heading, element("p", text ? "" : "muted", text ?? NO_TEXT)]) };
  }
  const field = element("textarea");
  field.value = text ?? "";
  field.rows = 4;
  field.maxLength = 2000;
  field.setAttribute("aria-label", title);
  field.dataset.key = key;
  const note = text ? "" : element("p", "muted", NO_TEXT);
  return { field, box: element("section", "", "", [heading, note, field]) };
}

// --- review ---

function makeReview(report, texts) {
  const path = `/reports/${report.period}/${report.id}`;
  if (report.status === "draft") {
    return draftButtons(report, path, [...texts.values()].map((text) => text.field));
  }
  if (report.status === "approved") {
    return element("div", "review", "", [makeStars(report, path), withdrawForm(report, path)]);
  }
  if (report.status === "withdrawn") {
    const correct = makeButton("Correct this report", "Creating a new version …", async () => {
      const created = await request(`${path}/correct`, {});
      location.hash = `#/reports/${created.period}/${created.id}`;
    });
    const reason = element("p", "notice", `Withdrawn on ${showTime(report.withdrawn_at)}: ${report.withdrawn_reason}`);
    return element("div", "review", "", [reason, correct]);
  }
  return "";
}

function draftButtons(report, path, fields) {
  const save = makeButton("Save texts", "Saving …", async () => {
    const texts = Object.fromEntries(fields.map((field) => [field.dataset.key, field.value]));
    await request(`${path}/texts`, { etag: report.etag, texts });
    await showView(["The texts are saved"]);
  });
  const approve = makeButton("Approve", "Approving …", async () => {
    if (fields.some((field) => field.value !== savedText(report, field))) {
      throw new Error("Save your texts first.");
    }
    await request(`${path}/approve`, { etag: report.etag });
    await showView(["The report is approved"]);
  });
  const about = "You can change the texts, but not the figures. After approving, the report doesn't change any more.";
  return element("div", "review", "", [element("p", "", about), element("div", "toolbar", "", [save, approve])]);
}

function savedText(report, field) {
  return report.texts.find((text) => text.key === field.dataset.key).text ?? "";
}

function withdrawForm(report, path) {
  const reason = element("textarea");
  reason.rows = 2;
  reason.maxLength = 500;
  const button = makeButton("Withdraw", "Withdrawing …", async () => {
    if (!reason.value.trim()) {
      throw new Error("Please write a reason.");
    }
    await request(`${path}/withdraw`, { etag: report.etag, reason: reason.value });
    await showView(["The report is withdrawn"]);
  });
  const label = element("label", "", "Why is it withdrawn? Please don't write names of persons.", [reason]);
  return makeDetails("Withdraw this report", element("div", "", "", [label, button]));
}

function makeStars(report, path) {
  const message = element("span", "muted");
  message.setAttribute("role", "status");
  const buttons = [1, 2, 3, 4, 5].map((stars) => {
    const button = element("button");
    button.type = "button";
    button.setAttribute("aria-label", countText(stars, "star", "stars"));
    button.addEventListener("click", async () => {
      message.textContent = "Saving …";
      try {
        await request(`${path}/stars`, { stars });
        fillStars(buttons, stars);
        message.textContent = "Saved. Choose again to change it.";
      } catch (error) {
        message.textContent = error.message;
      }
    });
    return button;
  });
  fillStars(buttons, report.stars);
  const group = element("div", "stars", "", [element("span", "", "Rate this report"), ...buttons, message]);
  group.setAttribute("role", "group");
  group.setAttribute("aria-label", "Rate this report");
  return group;
}

function fillStars(buttons, chosen) {
  buttons.forEach((button, position) => {
    button.textContent = position < chosen ? "★" : "☆";
    button.setAttribute("aria-pressed", String(position + 1 === chosen));
  });
}

// --- weekly ---

function weeklyFacts(facts, apps, texts) {
  const explained = [...new Set([...facts.attention, ...facts.losses])];
  return [
    element("h3", "", "Applications to look at"),
    ...explained.map((id) => explainedApp(apps.get(id), facts, texts.get(`cause:${id}`))),
    portfolioTable(facts.apps),
    newIncidents(facts, apps),
    dueSoon(facts, apps),
  ];
}

function explainedApp(app, facts, text) {
  const { overall } = app.scores;
  const attention = facts.attention.includes(app.id);
  const about = `Owner: ${app.team}. ${attention ? "One of the lowest" : "One of the biggest losses"}. `;
  const line = element("p", "", about, [showScore(overall), ` ${changeSentence(overall.change)}`]);
  const [heading, ...rest] = text.box.childNodes;
  heading.replaceChildren(appLink(app), showMarks(app));
  return element("section", "explained", "", [heading, line, ...rest, changeList(facts.changes[app.id])]);
}

function changeSentence(change) {
  if (change === null) {
    return "No earlier value to compare.";
  }
  if (change === 0) {
    return "Unchanged in this period.";
  }
  return change === "not_comparable" ? "Not comparable, because the rules changed." : `${showChange(change)} in this period.`;
}

function changeList(changes) {
  const lines = changes.map((change) => {
    const text = `${SCORES[change.score]}, ${CAUSES[change.kind].toLowerCase()}: ${change.reason} (${showChange(change.points)})`;
    return element("li", "", text);
  });
  return element("ul", "changes", "", lines);
}

function newIncidents(facts, apps) {
  const rows = facts.incidents.map((incident) => [
    recordLink(incident.app, incident.source, incident.id),
    appLink(apps.get(incident.app)),
    String(incident.severity),
    incident.title,
    incident.minutes === null ? "Open" : `${incident.minutes} min`,
  ]);
  return makeTable("New incidents of Sev 0 to 2", ["Record", "Application", "Sev", "Title", "Time to mitigate"], rows);
}

function dueSoon(facts, apps) {
  const rows = facts.due_soon.map((item) => [
    recordLink(item.app, item.source, item.id),
    appLink(apps.get(item.app)),
    item.team,
    item.title,
    showTime(item.due),
  ]);
  for (const [id, count] of Object.entries(facts.vulnerabilities_due)) {
    const app = apps.get(id);
    rows.push([countText(count, "vulnerability", "vulnerabilities"), appLink(app), app.team, "–", "–"]);
  }
  return makeTable("Due in the next 7 days", ["Record", "Application", "Owner", "Title", "Due"], rows);
}

// --- monthly ---

function monthlyFacts(report, apps, texts) {
  const { facts } = report;
  return [
    trendOfAll(report),
    organizationTable(facts.organizations),
    texts.get("themes").box,
    repeatTable(facts.repeats, apps),
    texts.get("risks").box,
    element("p", "", "Lowest overall health: ", joinLinks(facts.attention.map((id) => apps.get(id)))),
    texts.get("actions").box,
    element("h3", "", "Appendix"),
    ...facts.organizations.map((organization) => appendix(organization, facts.apps)),
  ];
}

function joinLinks(apps) {
  return apps.flatMap((app, position) => (position === 0 ? [appLink(app)] : [", ", appLink(app)]));
}

function trendOfAll(report) {
  const { trend, rules_changed_on: changes } = report.facts;
  const lastDay = new Date(new Date(report.end) - 1);
  const days = daysUntil(lastDay.getTime(), lastDay.getUTCDate());
  const values = trend.map((day) => ({
    date: day.date,
    values: { average: day.average },
    rules_version: changes.filter((change) => change <= day.date).length,
  }));
  const rows = trend.map((day) => [
    showDay(day.date),
    ...["average", "green", "amber", "red", "no_data"].map((name) => String(day[name] ?? "–")),
  ]);
  const headers = ["Day", "Average", "Green", "Amber", "Red", "Without data"];
  return element("section", "", "", [
    element("h3", "", "Trend of all applications"),
    drawTrend("Average overall health", days, values, "average"),
    makeDetails("Show the values as a table", makeTable("Applications by color", headers, rows)),
  ]);
}

function organizationTable(organizations) {
  const rows = organizations.map((figures) => {
    const found = figures.vulnerabilities;
    return [
      figures.name,
      String(figures.average ?? "No data"),
      showChange(figures.change),
      figures.budget_left === null ? "–" : `${figures.budget_left}%`,
      String(figures.slos_without_budget),
      `${figures.actions_overdue} of ${figures.actions_open}`,
      `${found.critical} / ${found.high} / ${found.medium} / ${found.low}`,
      String(found.overdue),
      String(figures.web_issues),
    ];
  });
  const headers = [
    "Organization",
    "Average health",
    "Change",
    "Error budget left",
    "SLOs without budget",
    "S360 items overdue",
    "Vulnerabilities (critical / high / medium / low)",
    "Overdue",
    "Web issues",
  ];
  return makeTable("Organizations", headers, rows);
}

function repeatTable(repeats, apps) {
  const rows = repeats.map((repeat) => [
    repeat.cause,
    String(repeat.count),
    element("span", "", "", joinLinks(repeat.apps.map((id) => apps.get(id)))),
  ]);
  return makeTable("Repeat incidents of the last 30 days", ["Cause", "Incidents", "Applications"], rows);
}

function appendix(organization, apps) {
  const own = apps.filter((app) => app.organization === organization.name);
  return element("section", "", "", [element("h4", "", organization.name), portfolioTable(own, "Change")]);
}

// --- both ---

function missingData(facts, apps) {
  const lines = [];
  for (const { app, score, as_of: asOf } of facts.stale) {
    lines.push(`${apps.get(app).name}: ${SCORES[score]} is stale since ${showDay(asOf)}`);
  }
  for (const { app, score } of facts.no_data) {
    lines.push(`${apps.get(app).name}: no data for ${score === "all" ? "any score" : SCORES[score]}`);
  }
  if (lines.length === 0) {
    return [element("p", "muted", "No source was stale, and no data was missing.")];
  }
  const items = lines.map((line) => element("li", "", line));
  return [element("h3", "", "Stale sources and missing data"), element("ul", "", "", items)];
}
