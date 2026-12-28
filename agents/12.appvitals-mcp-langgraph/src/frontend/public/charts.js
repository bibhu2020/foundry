// One line for each chart, as SVG.

const WIDTH = 360;
const HEIGHT = 150;
const LEFT = 30; // room for the numbers
const TOP = 14;
const BOTTOM = 22; // room for the days

function svgElement(tag, attributes, text = "") {
  const made = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const [name, value] of Object.entries(attributes)) {
    made.setAttribute(name, value);
  }
  made.textContent = text;
  return made;
}

// All days up to the last one, such as "2026-12-27"
function daysUntil(last, count) {
  const days = [];
  for (let ago = count - 1; ago >= 0; ago -= 1) {
    days.push(new Date(last - ago * 24 * 3600 * 1000).toISOString().slice(0, 10));
  }
  return days;
}

// `trend` has the date, the values by name and the version of the rules, but only for days with results
function drawTrend(title, days, trend, name) {
  const byDay = new Map(trend.map((day) => [day.date, day]));
  const values = days.map((day) => byDay.get(day)?.values[name] ?? null);
  const x = (position) => LEFT + (position * (WIDTH - LEFT - 6)) / (days.length - 1);
  const y = (value) => TOP + ((100 - value) * (HEIGHT - TOP - BOTTOM)) / 100;

  const known = values.filter((value) => value !== null);
  const range = known.length > 0 ? `between ${Math.min(...known)} and ${Math.max(...known)}` : "no data";
  const chart = svgElement("svg", { viewBox: `0 0 ${WIDTH} ${HEIGHT}`, role: "img" });
  chart.setAttribute("aria-label", `${title} from ${showDay(days[0])} to ${showDay(days.at(-1))}: ${range}`);

  for (const value of [0, 70, 85, 100]) {
    chart.append(svgElement("line", { class: "grid", x1: LEFT, x2: WIDTH - 6, y1: y(value), y2: y(value) }));
    chart.append(svgElement("text", { x: LEFT - 5, y: y(value) + 4, "text-anchor": "end" }, String(value)));
  }
  chart.append(svgElement("text", { x: LEFT, y: HEIGHT - 5 }, showDay(days[0])));
  chart.append(svgElement("text", { x: WIDTH - 6, y: HEIGHT - 5, "text-anchor": "end" }, showDay(days.at(-1))));

  drawNewRules(chart, days, byDay, x);
  drawLine(chart, values, x, y);

  const reading = element("span", "muted");
  showValueAtPointer(chart, days, values, x, y, reading);
  const caption = element("figcaption", "", `${title} `, [reading]);
  return element("figure", "", "", [caption, chart]);
}

// A day without data ends the line, and the next value starts a new one
function drawLine(chart, values, x, y) {
  let points = [];
  for (let position = 0; position <= values.length; position += 1) {
    const value = values[position] ?? null;
    if (value !== null) {
      points.push([x(position), y(value)]);
      continue;
    }
    if (points.length === 1) {
      chart.append(svgElement("circle", { class: "point", cx: points[0][0], cy: points[0][1], r: 2.5 }));
    } else if (points.length > 1) {
      chart.append(svgElement("polyline", { class: "line", points: points.join(" ") }));
    }
    points = [];
  }
}

// Values before and after new rules can't be compared
function drawNewRules(chart, days, byDay, x) {
  let version = null;
  days.forEach((day, position) => {
    const found = byDay.get(day);
    if (!found) {
      return;
    }
    if (version !== null && found.rules_version !== version) {
      const place = x(position);
      chart.append(svgElement("line", { class: "new-rules", x1: place, x2: place, y1: TOP, y2: HEIGHT - BOTTOM }));
      const anchor = position > days.length / 2 ? "end" : "start";
      chart.append(svgElement("text", { x: place, y: TOP - 4, "text-anchor": anchor }, "new rules"));
    }
    version = found.rules_version;
  });
}

function showValueAtPointer(chart, days, values, x, y, reading) {
  const marker = svgElement("circle", { class: "point", r: 4, visibility: "hidden" });
  chart.append(marker);
  chart.addEventListener("pointermove", (event) => {
    const box = chart.getBoundingClientRect();
    const place = ((event.clientX - box.left) * WIDTH) / box.width;
    const position = Math.round(((place - LEFT) * (days.length - 1)) / (WIDTH - LEFT - 6));
    const chosen = Math.min(days.length - 1, Math.max(0, position));
    const value = values[chosen];
    reading.textContent = `${showDay(days[chosen])}: ${value ?? "no data"}`;
    marker.setAttribute("visibility", value === null ? "hidden" : "visible");
    marker.setAttribute("cx", x(chosen));
    marker.setAttribute("cy", y(value ?? 0));
  });
  chart.addEventListener("pointerleave", () => {
    reading.textContent = "";
    marker.setAttribute("visibility", "hidden");
  });
}
