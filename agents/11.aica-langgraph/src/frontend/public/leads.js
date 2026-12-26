// The customers who want to buy and agreed to be contacted.

const COLUMNS = ["Company", "Score", "Buying signals", "Product", "Competitors", "Ended", "Conversation"];

async function showLeads() {
  const leads = await request("/leads");
  const about =
    "Only customers who agreed to be contacted. The score goes from 0 to 100. " +
    "A result on the review list appears here after its review.";
  const content = [element("h2", "", "Leads"), element("p", "muted", about)];
  if (leads.length === 0) {
    return [...content, element("p", "", "There are no leads at the moment.")];
  }
  const head = element("tr", "", "", COLUMNS.map((name) => makeHead("col", name)));
  const table = element("table", "", "", [element("tbody", "", "", [head, ...leads.map(makeLeadRow)])]);
  table.setAttribute("aria-label", "Leads, highest score first");
  const box = element("div", "wide", "", [table]);
  box.tabIndex = 0; // on a small screen, the arrow keys can then move the table sideways
  return [...content, box];
}

function makeLeadRow({ key, company, score, signals, product, competitors, ended_at: endedAt }) {
  const texts = [
    String(score),
    signals.map(words).join(", "),
    product,
    competitors.join(", ") || "None",
    showTime(endedAt),
  ];
  const [bot, id] = key.split("_");
  const link = element("td", "", "", [makeLink(`#conversation/${key}`, `${botName(bot)}, ${id}`)]);
  const cells = texts.map((text) => element("td", "", text));
  return element("tr", "", "", [makeHead("row", company || "Not named"), ...cells, link]);
}
