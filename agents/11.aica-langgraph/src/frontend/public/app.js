// Helpers for all pages, the line about what needs attention, and the choice of the page.
// Every text goes in through textContent, never innerHTML: conversations can contain code.

const NO_CONNECTION = "I can't reach AICA. Is the web server still running?";
const REASONS = {
  low_confidence: "The AI isn't sure",
  intent_other: "No intent fits",
  wrong_message_number: "The AI named a message that doesn't exist",
  masking_error: "Masking failed",
  content_filter: "Refused by the content filter",
  too_long: "Too long",
  UnusableAnswer: "The AI gave no usable answer",
};
const STATUSES = {
  counted: "Counts in reports",
  review: "On the review list",
  held: "Held back",
  failed: "Failed, will be tried again",
  set_aside: "Set aside",
  empty: "Opened without writing",
  removed: "Removed",
};

const view = document.getElementById("view");
let lastShown = 0; // counts the pages, so that a slow one can't replace a newer one

// --- helpers ---

async function request(path, body) {
  const options = {};
  if (body) {
    options.method = "POST";
    options.headers = { "Content-Type": "application/json" };
    options.body = JSON.stringify(body);
  }
  let response;
  try {
    response = await fetch(`/api${path}`, options);
  } catch {
    throw new Error(NO_CONNECTION);
  }
  if (response.status === 204) {
    return null;
  }
  const answer = await response.json().catch(() => ({}));
  if (!response.ok) {
    const notFound = response.status === 404 ? "This doesn't exist, or no longer." : "Something went wrong.";
    const error = new Error(answer.text || notFound);
    error.status = response.status;
    throw error;
  }
  return answer;
}

function element(tag, className = "", text = "", children = []) {
  const made = document.createElement(tag);
  made.className = className;
  made.textContent = text;
  made.append(...children);
  return made;
}

function makeLink(address, text) {
  const link = element("a", "", text);
  link.href = address;
  return link;
}

// A button that is disabled and says so while `action` runs. An error appears beside it.
function makeButton(text, busyText, action) {
  const button = element("button", "", text);
  button.type = "button";
  const message = element("span", "failure");
  message.setAttribute("role", "alert");
  button.addEventListener("click", async () => {
    button.disabled = true;
    button.textContent = busyText;
    message.textContent = "";
    try {
      await action();
    } catch (error) {
      message.textContent = error.message;
    }
    button.disabled = false;
    button.textContent = text;
  });
  return element("span", "action", "", [button, message]);
}

// Five buttons. `rating` says what is rated (kind and target), its stars so far, and for an answer also its texts.
function makeStars(rating) {
  const message = element("span", "muted");
  message.setAttribute("role", "status");
  const buttons = [1, 2, 3, 4, 5].map((stars) => {
    const button = element("button");
    button.type = "button";
    button.setAttribute("aria-label", stars === 1 ? "1 star" : `${stars} stars`);
    button.addEventListener("click", async () => {
      await saveStars(rating, stars, buttons, message);
      button.focus(); // it lost the focus while it was disabled
    });
    return button;
  });
  fillStars(buttons, rating.stars);
  const group = element("div", "stars", "", [element("span", "", `Rate this ${rating.kind}`), ...buttons, message]);
  group.setAttribute("role", "group");
  group.setAttribute("aria-label", `Rate this ${rating.kind}`);
  return group;
}

function fillStars(buttons, chosen) {
  buttons.forEach((button, position) => {
    button.textContent = position < chosen ? "★" : "☆";
    button.setAttribute("aria-pressed", String(position + 1 === chosen));
  });
}

async function saveStars(rating, stars, buttons, message) {
  buttons.forEach((button) => (button.disabled = true));
  message.className = "muted";
  message.textContent = "Saving…";
  try {
    await request("/ratings", { ...rating, stars });
    rating.stars = stars;
    fillStars(buttons, stars);
    message.textContent = "Saved. Choose again to change it.";
  } catch (error) {
    message.className = "failure";
    message.textContent = error.message;
  }
  buttons.forEach((button) => (button.disabled = false));
}

// "handed_to_person" -> "Handed to person"
function words(id) {
  const text = id.replaceAll("_", " ");
  return text.charAt(0).toUpperCase() + text.slice(1);
}

// "ask-microsoft" -> "Ask Microsoft"
function botName(id) {
  return id === "all" ? "Both together" : id.split("-").map(words).join(" ");
}

function showReason(reason) {
  const [name, ...details] = reason.split(":");
  if (name === "personal_data_noticed") {
    return `The AI noticed personal data (${details[0]}) in message ${details[1]}`;
  }
  if (name === "unreadable") {
    return `The bot's record has no usable field "${details[0]}"`;
  }
  return reason
    .split(",")
    .map((part) => REASONS[part] || part)
    .join(". ");
}

function showTime(time) {
  const options = { dateStyle: "medium", timeStyle: "short", timeZone: "UTC" };
  return `${new Date(time).toLocaleString("en-GB", options)} UTC`;
}

// --- what needs attention ---

async function showAttention() {
  const box = document.getElementById("attention");
  let status;
  try {
    status = await request("/status");
  } catch {
    box.replaceChildren(); // the page itself shows the error
    return;
  }
  const lines = [];
  if (status.paused_since) {
    const text = `Paused at the cost limit since ${showTime(status.paused_since)}. Continue with: `;
    lines.push(element("p", "", text, [element("code", "", "python -m aica.collect --continue")]));
  }
  for (const { bot, missing, stored } of status.deletions) {
    const text = `${missing} of ${stored} conversations of ${botName(bot)} are missing at the source. Nothing was deleted. If this is right: `;
    lines.push(element("p", "", text, [element("code", "", `python -m aica.collect --confirm-deletes ${bot}`)]));
  }
  if (status.attention.length > 0) {
    lines.push(showProblems(status.attention));
  }
  box.replaceChildren(...lines);
  document.getElementById("review-count").textContent = `(${status.review_count})`;
}

function showProblems(problems) {
  const items = problems.map(({ key, status, reason }) => {
    if (status === "removed") {
      return element("li", "", `${key}: removed by a person on ${reason}`);
    }
    const text = `${key}: ${STATUSES[status].toLowerCase()}. ${showReason(reason)}. Try again with: `;
    return element("li", "", text, [element("code", "", `python -m aica.collect --retry ${key}`)]);
  });
  const count = problems.length === 1 ? "1 conversation was" : `${problems.length} conversations were`;
  const summary = element("summary", "", `${count} held back, set aside or removed`);
  return element("details", "", "", [summary, element("ul", "", "", items)]);
}

// --- pages ---

const VIEWS = { reports: showReport, conversation: showConversation, reviews: showReviews, leads: showLeads, chat: showChat };

// The address after # chooses the page, for example #reports/2026-W51/ai_risks
async function showView(note = "") {
  const [name, id, part] = location.hash.slice(1).split("/");
  const show = VIEWS[name] || showReport;
  lastShown += 1;
  const number = lastShown;
  view.replaceChildren(element("p", "muted", "Loading…"));
  for (const link of document.querySelectorAll("nav a")) {
    link.setAttribute("aria-current", link.hash === `#${name || "reports"}` ? "page" : "false");
  }
  showAttention();
  let content;
  try {
    content = await show(id, part);
  } catch (error) {
    content = [element("p", "failure", error.message)];
  }
  if (number !== lastShown) {
    return;
  }
  if (note) {
    content.unshift(element("p", "notice", note));
  }
  view.replaceChildren(...content);
  view.focus();
}

window.addEventListener("hashchange", () => showView());
showView();
