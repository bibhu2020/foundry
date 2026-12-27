// What is wrong with the data of each source, and data that waits for a decision.

const PLAN_STATUS = {
  approved: "Approved",
  changed: "Changed since it was approved. The source isn't collected until someone approves the plan again.",
  "not approved": "Not approved. The source isn't collected.",
  wrong: "Contains mistakes. The source isn't collected.",
};

async function showQuality() {
  const { sources, names } = await request("/quality");
  return [element("h2", "", "Data quality"), ...sources.map((source) => qualitySection(source, names))];
}

function qualitySection(source, names) {
  const listNames = (ids) => ids.map((id) => names[id]).join(", ");
  const facts = [
    ["Plan", PLAN_STATUS[source.plan] ?? source.plan],
    ["Schedule", source.schedule ?? "–"],
    ["Last collection", source.completed_at ? showTime(source.completed_at) : "Never"],
  ];
  if (source.failure) {
    facts.push(["Failed", `${source.failure.reason}, ${showTime(source.failure.at)}`]);
  }
  if (source.rejected) {
    facts.push(["Rejected", "The last data was rejected. The old data stays until the next normal collection."]);
  }
  if (source.stale.length > 0) {
    facts.push([`Stale (${source.stale.length})`, listNames(source.stale)]);
  }
  if (source.never.length > 0) {
    facts.push([`Not read yet (${source.never.length})`, listNames(source.never)]);
  }
  const content = [element("h3", "", SOURCES[source.name] ?? source.name)];
  if (source.waiting) {
    content.push(waitingBox(source));
  }
  content.push(makeTable("Plan and collection", ["What", "State"], facts));

  const appName = (id) => names[id] ?? id;
  content.push(
    unknownRecords(source.unknown),
    problemList("Records that couldn't be converted", source.errors, ["Application", "Record", "Field"], (item) => [
      appName(item.app_id),
      item.record,
      item.field,
    ]),
    problemList("Names of the catalog that the source doesn't know", source.missing, ["Application", "Name"], (item) => [
      appName(item.app_id),
      item.catalog_id,
    ]),
    problemList("Records left out, because a date is missing", source.incomplete, ["Application", "Record", "Field"], (item) => [
      appName(item.app_id),
      item.record,
      item.field,
    ]),
  );
  return element("section", "quality", "", content);
}

// These records are shown as received, so their fields differ from source to source
function unknownRecords(list) {
  const fields = Object.keys(list.items[0] ?? {}).filter((name) => !Array.isArray(list.items[0][name]));
  const makeCells = (item) => fields.map((name) => showValue(item[name] ?? null));
  return problemList("Records that belong to no application", list, fields.map(fieldName), makeCells);
}

// A closed list. Nothing is shown if it is empty
function problemList(title, list, headers, makeCells) {
  if (list.count === 0) {
    return "";
  }
  const heading = `${title}: ${list.count}`;
  if (list.hidden) {
    return element("p", "", `${heading}. Details are only for the security role.`);
  }
  const shortened = list.items.length < list.count ? `, the first ${list.items.length}` : "";
  return makeDetails(heading, makeTable(`${title}${shortened}`, headers, list.items.map(makeCells)));
}

function waitingBox(source) {
  const { collection, at, had, empty } = source.waiting;
  const text =
    `New data of ${showTime(at)} waits for a decision: ${empty} of ${had} applications that had records ` +
    "now have none. The source may be broken. Until you decide, the old data stays.";
  const decide = async (accept) => {
    await request(`/quality/${source.name}/decision`, { collection, accept });
    await showView([`${SOURCES[source.name]}: ${accept ? "the new data is used now" : "the new data was rejected"}`]);
  };
  const buttons = [
    makeButton("Use this data", "Saving …", () => decide(true)),
    makeButton("Reject this data", "Saving …", () => decide(false)),
  ];
  for (const button of buttons) {
    button.querySelector("button").disabled = !me.has_lock;
  }
  return element("div", "notice", "", [element("p", "", text), element("div", "toolbar", "", buttons)]);
}
