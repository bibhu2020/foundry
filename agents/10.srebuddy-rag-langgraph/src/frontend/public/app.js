// The SREBuddy page. Plain functions, no framework.
// Answers are shown only through renderMarkdown, which removes anything dangerous. Everything else uses textContent.

const OUTCOME_LABELS = {
  answered: "",
  needs_details: "One detail needed",
  not_found: "Not in the documents",
  unverified: "Couldn't be checked",
  out_of_scope: "Not an SRE question",
};
const STAR_LABELS = ["1, not helpful", "2", "3", "4", "5, very helpful"];
const SOURCE_TYPES = { wiki: "Wiki", sharepoint: "SharePoint" };
const NO_CONNECTION = "I can't reach SREBuddy. Is the web server still running?";

let conversationId = null; // null until the first answer of a new conversation
let currentExchange = null; // the question that is waiting for its answer
let lastOpened = 0; // counts the opened conversations, so that a slow one can't replace a newer one

const messages = document.getElementById("messages");
const questionBox = document.getElementById("question");
const askButton = document.getElementById("ask");
const progress = document.getElementById("progress");
const listButton = document.getElementById("toggle-list");

// --- small helpers ---

function make(tag, className = "", text = "") {
  const element = document.createElement(tag);
  element.className = className;
  element.textContent = text;
  return element;
}

function renderMarkdown(text) {
  const element = make("div", "text");
  element.innerHTML = DOMPurify.sanitize(marked.parse(text));
  for (const link of element.querySelectorAll("a")) {
    link.target = "_blank";
    link.rel = "noopener";
  }
  for (const code of element.querySelectorAll("pre")) {
    addCopyButton(code);
  }
  return element;
}

function addCopyButton(code) {
  const command = code.textContent.trimEnd();
  const button = make("button", "copy", "Copy");
  button.type = "button";
  button.addEventListener("click", async () => {
    try {
      await navigator.clipboard.writeText(command);
      button.textContent = "Copied";
    } catch {
      button.textContent = "Couldn't copy";
    }
    setTimeout(() => (button.textContent = "Copy"), 2000);
  });
  const block = make("div", "code");
  code.replaceWith(block);
  block.append(code, button);
}

// The message of a failed request
async function readError(response) {
  try {
    const body = await response.json();
    return body.text || "Something went wrong. Check the backend log.";
  } catch {
    return "Something went wrong. Check the backend log.";
  }
}

// --- asking ---

async function askQuestion(text) {
  const exchange = addExchange(text);
  exchange.scrollIntoView({ block: "start" });
  setWaiting(exchange);
  let finished = false;
  try {
    const response = await fetch("/api/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ question: text, conversation_id: conversationId }),
    });
    if (!response.ok) {
      throw new Error(await readError(response));
    }
    await readEvents(response, (event, data) => {
      if (event === "progress" && exchange === currentExchange) {
        progress.textContent = `${data.text} …`;
      }
      if (event === "answer") {
        finished = true;
        if (exchange.isConnected) {
          conversationId = data.conversation_id;
        }
        exchange.append(showAnswer(data));
        stopWaiting(exchange); // the stream goes on while the backend shortens the conversation
        listConversations();
      }
      if (event === "error") {
        throw new Error(data.text);
      }
    });
    if (!finished) {
      throw new Error("The connection broke before the answer arrived.");
    }
  } catch (error) {
    if (!finished) {
      showFailure(exchange, text, error);
    }
  }
}

// Split the stream at blank lines into events
async function readEvents(response, handle) {
  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
  let waiting = "";
  while (true) {
    const { done, value } = await reader.read();
    if (done) {
      return;
    }
    waiting += value;
    const blocks = waiting.split("\n\n");
    waiting = blocks.pop(); // not complete yet
    for (const block of blocks) {
      const event = block.match(/^event: (.*)$/m);
      const data = block.match(/^data: (.*)$/m);
      if (event && data) {
        handle(event[1], JSON.parse(data[1]));
      }
    }
  }
}

function setWaiting(exchange) {
  currentExchange = exchange;
  askButton.disabled = true;
  progress.textContent = "Sending the question …";
}

function stopWaiting(exchange) {
  if (exchange === currentExchange) {
    currentExchange = null;
    askButton.disabled = false;
    progress.textContent = "";
  }
}

function showFailure(exchange, question, error) {
  const text = error instanceof TypeError ? NO_CONNECTION : error.message; // fetch reports a lost connection this way
  const failure = make("p", "failure", text);
  failure.setAttribute("role", "alert");
  exchange.append(failure);
  if (exchange === currentExchange && !questionBox.value) {
    questionBox.value = question; // so that it can be sent again
  }
  stopWaiting(exchange);
}

// --- showing a question and its answer ---

function addExchange(question) {
  document.getElementById("welcome").hidden = true;
  const exchange = make("section", "exchange");
  exchange.append(make("h2", "question", question));
  messages.append(exchange);
  return exchange;
}

function showAnswer(answer) {
  const article = make("article", `answer ${answer.outcome}`);
  const label = OUTCOME_LABELS[answer.outcome];
  if (label) {
    article.append(make("p", "outcome", label));
  }
  article.append(renderMarkdown(answer.text));
  if (answer.sources.length) {
    article.append(showSources(answer.sources));
  }
  if (!answer.saved) {
    article.append(make("p", "note", "This answer isn't in your history and can't be rated."));
  } else if (answer.outcome !== "needs_details") {
    article.append(showStars(answer.answer_id, answer.stars));
  }
  return article;
}

function showSources(sources) {
  const list = make("ul", "sources");
  list.setAttribute("aria-label", "Documents");
  for (const source of sources) {
    const link = make("a", "", source.title);
    link.href = source.url;
    link.target = "_blank";
    link.rel = "noopener";
    const type = SOURCE_TYPES[source.source_type] || source.source_type;
    const item = make("li");
    item.append(`[${source.number}] `, link, make("span", "details", ` ${type}, ${source.document_date}`));
    if (!source.is_active) {
      item.append(make("span", "outdated", "Outdated"));
    }
    list.append(item);
  }
  return list;
}

// --- stars ---

function showStars(answerId, stars) {
  const group = make("fieldset", "stars");
  group.append(make("legend", "", "How helpful was this answer?"));
  const status = make("span", "status");
  status.setAttribute("role", "status");
  STAR_LABELS.forEach((name, index) => {
    const input = make("input");
    input.type = "radio";
    input.name = `stars-${answerId}`;
    input.value = index + 1;
    input.checked = stars === index + 1;
    input.setAttribute("aria-label", name);
    input.addEventListener("change", () => rate(answerId, index + 1, status));
    const label = make("label");
    label.title = name;
    label.append(input, make("span", "star", "★"));
    group.append(label);
  });
  group.append(make("span", "scale", "1 not helpful, 5 very helpful"), status);
  return group;
}

const ratingsInOrder = {}; // for each answer: the last request, so that quick changes are saved in order

function rate(answerId, stars, status) {
  status.textContent = "Saving …";
  const before = ratingsInOrder[answerId] || Promise.resolve();
  ratingsInOrder[answerId] = before.then(() => sendRating(answerId, stars, status));
}

async function sendRating(answerId, stars, status) {
  let problem = "";
  try {
    const response = await fetch("/api/ratings", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ answer_id: answerId, stars }),
    });
    if (!response.ok) {
      problem = await readError(response);
    }
  } catch {
    problem = NO_CONNECTION;
  }
  status.textContent = problem ? `Not saved. ${problem} ` : "Saved";
  if (problem) {
    const again = make("button", "again", "Try again");
    again.type = "button";
    again.addEventListener("click", () => rate(answerId, stars, status));
    status.append(again);
  }
}

// --- conversations ---

async function listConversations() {
  const message = document.getElementById("list-message");
  try {
    const response = await fetch("/api/conversations");
    if (!response.ok) {
      throw new Error(await readError(response));
    }
    const found = await response.json();
    const list = document.getElementById("conversations");
    list.replaceChildren(...found.map(showInList));
    message.textContent = found.length ? "" : "Your conversations will be listed here for 30 days.";
    markOpenConversation();
  } catch (error) {
    message.textContent = error instanceof TypeError ? NO_CONNECTION : error.message;
  }
}

function showInList(conversation) {
  const button = make("button", "", conversation.title);
  button.type = "button";
  button.title = `${conversation.title} (${new Date(conversation.last_used_at).toLocaleString()})`;
  button.dataset.id = conversation.id;
  button.addEventListener("click", () => openConversation(conversation.id));
  const item = make("li");
  item.append(button);
  return item;
}

function markOpenConversation() {
  for (const button of document.querySelectorAll("#conversations button")) {
    button.setAttribute("aria-current", button.dataset.id === conversationId);
  }
}

async function openConversation(id) {
  lastOpened += 1;
  const thisOne = lastOpened;
  let problem = "";
  let conversation;
  try {
    const response = await fetch(`/api/conversations/${id}`);
    if (response.ok) {
      conversation = await response.json();
    } else {
      problem = response.status === 404 ? "This conversation has expired." : await readError(response);
    }
  } catch {
    problem = NO_CONNECTION;
  }
  if (thisOne !== lastOpened) {
    return; // another one was opened meanwhile
  }
  if (problem) {
    document.getElementById("list-message").textContent = problem;
    return;
  }

  clearMessages();
  conversationId = id;
  document.getElementById("welcome").hidden = true;
  if (conversation.summary) {
    const summary = make("section", "summary");
    summary.append(make("h2", "", "Summary of earlier messages"), renderMarkdown(conversation.summary));
    messages.append(summary);
  }
  for (const turn of conversation.turns) {
    addExchange(turn.question).append(showAnswer({ ...turn, text: turn.answer, saved: true }));
  }
  markOpenConversation();
  messages.lastElementChild?.scrollIntoView({ block: "start" });
  questionBox.focus({ preventScroll: true });
}

function newConversation() {
  lastOpened += 1; // a conversation that is still loading must not appear
  clearMessages();
  conversationId = null;
  document.getElementById("welcome").hidden = false;
  markOpenConversation();
  questionBox.focus();
}

function clearMessages() {
  if (currentExchange) {
    stopWaiting(currentExchange); // its answer still goes into the history
  }
  messages.replaceChildren();
  showList(false);
}

// On small screens, the list is behind a button
function showList(isOpen) {
  document.body.classList.toggle("list-open", isOpen);
  listButton.setAttribute("aria-expanded", isOpen);
}

// --- start ---

document.getElementById("question-form").addEventListener("submit", (event) => {
  event.preventDefault();
  const text = questionBox.value.trim();
  if (text && !currentExchange) {
    questionBox.value = "";
    askQuestion(text);
  }
});
questionBox.addEventListener("keydown", (event) => {
  if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
    event.preventDefault();
    document.getElementById("question-form").requestSubmit();
  }
});
document.getElementById("new-conversation").addEventListener("click", newConversation);
listButton.addEventListener("click", () => showList(!document.body.classList.contains("list-open")));
listConversations();
questionBox.focus();
