// Reliability, compliance, and what changed.

const CAUSES = { new: "New", gone: "Solved", more: "More", less: "Less" };

// --- reliability ---

async function showReliability() {
  const { apps } = await request("/reliability");
  const list = element("div");
  const filters = makeFilters(apps, (chosen) => list.replaceChildren(incidentTable(chosen), sloTable(chosen)));
  return [element("h2", "", "Reliability"), filters, list];
}

function incidentTable(apps) {
  const rows = [];
  for (const app of apps) {
    const found = app.incidents;
    if (!found) {
      rows.push([appLink(app), showScore(app.score), "No data", "", "", "", "", ""]);
      continue;
    }
    const repeats = found.repeats.map(({ cause, count }) => element("li", "", `${cause}: ${count} times`));
    rows.push([
      appLink(app),
      showScore(app.score),
      ...["sev0", "sev1", "sev2", "open"].map((name) => String(found[name])),
      found.minutes_to_mitigate === null ? "–" : `${found.minutes_to_mitigate} min`,
      repeats.length > 0 ? element("ul", "records", "", repeats) : "–",
    ]);
  }
  const headers = ["Application", "Reliability", "Sev 0", "Sev 1", "Sev 2", "Open", "Median time to mitigate"];
  return makeTable("Incidents of the last 30 days", [...headers, "Repeat incidents"], rows);
}

function sloTable(apps) {
  const rows = [];
  for (const app of apps) {
    for (const slo of app.slos ?? []) {
      const mark = slo.shrinking ? element("span", "mark", "Shrinking quickly") : "";
      rows.push([appLink(app), slo.name, `${slo.target}%`, `${slo.left}%`, mark]);
    }
  }
  return makeTable("SLOs", ["Application", "SLO", "Target", "Error budget left", "Marks"], rows);
}

// --- compliance ---

async function showCompliance() {
  const shown = await request("/compliance");
  const list = element("div");
  const filters = makeFilters(shown.apps, (chosen) => {
    const byId = new Map(chosen.map((app) => [app.id, app]));
    const ofChosen = (items) => items.filter((item) => byId.has(item.app));
    list.replaceChildren(
      actionTable(ofChosen(shown.actions), byId),
      vulnerabilitySection(shown, chosen, byId, ofChosen),
      webTable(ofChosen(shown.web), byId),
    );
  });
  return [element("h2", "", "Compliance"), filters, list];
}

function actionTable(items, byId) {
  const rows = items.map((item) => [
    appLink(byId.get(item.app)),
    recordLink(item.app, item.source, item.record),
    item.title,
    item.severity,
    showDue(item),
  ]);
  const caption = "S360 items that are overdue or due in the next 7 days";
  return makeTable(caption, ["Application", "Record", "Title", "Severity", "Due"], rows);
}

function vulnerabilitySection(shown, chosen, byId, ofChosen) {
  if (shown.vulnerabilities.hidden) {
    return vulnerabilityCounts(chosen, shown.vulnerability_counts);
  }
  const rows = ofChosen(shown.vulnerabilities.items).map((item) => [
    appLink(byId.get(item.app)),
    recordLink(item.app, item.source, item.record),
    item.title,
    item.repository,
    item.cve ?? "–",
    item.severity,
    showDue(item),
  ]);
  const headers = ["Application", "Record", "Title", "Repository", "CVE", "Severity", "Due"];
  return makeTable("Vulnerabilities", headers, rows);
}

function vulnerabilityCounts(apps, counts) {
  const names = ["critical", "high", "medium", "low", "overdue"];
  const rows = [];
  for (const app of apps) {
    const count = counts[app.id];
    if (count && names.some((name) => count[name] > 0)) {
      rows.push([appLink(app), ...names.map((name) => String(count[name]))]);
    }
  }
  const caption = "Number of vulnerabilities. Details are only for the security role";
  return makeTable(caption, ["Application", "Critical", "High", "Medium", "Low", "Overdue"], rows);
}

function webTable(items, byId) {
  const rows = items.map((item) => [
    appLink(byId.get(item.app)),
    recordLink(item.app, item.source, item.record),
    item.title,
    item.type,
    item.severity,
    countText(item.age_days, "day", "days"),
  ]);
  return makeTable("Web issues, oldest first", ["Application", "Website", "Title", "Type", "Severity", "Age"], rows);
}

// --- what changed ---

async function showChanges() {
  const { apps } = await request("/changes");
  const list = element("div");
  const filters = makeFilters(apps, (chosen) => {
    const sections = chosen.map(changeSection);
    list.replaceChildren(...(sections.length > 0 ? sections : [element("p", "", "No overall health has changed.")]));
  });
  const about = "The 10 biggest changes of the overall health in 7 days, and what caused them.";
  return [element("h2", "", "What changed"), element("p", "muted", about), filters, list];
}

function changeSection(app) {
  const rows = [];
  for (const score of app.scores) {
    const title = `${SCORES[score.name]}: ${score.old ?? "no data"} to ${score.new ?? "no data"}`;
    for (const cause of score.causes) {
      rows.push([title, CAUSES[cause.kind], cause.reason, showChange(cause.points)]);
    }
    if (score.causes.length === 0) {
      rows.push([title, "–", "–", "–"]);
    }
  }
  const change = `: ${showChange(app.change)}, from ${app.old} to ${app.new}`;
  const days = `${showDay(app.compared_with)} to ${showDay(app.date)}`;
  return element("section", "", "", [
    element("h3", "", "", [appLink(app), change]),
    makeTable(days, ["Score", "Change", "Cause", "Points"], rows),
  ]);
}
