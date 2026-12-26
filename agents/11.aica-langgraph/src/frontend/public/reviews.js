// The review list, and the form to confirm or correct one result.

async function showReviews(key) {
  if (key) {
    return showReviewForm(key);
  }
  const records = await request("/reviews");
  const content = [element("h2", "", "Review list")];
  if (records.length === 0) {
    content.push(element("p", "muted", "Nothing to review."));
    return content;
  }
  content.push(element("p", "muted", "These results are left out of the reports until a person has checked them."));
  const items = records.map((record) => {
    const details = `${botName(record.bot)}, ${showTime(record.ended_at)}. ${showReason(record.reason)}.`;
    const link = makeLink(`#reviews/${record.conversation_key}`, record.labels.summary);
    return element("li", "", "", [link, element("p", "muted", details)]);
  });
  content.push(element("ul", "review-list", "", items));
  return content;
}

async function showReviewForm(key) {
  const { record, messages, etag, choices, products } = await request(`/conversations/${key}`);
  if (record.status !== "review" || !messages) {
    return showConversation(key); // someone else was faster, or a run analyzes it again
  }
  const form = element("form", "labels", "", [element("h3", "", "Result"), element("p", "", record.labels.summary)]);
  for (const [name, title] of Object.entries(LABELS)) {
    form.append(makeChoice(name, title, record.labels, choices));
  }
  form.append(...makeExtraChoices(record.labels, choices, products));
  const confirmButton = makeButton("Confirm", "Saving…", () => saveReview(key, etag, form));
  const removeButton = makeButton("Remove conversation", "Removing…", () => remove(key, record.week));
  form.append(element("div", "toolbar", "", [confirmButton, removeButton]));
  form.addEventListener("submit", (event) => event.preventDefault());
  return [makeConversationHead(record), element("div", "columns", "", [makeMessages(record, messages), form])];
}

function makeChoice(name, title, labels, choices) {
  const select = element("select");
  select.name = name;
  select.id = `choice-${name}`;
  const isFlag = typeof labels[name] === "boolean";
  addOptions(select, isFlag ? [true, false] : choices[name], labels[name], (value) =>
    isFlag ? (value ? "Yes" : "No") : words(value),
  );
  const label = element("label", "", title);
  label.htmlFor = select.id;
  const numbers = labels.evidence[EVIDENCE[name] || name] || [];
  const reason = makeLabel(labels, name, numbers.length > 0 ? "Why?" : "");
  return element("div", "choice", "", [label, select, reason]);
}

function addOptions(select, values, chosen, show) {
  for (const value of values) {
    const option = element("option", "", show(value));
    option.value = value;
    option.selected = value === chosen;
    select.append(option);
  }
}

// Everything else that the AI found. A tick keeps a result; without it, the result is deleted
function makeExtraChoices(labels, choices, products) {
  const feedback = labels.feedback.map((item, number) => makeFeedbackChoice(item, number, choices, products));
  const signals = (labels.buying?.signals || []).map((signal) => makeTick("signals", signal, words(signal)));
  const claims = (labels.answers?.unsupported || []).map((item, number) =>
    makeTick("unsupported", number, describeClaim(item)),
  );
  const topics = (labels.answers?.missing_topics || []).map((item, number) =>
    makeTick("missing_topics", number, item.topic),
  );
  const groups = [
    ["Product feedback", feedback],
    [labels.buying ? `Buying interest in ${products[labels.buying.product]}` : "", signals],
    ["Not found on the cited page today", claims],
    ["Missing on the cited pages", topics],
  ].filter(([, items]) => items.length > 0);
  if (groups.length === 0) {
    return [];
  }
  const hint = element("p", "muted", "Remove the tick from everything that is wrong. It will be deleted.");
  return [hint, ...groups.map(([title, items]) => element("fieldset", "", "", [element("legend", "", title), ...items]))];
}

function makeTick(name, value, text) {
  const box = element("input");
  box.type = "checkbox";
  box.name = name;
  box.value = value;
  box.checked = true;
  return element("label", "tick", "", [box, element("span", "", text)]);
}

function makeFeedbackChoice(item, number, choices, products) {
  const selects = ["type", "product", "severity"].map((name) => {
    const select = element("select");
    select.name = `feedback-${number}-${name}`;
    select.setAttribute("aria-label", `${words(name)} of: ${item.text}`);
    addOptions(select, choices[name], item[name], (value) => (name === "product" ? products[value] : words(value)));
    return select;
  });
  return element("div", "feedback", "", [makeTick("feedback", number, item.text), ...selects]);
}

function readReview(form) {
  const data = new FormData(form);
  const labels = {};
  for (const name of Object.keys(LABELS)) {
    labels[name] = data.get(name);
  }
  for (const name of ["wrongly_declined", "wrongly_redirected"]) {
    labels[name] = labels[name] === "true";
  }
  labels.feedback = data.getAll("feedback").map((number) => ({
    number: Number(number),
    type: data.get(`feedback-${number}-type`),
    product: data.get(`feedback-${number}-product`),
    severity: data.get(`feedback-${number}-severity`),
  }));
  labels.signals = data.getAll("signals");
  labels.unsupported = data.getAll("unsupported").map(Number);
  labels.missing_topics = data.getAll("missing_topics").map(Number);
  return labels;
}

async function saveReview(key, etag, form) {
  try {
    await request(`/reviews/${key}`, { etag, labels: readReview(form) });
  } catch (error) {
    if (error.status !== 409) {
      throw error;
    }
    await showView(error.message); // with the new version
    return;
  }
  location.hash = "#reviews";
}
