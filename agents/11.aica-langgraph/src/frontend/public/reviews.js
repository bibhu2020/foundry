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
  const { record, messages, etag, choices } = await request(`/conversations/${key}`);
  if (record.status !== "review" || !messages) {
    return showConversation(key); // someone else was faster, or a run analyzes it again
  }
  const form = element("form", "labels", "", [element("h3", "", "Result"), element("p", "", record.labels.summary)]);
  for (const [name, title] of Object.entries(LABELS)) {
    form.append(makeChoice(name, title, record.labels, choices));
  }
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
  const values = isFlag ? [true, false] : choices[name];
  for (const value of values) {
    const option = element("option", "", isFlag ? (value ? "Yes" : "No") : words(value));
    option.value = value;
    option.selected = value === labels[name];
    select.append(option);
  }
  const label = element("label", "", title);
  label.htmlFor = select.id;
  const numbers = labels.evidence[EVIDENCE[name] || name] || [];
  const reason = makeLabel(labels, name, numbers.length > 0 ? "Why?" : "");
  return element("div", "choice", "", [label, select, reason]);
}

async function saveReview(key, etag, form) {
  const labels = Object.fromEntries(new FormData(form));
  for (const name of ["wrongly_declined", "wrongly_redirected"]) {
    labels[name] = labels[name] === "true";
  }
  try {
    await request(`/reviews/${key}`, { etag, labels });
  } catch (error) {
    if (error.status !== 409) {
      throw error;
    }
    await showView(error.message); // with the new version
    return;
  }
  location.hash = "#reviews";
}
