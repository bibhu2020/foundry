// One conversation: the masked messages beside the labels.

const LABELS = {
  intent: "Intent",
  outcome: "Outcome",
  mood: "Mood",
  frustration: "Frustration",
  wrongly_declined: "Wrongly declined",
  wrongly_redirected: "Wrongly redirected",
};
// The AI gives evidence and confidence for both flags together, and none for frustration
const EVIDENCE = { wrongly_declined: "declined_or_redirected", wrongly_redirected: "declined_or_redirected" };
const REMOVE = "Remove this conversation from AICA? This can't be undone. The original stays with the bot.";

async function showConversation(key) {
  const { record, messages, products } = await request(`/conversations/${key}`);
  const content = [makeConversationHead(record)];
  const labels = element("section", "labels", "", [element("h3", "", "Result")]);
  if (record.labels) {
    labels.append(element("p", "", record.labels.summary), makeLabelList(record.labels));
    labels.append(...makeExtras(record.labels, products));
  }
  if (record.status !== "removed") {
    labels.append(makeButton("Remove conversation", "Removing…", () => remove(key, record.week)));
  }
  content.push(element("div", "columns", "", [makeMessages(record, messages), labels]));
  return content;
}

function makeConversationHead(record) {
  const parts = [botName(record.bot), `Ended ${showTime(record.ended_at)}`, STATUSES[record.status]];
  if (record.status === "removed") {
    parts.push(`on ${record.reason}`);
  } else if (record.reason) {
    parts.push(showReason(record.reason));
  }
  if (record.reviewed) {
    parts.push("Checked by a person");
  }
  return element("div", "", "", [element("h2", "", "Conversation"), element("p", "muted", parts.join(". "))]);
}

function makeMessages(record, messages) {
  const section = element("section", "messages", "", [element("h3", "", "Messages")]);
  if (!messages) {
    const isWaiting = ["counted", "review"].includes(record.status);
    const text = isWaiting ? "This conversation is being analyzed again." : "The messages aren't stored.";
    section.append(element("p", "muted", text));
    return section;
  }
  const items = messages.map((message) => {
    const who = `${message.number}. ${message.role === "bot" ? botName(record.bot) : "Customer"}`;
    const item = element("li", message.role, "", [element("p", "who", who), element("p", "said", message.text)]);
    item.id = `message-${message.number}`;
    for (const page of message.cited_pages) {
      item.append(element("p", "muted", `Cites ${page}`)); // as text: the page could be anything
    }
    return item;
  });
  section.append(element("ol", "", "", items));
  return section;
}

function makeLabelList(labels) {
  const list = element("ul", "label-list");
  for (const [name, title] of Object.entries(LABELS)) {
    const value = typeof labels[name] === "boolean" ? (labels[name] ? "Yes" : "No") : words(labels[name]);
    list.append(element("li", "", "", [makeLabel(labels, name, `${title}: ${value}`)]));
  }
  return list;
}

// A button that marks the messages behind the label, if the AI named any
function makeLabel(labels, name, text) {
  const evidence = EVIDENCE[name] || name;
  return makeEvidence(text, labels.evidence[evidence] || [], labels.confidence[evidence]);
}

// A result with its confidence. A button if there are messages to mark
function makeEvidence(text, numbers, confidence) {
  const sure = confidence === undefined ? "" : `${Math.round(100 * confidence)}% sure`;
  if (numbers.length === 0) {
    return element("span", "label", text, [" ", element("span", "change", sure)]);
  }
  const button = element("button", "label", text, [" ", element("span", "change", sure)]);
  button.type = "button";
  button.setAttribute("aria-pressed", "false");
  button.addEventListener("click", () => markMessages(button, numbers));
  return button;
}

// Feedback, buying interest and the page check. Only what there is
function makeExtras(labels, products) {
  const sections = [];
  const feedback = labels.feedback.map((item) =>
    makeEvidence(describeFeedback(item, products), item.messages, item.confidence),
  );
  sections.push(...makeExtra("Product feedback", feedback));
  if (labels.buying) {
    const { messages, confidence } = labels.buying;
    sections.push(...makeExtra("Buying interest", [makeEvidence(describeBuying(labels.buying, products), messages, confidence)]));
  }
  if (labels.answers) {
    const { unsupported, missing_topics } = labels.answers;
    const claims = unsupported.map((item) => makeEvidence(describeClaim(item), [item.message], item.confidence));
    const topics = missing_topics.map((item) => makeEvidence(item.topic, [], item.confidence));
    sections.push(...makeExtra("Not found on the cited page today", claims));
    sections.push(...makeExtra("Missing on the cited pages", topics));
  }
  return sections;
}

function makeExtra(title, results) {
  if (results.length === 0) {
    return [];
  }
  const items = results.map((result) => element("li", "", "", [result]));
  return [element("h4", "", title), element("ul", "label-list", "", items)];
}

function describeFeedback(item, products) {
  return `${words(item.type)} about ${products[item.product]}, severity ${item.severity}: ${item.text}`;
}

function describeBuying(buying, products) {
  const parts = [`${products[buying.product]}: ${buying.signals.map(words).join(", ")}`];
  if (buying.competitors.length > 0) {
    parts.push(`Compared with ${buying.competitors.join(", ")}`);
  }
  if (buying.score !== null) {
    parts.push(`Score ${buying.score}`);
  }
  if (buying.company) {
    parts.push(`Company: ${buying.company}`);
  }
  return parts.join(". ");
}

function describeClaim(item) {
  return `${item.claim} (${item.page})`;
}

function markMessages(button, numbers) {
  const isOn = button.getAttribute("aria-pressed") === "true";
  for (const other of document.querySelectorAll("button.label")) {
    other.setAttribute("aria-pressed", "false");
  }
  for (const marked of document.querySelectorAll(".marked")) {
    marked.classList.remove("marked");
  }
  if (isOn) {
    return;
  }
  button.setAttribute("aria-pressed", "true");
  const found = numbers.map((number) => document.getElementById(`message-${number}`)).filter(Boolean);
  for (const message of found) {
    message.classList.add("marked");
  }
  found[0]?.scrollIntoView({ block: "nearest" });
}

async function remove(key, week) {
  if (!confirm(REMOVE)) {
    return;
  }
  await request(`/conversations/${key}/remove`, {});
  showAttention();
  const { reports } = await request("/reports");
  const content = [element("h2", "", "Conversation")];
  if (reports.some((report) => report.week === week)) {
    content.push(element("p", "notice", `Removed. The report for ${week} may still mention it. Rebuild it?`));
    content.push(makeButton("Rebuild", "Writing the report…", () => rebuild(week)));
  } else {
    content.push(element("p", "notice", "Removed."));
  }
  view.replaceChildren(...content);
  view.focus();
}
