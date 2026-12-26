// The chat. The last questions and answers are only kept here, so reloading the page forgets them.

const TURNS_KEPT = 3;
const MAX_QUESTION = 2000;
let turns = []; // { question, found, rating }, oldest first

function showChat() {
  const answers = element("div", "", "", turns.map(makeTurn));
  return [element("h2", "", "Ask about the conversations"), answers, makeQuestionForm(answers)];
}

function makeQuestionForm(answers) {
  const input = element("textarea");
  input.id = "question";
  input.rows = 2;
  input.maxLength = MAX_QUESTION;
  const label = element("label", "", "Your question");
  label.htmlFor = "question";
  const action = makeButton("Ask", "Looking for the answer…", () => askQuestion(input, answers));
  // Enter sends, Shift+Enter starts a new line
  input.addEventListener("keydown", (event) => {
    if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
      event.preventDefault();
      action.querySelector("button").click();
    }
  });
  const hint = "Follow-up questions work. Reloading the page forgets them.";
  return element("div", "question-form", "", [label, input, action, element("p", "muted", hint)]);
}

async function askQuestion(input, answers) {
  const question = input.value.trim();
  if (!question) {
    throw new Error("Please enter a question.");
  }
  const history = turns.map((turn) => ({ question: turn.question, answer: turn.rating.answer }));
  const found = await request("/chat", { question, history });
  const rating = {
    kind: "answer",
    target: found.answer_id,
    stars: null,
    question,
    answer: found.paragraphs.map((paragraph) => paragraph.text).join("\n"),
    conversation_keys: found.conversations,
  };
  turns = [...turns, { question, found, rating }].slice(-TURNS_KEPT);
  input.value = "";
  const last = makeTurn(turns.at(-1));
  answers.append(last);
  last.tabIndex = -1;
  last.focus(); // so that screen readers go on with the answer
}

function makeTurn({ question, found, rating }) {
  const answer = element("section", "text answer", "", [element("h3", "", question)]);
  let number = 1;
  for (const { text, keys } of found.paragraphs) {
    const paragraph = element("p", "", text);
    addLinks(paragraph, keys, number);
    number += keys.length;
    answer.append(paragraph);
  }
  for (const note of found.notes) {
    answer.append(element("p", "muted", note));
  }
  if (found.figures) {
    answer.append(makeFigures(found));
  }
  answer.append(makeStars(rating));
  return answer;
}

// The figures behind an answer, closed at first
function makeFigures({ figures, products }) {
  const { weeks, compare_with: before, filters, matching, period, changes, old_weeks: oldWeeks } = figures;
  const content = [element("p", "", `Weeks: ${weeks.join(", ")}`)];
  if (before.length > 0) {
    content.push(element("p", "", `Compared with: ${before.join(", ")}`));
  }
  content.push(element("p", "", `Filters: ${filters}`));
  if (Object.keys(matching.by_week).length > 0) {
    const compared = before.length > 0 ? `, and ${matching.before} in the weeks before` : "";
    content.push(element("p", "", `Conversations that match: ${matching.period}${compared}`));
    const report = { figures: period, changes, products };
    const describe = ({ product, type, severity }) => `${products[product]}: ${type}, severity ${severity}`;
    content.push(makeHealthBox(report, "the weeks before"));
    content.push(makeBars("What customers wanted", "by_intent", report));
    content.push(makeBars("Whether they got it", "by_outcome", report));
    content.push(makeRows("Complaints and suggestions", "feedback", describe, report));
  }
  for (const old of oldWeeks) {
    content.push(element("p", "", `From the report for ${old.week}:`), makeHealthBox({ figures: old.figures }));
  }
  return element("details", "", "", [element("summary", "", "Figures behind this answer"), ...content]);
}
