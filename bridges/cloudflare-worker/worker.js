/**
 * Always-on $0/month Cloudflare Worker bridging Telegram Bot webhooks -> GitHub Actions.
 * Validates TELEGRAM_WEBHOOK_SECRET and TELEGRAM_ALLOWED_USER_ID, immediately acknowledges
 * your Telegram command, and triggers the matching GitHub Actions workflow_dispatch.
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
  "/help — Show commands",
].join("\n");

async function replyTelegram(env, chatId, text) {
  const url = `https://api.telegram.org/bot${env.TELEGRAM_BOT_TOKEN}/sendMessage`;
  await fetch(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      chat_id: chatId,
      text,
      disable_web_page_preview: true,
    }),
  });
}

async function dispatchWorkflow(env, workflowFile, inputs) {
  const ref = env.GITHUB_BRANCH || "main";
  const url = `https://api.github.com/repos/${env.GITHUB_REPO}/actions/workflows/${workflowFile}/dispatches`;
  const resp = await fetch(url, {
    method: "POST",
    headers: {
      Authorization: `Bearer ${env.GITHUB_TOKEN}`,
      Accept: "application/vnd.github+json",
      "X-GitHub-Api-Version": "2022-11-28",
      "User-Agent": "HermesResearchBridge/1.0",
      "Content-Type": "application/json",
    },
    body: JSON.stringify({ ref, inputs }),
  });
  if (!resp.ok) {
    const body = await resp.text();
    throw new Error(`GitHub dispatch ${workflowFile} failed (${resp.status}): ${body.slice(0, 180)}`);
  }
}

export default {
  async fetch(request, env) {
    if (request.method === "GET") {
      return new Response("Hermes Research Telegram Bridge OK", { status: 200 });
    }
    if (request.method !== "POST") {
      return new Response("Method Not Allowed", { status: 405 });
    }

    if (env.TELEGRAM_WEBHOOK_SECRET) {
      const tokenHeader = request.headers.get("X-Telegram-Bot-Api-Secret-Token") || "";
      if (tokenHeader !== env.TELEGRAM_WEBHOOK_SECRET) {
        return new Response("Unauthorized", { status: 401 });
      }
    }

    let update;
    try {
      update = await request.json();
    } catch {
      return new Response("Bad Request", { status: 400 });
    }

    const msg = update.message || update.edited_message;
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
      await replyTelegram(env, chatId, `Bridge error: ${err.message}`);
    }

    return new Response("OK", { status: 200 });
  },
};
