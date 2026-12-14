/**
 * Always-on $0/month Cloudflare Worker bridging Telegram Bot webhooks -> GitHub Actions + instant GitHub reads.
 * Validates TELEGRAM_WEBHOOK_SECRET and TELEGRAM_ALLOWED_USER_ID, immediately acknowledges
 * your Telegram command, answers /search, /status, /routines, /help in <500ms,
 * and dispatches matching GitHub Actions workflows for heavy research & routines.
 */

const HELP_TEXT = [
  "Hermes Heavy Research Bot (24/7 Cloud Bridge):",
  "/research <topic> — Standard 7-stage deep research",
  "/deep <topic> — Deep 14-paper research + citation snowball",
  "/quick <topic> — Fast 4-paper synthesis",
  "/hermes <prompt> — Run Hermes Agent autonomously (or send plain text!)",
  "/daily — Trigger Daily AI Research & News Radar",
  "/weekly — Trigger Weekly Synthesis",
  "/routine <id> — Trigger a custom YAML routine",
  "/routines — List configured custom routines",
  "/search <query> — Instant Knowledge Base search",
  "/status — Show recent GitHub Actions run statuses",
  "/help — Show commands",
].join("\n");

function githubHeaders(env, accept = "application/vnd.github+json") {
  return {
    Authorization: `Bearer ${env.GITHUB_TOKEN}`,
    Accept: accept,
    "X-GitHub-Api-Version": "2022-11-28",
    "User-Agent": "HermesResearchBridge/1.0",
    "Content-Type": "application/json",
  };
}

async function replyTelegram(env, chatId, text) {
  const url = `https://api.telegram.org/bot${env.TELEGRAM_BOT_TOKEN}/sendMessage`;
  await fetch(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      chat_id: chatId,
      text: String(text).slice(0, 4000),
      disable_web_page_preview: true,
    }),
  });
}

async function dispatchWorkflow(env, workflowFile, inputs) {
  const ref = env.GITHUB_BRANCH || "main";
  const url = `https://api.github.com/repos/${env.GITHUB_REPO}/actions/workflows/${workflowFile}/dispatches`;
  const resp = await fetch(url, {
    method: "POST",
    headers: githubHeaders(env),
    body: JSON.stringify({ ref, inputs }),
  });
  if (!resp.ok) {
    const body = await resp.text();
    throw new Error(`GitHub dispatch ${workflowFile} failed (${resp.status}): ${body.slice(0, 180)}`);
  }
}

async function fetchWorkflowStatus(env) {
  const url = `https://api.github.com/repos/${env.GITHUB_REPO}/actions/runs?per_page=5`;
  const resp = await fetch(url, { headers: githubHeaders(env) });
  if (!resp.ok) {
    throw new Error(`GitHub runs query failed (${resp.status})`);
  }
  const data = await resp.json();
  const runs = data.workflow_runs || [];
  if (!runs.length) {
    return "No GitHub Actions runs recorded yet.";
  }
  const lines = runs.map((r) => {
    const state = r.conclusion || r.status || "unknown";
    const ts = (r.created_at || "").replace("T", " ").slice(0, 16);
    return `• ${r.name}: ${state} (${ts} UTC)\n  ${r.html_url}`;
  });
  return "Recent GitHub Actions Runs:\n\n" + lines.join("\n");
}

async function fetchRoutinesList(env) {
  const ref = encodeURIComponent(env.GITHUB_BRANCH || "main");
  const url = `https://api.github.com/repos/${env.GITHUB_REPO}/contents/config/routines?ref=${ref}`;
  const resp = await fetch(url, { headers: githubHeaders(env) });
  if (!resp.ok) {
    throw new Error(`GitHub routines query failed (${resp.status})`);
  }
  const files = await resp.json();
  if (!Array.isArray(files) || !files.length) {
    return "No routines found under config/routines/.";
  }
  const names = files
    .filter((f) => f.name && (f.name.endsWith(".yaml") || f.name.endsWith(".yml")))
    .map((f) => `• ${f.name.replace(/\.ya?ml$/, "")}`);
  return "Configured Routine Files:\n" + names.join("\n") + "\n\nRun any with: /routine <id>";
}

async function searchKnowledgeBase(env, query) {
  const cleanQuery = (query || "").trim();
  if (!cleanQuery) {
    return "Usage: /search <keywords>";
  }
  const ref = encodeURIComponent(env.GITHUB_BRANCH || "main");
  const url = `https://api.github.com/repos/${env.GITHUB_REPO}/contents/knowledge_base/papers.jsonl?ref=${ref}`;
  const resp = await fetch(url, {
    headers: githubHeaders(env, "application/vnd.github.raw+json"),
  });
  if (resp.status === 404) {
    return "Knowledge Base is empty so far (knowledge_base/papers.jsonl not created yet).";
  }
  if (!resp.ok) {
    throw new Error(`KB fetch failed (${resp.status})`);
  }
  const raw = await resp.text();
  const tokens = cleanQuery.toLowerCase().split(/\s+/).filter((t) => t.length >= 2);
  const scored = [];
  for (const line of raw.split("\n")) {
    if (!line.trim()) continue;
    try {
      const p = JSON.parse(line);
      const hay = `${p.title || ""} ${p.abstract || ""} ${(p.keywords || []).join(" ")}`.toLowerCase();
      let hits = 0;
      for (const tok of tokens) {
        if (hay.includes(tok)) hits += 1;
      }
      if (hits > 0) {
        scored.push({ hits, score: p.relevance_score || 0, paper: p });
      }
    } catch {
      // skip malformed line
    }
  }
  scored.sort((a, b) => b.hits - a.hits || b.score - a.score);
  const top = scored.slice(0, 5);
  if (!top.length) {
    return `No Knowledge Base matches for "${cleanQuery}".`;
  }
  return (
    `Knowledge Base matches for "${cleanQuery}" (top ${top.length}):\n\n` +
    top.map((item, idx) => `${idx + 1}. ${item.paper.title}\n   ${item.paper.url}`).join("\n")
  );
}

export default {
  async fetch(request, env) {
    if (request.method === "GET") {
      return new Response("Hermes Research Telegram Bridge OK", { status: 200 });
    }
    if (request.method !== "POST") {
      return new Response("Method Not Allowed", { status: 405 });
    }

    // Fail closed: without the webhook secret anyone could forge updates from the allowed user ID.
    if (!env.TELEGRAM_WEBHOOK_SECRET || !env.TELEGRAM_ALLOWED_USER_ID) {
      return new Response("Unauthorized", { status: 401 });
    }
    const tokenHeader = request.headers.get("X-Telegram-Bot-Api-Secret-Token") || "";
    if (tokenHeader !== env.TELEGRAM_WEBHOOK_SECRET) {
      return new Response("Unauthorized", { status: 401 });
    }

    let update;
    try {
      update = await request.json();
    } catch {
      return new Response("Bad Request", { status: 400 });
    }

    const msg = update.message; // ignore edited_message: an edit must not re-trigger heavy commands
    if (!msg || !msg.text) {
      return new Response("OK", { status: 200 });
    }

    const userId = String(msg.from?.id || "");
    const chatId = String(msg.chat?.id || "");
    if (env.TELEGRAM_ALLOWED_USER_ID && userId !== String(env.TELEGRAM_ALLOWED_USER_ID).trim()) {
      return new Response("Forbidden", { status: 200 });
    }

    const text = msg.text.trim();
    let cmd = "hermes";
    let arg = text;
    if (text.startsWith("/")) {
      const idx = text.search(/\s/);
      if (idx === -1) {
        cmd = text.slice(1).split("@")[0].toLowerCase();
        arg = "";
      } else {
        cmd = text.slice(1, idx).split("@")[0].toLowerCase();
        arg = text.slice(idx + 1).trim();
      }
    }

    try {
      if (cmd === "help" || cmd === "start") {
        await replyTelegram(env, chatId, HELP_TEXT);
      } else if (cmd === "status") {
        await replyTelegram(env, chatId, await fetchWorkflowStatus(env));
      } else if (cmd === "routines") {
        await replyTelegram(env, chatId, await fetchRoutinesList(env));
      } else if (cmd === "search") {
        await replyTelegram(env, chatId, await searchKnowledgeBase(env, arg));
      } else if (cmd === "daily") {
        await dispatchWorkflow(env, "daily-radar.yml", { routine_id: "", dry_run: "false", no_llm: "false" });
        await replyTelegram(env, chatId, "Triggered Daily AI Radar on GitHub Actions. I will send the digest + .md file here shortly.");
      } else if (cmd === "weekly") {
        await dispatchWorkflow(env, "weekly-synthesis.yml", {});
        await replyTelegram(env, chatId, "Triggered Weekly Synthesis on GitHub Actions. Report will arrive here shortly.");
      } else if (cmd === "routine" && arg) {
        await dispatchWorkflow(env, "daily-radar.yml", { routine_id: arg, dry_run: "false", no_llm: "false" });
        await replyTelegram(env, chatId, `Triggered custom routine '${arg}' on GitHub Actions.`);
      } else if (cmd === "research" || cmd === "deep" || cmd === "quick") {
        const topic = arg || "Latest breakthroughs in autonomous AI agents";
        const depth = cmd === "deep" ? "deep" : cmd === "quick" ? "quick" : "standard";
        await dispatchWorkflow(env, "deep-research.yml", {
          topic,
          depth,
          telegram_chat_id: chatId,
        });
        await replyTelegram(
          env,
          chatId,
          `Started ${depth} Heavy Research on:\n"${topic}"\n\nI'll send the summary + full .md report here when done.`
        );
      } else {
        const prompt = arg || text;
        await dispatchWorkflow(env, "hermes-agent.yml", {
          prompt,
          telegram_chat_id: chatId,
        });
        await replyTelegram(
          env,
          chatId,
          `Dispatched Hermes Agent on GitHub Actions for:\n"${prompt}"\n\nResult will arrive here shortly.`
        );
      }
    } catch (err) {
      try {
        await replyTelegram(env, chatId, `Bridge error: ${err.message}`);
      } catch {
        // Swallow: returning 500 would make Telegram retry and dispatch a duplicate workflow.
      }
    }

    return new Response("OK", { status: 200 });
  },
};
