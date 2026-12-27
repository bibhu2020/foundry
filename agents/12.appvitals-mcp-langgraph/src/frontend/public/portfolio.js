// All applications, the worst first.

async function showPortfolio() {
  const { apps } = await request("/portfolio");
  const summary = element("p", "summary");
  summary.setAttribute("role", "status");
  const list = element("div");
  const filters = makeFilters(apps, (chosen) => {
    summary.textContent = summarize(chosen);
    list.replaceChildren(portfolioTable(chosen));
  });
  return [element("h2", "", "Portfolio"), summary, filters, list];
}

// "42 applications: 34 green, 7 amber, 1 red"
function summarize(apps) {
  const counts = [];
  for (const color of ["green", "amber", "red"]) {
    const count = apps.filter((app) => app.color === color).length;
    if (count > 0) {
      counts.push(`${count} ${color}`);
    }
  }
  const without = apps.filter((app) => app.color === null).length;
  if (without > 0) {
    counts.push(`${without} without data`);
  }
  const total = countText(apps.length, "application", "applications");
  return counts.length > 0 ? `${total}: ${counts.join(", ")}` : total;
}

function portfolioTable(apps, changeTitle = "7 days") {
  const before = apps.map((app) => app.compared_with ?? "").sort().at(-1);
  const newest = apps.map((app) => app.date ?? "").sort().at(-1);
  const rows = apps.map((app) => {
    const name = element("span", "", "", [appLink(app)]);
    if (app.date && app.date !== newest) {
      name.append(element("span", "muted", ` result of ${showDay(app.date)}`));
    }
    if (!app.scores) {
      return [name, app.team, String(app.tier), "No data", "–", "–", "–", "–", "–", ""];
    }
    const { overall, reliability, sla, security, web } = app.scores;
    return [
      name,
      app.team,
      String(app.tier),
      showScore(overall),
      showChange(overall.change),
      showScore(reliability),
      showScore(sla),
      showScore(security),
      showScore(web),
      showMarks(app),
    ];
  });
  const headers = ["Application", "Team", "Tier", "Overall", changeTitle, "Reliability", "SLA", "Security", "Web", "Marks"];
  const compared = before ? `, compared with ${showDay(before)}` : "";
  return makeTable(newest ? `Results of ${showDay(newest)}${compared}, lowest first` : "Results", headers, rows);
}
