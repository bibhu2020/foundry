// Serves the page and passes its requests on to the Python backend.
import { Readable } from "node:stream";
import { pipeline } from "node:stream/promises";
import { fileURLToPath } from "node:url";
import express from "express";

const PORT = 3200;
const BACKEND = "http://127.0.0.1:8200";
const ALLOWED_HOSTS = [`127.0.0.1:${PORT}`, `localhost:${PORT}`];
const START_BACKEND = "uv run --group appvitals uvicorn appvitals.api:app --host 127.0.0.1 --port 8200";

const app = express();
app.disable("x-powered-by");

// Refuse other hosts and other websites
app.use((req, res, next) => {
  const host = req.headers.host;
  const origin = req.headers.origin;
  const isAllowed = ALLOWED_HOSTS.includes(host) && (!origin || origin === `http://${host}`);
  if (!isAllowed) {
    return res.sendStatus(403);
  }
  res.set("Content-Security-Policy", "default-src 'self'; frame-ancestors 'none'");
  res.set("X-Content-Type-Options", "nosniff");
  next();
});

app.use(express.static(localPath("public")));

app.use("/api", express.text({ type: "application/json" }), passToBackend);

app.listen(PORT, "127.0.0.1", (error) => {
  if (error) {
    throw error; // for example, the port is in use
  }
  console.log(`AppVitals: http://localhost:${PORT}`);
});

function localPath(path) {
  return fileURLToPath(new URL(path, import.meta.url));
}

async function passToBackend(req, res) {
  if (!["GET", "POST"].includes(req.method)) {
    return res.sendStatus(405);
  }
  if (req.method === "POST" && !req.is("application/json")) {
    return res.sendStatus(415); // a form on another website can't send JSON
  }

  const browserLeft = new AbortController();
  res.on("close", () => browserLeft.abort());
  const options = { method: req.method, signal: browserLeft.signal };
  if (req.method === "POST") {
    options.headers = { "Content-Type": "application/json" };
    options.body = req.body;
  }

  let answer;
  try {
    answer = await fetch(BACKEND + req.originalUrl, options);
  } catch {
    if (!browserLeft.signal.aborted) {
      res.status(503).json({ text: `The backend isn't running. Start it from src/backend with: ${START_BACKEND}` });
    }
    return;
  }

  res.status(answer.status);
  if (answer.headers.has("content-type")) {
    res.set("Content-Type", answer.headers.get("content-type"));
  }
  if (!answer.body) {
    return res.end();
  }
  try {
    await pipeline(Readable.fromWeb(answer.body), res);
  } catch {
    res.destroy(); // the browser or the backend is gone
  }
}
