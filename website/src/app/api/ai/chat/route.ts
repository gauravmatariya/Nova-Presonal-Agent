import { NextRequest, NextResponse } from "next/server";
import { createHash, verify } from "node:crypto";

export const dynamic = "force-dynamic";

interface ChatMessage {
  role: "system" | "user" | "assistant";
  content: string;
}

interface GatewayRequestBody {
  audio?: unknown;
  mime?: unknown;
  language?: unknown;
  messages?: Array<{ role?: unknown; content?: unknown }>;
  prompt?: unknown;
  system_prompt?: unknown;
  task_type?: unknown;
  temperature?: unknown;
  max_tokens?: unknown;
}

interface RateBucket {
  minuteCount: number;
  minuteResetAt: number;
  dayCount: number;
  dayResetAt: number;
}

const RATE_BUCKETS = new Map<string, RateBucket>();
const MAX_REQUESTS_PER_MINUTE = 30;
const MAX_REQUESTS_PER_DAY = 400;
const MAX_MESSAGES = 40;
const MAX_TOTAL_CHARS = 28000;

function checkRateLimit(clientKey: string): { allowed: boolean; retryAfterSec?: number } {
  const now = Date.now();
  const existing = RATE_BUCKETS.get(clientKey);
  if (!existing) {
    RATE_BUCKETS.set(clientKey, {
      minuteCount: 1,
      minuteResetAt: now + 60_000,
      dayCount: 1,
      dayResetAt: now + 86_400_000,
    });
    if (RATE_BUCKETS.size > 2000) {
      const oldestKey = RATE_BUCKETS.keys().next().value;
      if (oldestKey) RATE_BUCKETS.delete(oldestKey);
    }
    return { allowed: true };
  }

  if (now >= existing.minuteResetAt) {
    existing.minuteCount = 0;
    existing.minuteResetAt = now + 60_000;
  }
  if (now >= existing.dayResetAt) {
    existing.dayCount = 0;
    existing.dayResetAt = now + 86_400_000;
  }

  if (existing.minuteCount >= MAX_REQUESTS_PER_MINUTE) {
    return { allowed: false, retryAfterSec: Math.max(1, Math.ceil((existing.minuteResetAt - now) / 1000)) };
  }
  if (existing.dayCount >= MAX_REQUESTS_PER_DAY) {
    return { allowed: false, retryAfterSec: Math.max(60, Math.ceil((existing.dayResetAt - now) / 1000)) };
  }

  existing.minuteCount += 1;
  existing.dayCount += 1;
  return { allowed: true };
}

function getConfiguredProviders(): string[] {
  const providers: string[] = [];
  if (process.env.GROQ_API_KEY?.trim()) providers.push("groq");
  if (process.env.GEMINI_API_KEY?.trim()) providers.push("gemini");
  if (process.env.DEEPSEEK_API_KEY?.trim()) providers.push("deepseek");
  if (process.env.OPENROUTER_API_KEY?.trim() || process.env.OPENAI_API_KEY?.trim().startsWith("sk-or-")) {
    providers.push("openrouter");
  }
  if (process.env.OPENAI_API_KEY?.trim() && !process.env.OPENAI_API_KEY.trim().startsWith("sk-or-")) {
    providers.push("openai");
  }
  return providers;
}

const recentProofs = new Map<string, number>();

function devicePolicy() {
  // Setting the list to "deny" blocks all profiles. Empty is legacy compatibility.
  return process.env.NOVA_ALLOWED_DEVICES?.trim() || "";
}

function revokedDevices() {
  const raw = process.env.NOVA_REVOKED_DEVICES?.trim() || "";
  return raw ? new Set(raw.toLowerCase().split(/[,\s]+/).filter(Boolean)) : new Set();
}

function verifyDeviceSignature(
  req: NextRequest,
  body: Buffer,
  allowlist: Set<string> | null
): { ok: true; id: string } | { ok: false } {
  const publicKey = req.headers.get("x-nova-device") || "";
  const proof = req.headers.get("x-nova-proof") || "";
  const ts = req.headers.get("x-nova-time") || "";
  const nonce = req.headers.get("x-nova-nonce") || "";
  const now = Math.floor(Date.now() / 1000);
  if (!/^[\w-]{43}$/.test(publicKey) || !/^[\w-]{86}$/.test(proof) ||
      !/^\d{10}$/.test(ts) || Math.abs(now - Number(ts)) > 90 || !/^[a-f0-9]{32}$/.test(nonce)) {
    return { ok: false };
  }
  const raw = Buffer.from(publicKey, "base64url");
  const id = createHash("sha256").update(raw).digest("hex").slice(0, 32);
  if (revokedDevices().has(id)) return { ok: false };
  if (allowlist && !allowlist.has(id)) return { ok: false };
  const digest = createHash("sha256").update(body).digest("hex");
  const content = Buffer.from(["nova-ai-v1", ts, nonce, digest].join("\n"));
  const key = Buffer.concat([Buffer.from("302a300506032b6570032100", "hex"), raw]);
  try {
    if (!verify(null, content, { key, type: "spki", format: "der" }, Buffer.from(proof, "base64url"))) {
      return { ok: false };
    }
  } catch {
    return { ok: false };
  }
  for (const [k, expires] of recentProofs) if (expires <= now) recentProofs.delete(k);
  const token = id + nonce;
  if (recentProofs.has(token) || recentProofs.size >= 16384) return { ok: false };
  recentProofs.set(token, Number(ts) + 90);
  return { ok: true, id };
}

function authorizedGatewayRequest(req: NextRequest, body: Buffer): { ok: boolean; rateKey?: string } {
  const policy = devicePolicy();
  const hasSigHeaders = Boolean(
    req.headers.get("x-nova-device") ||
    req.headers.get("x-nova-proof") ||
    req.headers.get("x-nova-time") ||
    req.headers.get("x-nova-nonce")
  );
  if (policy) {
    const allowlist = new Set(policy.toLowerCase().split(/[,\s]+/).filter(Boolean));
    const sig = verifyDeviceSignature(req, body, allowlist);
    if (sig.ok) return { ok: true, rateKey: sig.id };
    return { ok: false };
  }
  if (hasSigHeaders) {
    const sig = verifyDeviceSignature(req, body, null);
    return sig.ok ? { ok: true, rateKey: sig.id } : { ok: false };
  }
  const sharedSecret = process.env.NOVA_GATEWAY_TOKEN?.trim();
  if (!sharedSecret) return { ok: true };
  const authHeader = req.headers.get("authorization") || "";
  const bearer = authHeader.toLowerCase().startsWith("bearer ") ? authHeader.slice(7).trim() : "";
  const clientToken = req.headers.get("x-nova-client-token")?.trim() || "";
  return { ok: bearer === sharedSecret || clientToken === sharedSecret };
}

async function transcribe(body: GatewayRequestBody, quotaKey: string) {
  const key = process.env.GROQ_API_KEY?.trim();
  if (!key) return NextResponse.json({ok:false}, {status:503});
  const wav = body.mime === "audio/wav";
  if ((!wav && body.mime !== "audio/webm") || typeof body.audio !== "string" ||
      body.audio.length > 4_000_000 || !/^[A-Za-z0-9+/]+={0,2}$/.test(body.audio)) {
    return NextResponse.json({ok:false}, {status:400});
  }
  const bytes = Buffer.from(body.audio, "base64");
  if (bytes.length < 44 || (wav ? bytes.toString("ascii",0,4) !== "RIFF" || bytes.toString("ascii",8,12) !== "WAVE"
      : bytes.readUInt32BE(0) !== 0x1a45dfa3)) return NextResponse.json({ok:false}, {status:400});
  if (!checkRateLimit("speech/" + quotaKey).allowed) return NextResponse.json({ok:false}, {status:429});
  const form = new FormData();
  form.append("file", new Blob([new Uint8Array(bytes)],{type:wav ? "audio/wav" : "audio/webm"}), wav ? "speech.wav" : "speech.webm");
  form.append("model","whisper-large-v3-turbo");
  form.append("temperature","0");
  form.append("prompt","Hindi and Hinglish commands. Nova, Chrome, VS Code, GitHub, website banao, folder kholo, battery status.");
  if (body.language === "hi" || body.language === "en") form.append("language", body.language);
  try {
    const result = await fetch("https://api.groq.com/openai/v1/audio/transcriptions", {
      method:"POST",headers:{Authorization:"Bearer " + key},body:form,redirect:"error",signal:AbortSignal.timeout(5500),
    });
    if (result.ok) {
      const json = await result.json();
      if (typeof json.text === "string") return NextResponse.json({ok:true,text:json.text.slice(0,4000)},
        {headers:{"Cache-Control":"no-store"}});
    }
  } catch { /* Local speech handles provider unavailability. */ }
  return NextResponse.json({ok:false}, {status:502});
}

function normalizeMessages(body: GatewayRequestBody): {
  messages: ChatMessage[];
  systemPrompt: string;
  taskType: string;
  temperature: number;
  maxTokens: number;
} | { error: string } {
  const rawType = typeof body.task_type === "string" ? body.task_type.trim().toLowerCase() : "chat";
  const taskType = ["coding", "fix", "code", "dev"].includes(rawType) ? "coding" : rawType;
  const coding = taskType === "coding";
  const rawSystem = typeof body.system_prompt === "string" ? body.system_prompt : "";
  const messages: ChatMessage[] = [];

  if (Array.isArray(body.messages)) {
    for (const item of body.messages.slice(-MAX_MESSAGES)) {
      if (!item || typeof item !== "object") continue;
      const role = item.role === "assistant" || item.role === "system" ? item.role : "user";
      const content = typeof item.content === "string" ? item.content.trim() : "";
      if (!content) continue;
      messages.push({ role, content });
    }
  } else if (typeof body.prompt === "string" && body.prompt.trim()) {
    messages.push({ role: "user", content: body.prompt.trim() });
  }

  if (messages.length === 0) {
    return { error: "At least one non-empty message is required." };
  }

  let totalChars = rawSystem.length;
  for (const m of messages) totalChars += m.content.length;
  // Keep the current request and system instructions when a long conversation grows.
  const budget = coding ? 48000 : MAX_TOTAL_CHARS;
  while (totalChars > budget && messages.length > 1) {
    const oldest = messages.findIndex(m => m.role !== "system");
    if (oldest < 0 || oldest === messages.length - 1) break;
    totalChars -= messages.splice(oldest, 1)[0].content.length;
  }
  if (totalChars > budget) {
    return { error: "Prompt exceeds gateway character budget." };
  }

  const rawTemp = typeof body.temperature === "number" ? body.temperature : 0.7;
  const temperature = Math.min(1.5, Math.max(0, Number.isFinite(rawTemp) ? rawTemp : 0.7));
  const rawMax = typeof body.max_tokens === "number" ? body.max_tokens : 800;
  const maxTokens = Math.min(coding ? 8192 : 2048, Math.max(32, Math.round(Number.isFinite(rawMax) ? rawMax : 800)));

  return { messages, systemPrompt: rawSystem, taskType, temperature, maxTokens };
}

async function callOpenAiCompatible(
  url: string,
  apiKey: string,
  model: string,
  messages: ChatMessage[],
  systemPrompt: string,
  temperature: number,
  maxTokens: number,
  timeoutMs: number
): Promise<string> {
  const fullMessages: ChatMessage[] = systemPrompt
    ? [{ role: "system", content: systemPrompt }, ...messages]
    : messages;
  const groq = url.startsWith("https://api.groq.com/");
  const jsonPlan = groq && /\breturn only valid json\b/i.test(systemPrompt)
    && systemPrompt.includes('"changes"');

  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  try {
    const res = await fetch(url, {
      method: "POST",
      headers: {
        Authorization: `Bearer ${apiKey}`,
        "Content-Type": "application/json",
      },
      body: JSON.stringify({
        model,
        messages: fullMessages,
        temperature,
        ...(jsonPlan ? { response_format: { type: "json_object" } } : {}),
        ...(groq && model === "qwen/qwen3.8-27b" && !jsonPlan && maxTokens <= 2048
          ? { reasoning_effort: "none" } : {}),
        ...(groq && model === "openai/gpt-oss-120b" && jsonPlan ? { reasoning_effort: "low" } : {}),
        max_tokens: maxTokens,
        stream: false,
      }),
      signal: controller.signal,
    });
    if (!res.ok) {
      throw new Error(`HTTP ${res.status}`);
    }
    const data = (await res.json()) as { choices?: Array<{ finish_reason?: string; message?: { content?: string } }> };
    if (data.choices?.[0]?.finish_reason === "length") throw new Error("Incomplete provider response");
    const rawReply = data?.choices?.[0]?.message?.content?.trim() || "";
    const reply = rawReply.replace(/<think>[\s\S]*?<\/think>/gi, "").trim();
    if (jsonPlan) {
      const plan = JSON.parse(reply);
      if (!Array.isArray(plan?.changes)) throw new Error("Missing change plan");
    }
    if (!reply) throw new Error("Empty model response");
    return reply;
  } finally {
    clearTimeout(timer);
  }
}

async function discoverGroqModels(apiKey: string): Promise<string[]> {
  try {
    const res = await fetch("https://api.groq.com/openai/v1/models", {
      signal: AbortSignal.timeout(1200),
      headers: { Authorization: `Bearer ${apiKey}` },
    });
    if (!res.ok) return [];
    const data = (await res.json()) as { data?: Array<{ id?: string; active?: boolean }> };
    return (data.data || [])
      .map((m) => m.id || "")
      .filter((id) => id && !/whisper|guard|tts|safeguard|embed/i.test(id));
  } catch {
    return [];
  }
}

async function discoverGeminiModels(apiKey: string): Promise<string[]> {
  try {
    const res = await fetch(
      "https://generativelanguage.googleapis.com/v1beta/models",
      { signal: AbortSignal.timeout(1200), headers: { "x-goog-api-key": apiKey } }
    );
    if (!res.ok) return [];
    const data = (await res.json()) as {
      models?: Array<{ name?: string; supportedGenerationMethods?: string[] }>;
    };
    return (data.models || [])
      .filter((m) => m.supportedGenerationMethods?.includes("generateContent"))
      .map((m) => (m.name || "").replace(/^models\//, ""))
      .filter((name) => name.includes("gemini") && !/embedding|tts|image|thinking-exp/i.test(name));
  } catch {
    return [];
  }
}

async function callGemini(
  apiKey: string,
  model: string,
  messages: ChatMessage[],
  systemPrompt: string,
  temperature: number,
  maxTokens: number,
  timeoutMs: number
): Promise<string> {
  const contents = messages
    .filter((m) => m.role !== "system")
    .map((m) => ({
      role: m.role === "assistant" ? "model" : "user",
      parts: [{ text: m.content }],
    }));

  if (contents.length === 0) {
    contents.push({ role: "user", parts: [{ text: "Hello" }] });
  }

  const systemParts = [
    ...(systemPrompt ? [{ text: systemPrompt }] : []),
    ...messages.filter((m) => m.role === "system").map((m) => ({ text: m.content })),
  ];

  const payload: Record<string, unknown> = {
    contents,
    generationConfig: {
      temperature,
      maxOutputTokens: maxTokens,
    },
  };
  if (systemParts.length > 0) {
    payload.system_instruction = { parts: systemParts };
  }

  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  try {
    const url = `https://generativelanguage.googleapis.com/v1beta/models/${encodeURIComponent(model)}:generateContent`;
    const res = await fetch(url, {
      method: "POST",
      headers: { "Content-Type": "application/json", "x-goog-api-key": apiKey },
      body: JSON.stringify(payload),
      signal: controller.signal,
    });
    if (!res.ok) {
      throw new Error(`HTTP ${res.status}`);
    }
    const data = (await res.json()) as {
      candidates?: Array<{ finishReason?: string; content?: { parts?: Array<{ text?: string }> } }>;
    };
    if (data.candidates?.[0]?.finishReason === "MAX_TOKENS") throw new Error("Incomplete provider response");
    const reply = (data?.candidates?.[0]?.content?.parts || [])
      .map((p) => p.text || "")
      .join("")
      .trim();
    if (!reply) throw new Error("Empty Gemini response");
    return reply;
  } finally {
    clearTimeout(timer);
  }
}

export async function GET() {
  const providers = getConfiguredProviders();
  return NextResponse.json(
    {
      ok: true,
      configured: providers.length > 0,
      requiresDeviceApproval: Boolean(devicePolicy()),
      requiresClientToken: Boolean(process.env.NOVA_GATEWAY_TOKEN?.trim()),
    },
    { status: 200, headers: { "Cache-Control": "no-store, max-age=0" } }
  );
}

export async function POST(req: NextRequest) {
  // The desktop identifier is a compatibility check, not a secret or a quota key.
  const hasSignedDevice = Boolean(req.headers.get("x-nova-device") && req.headers.get("x-nova-proof"));
  const clientId = req.headers.get("x-nova-client-id") || "";
  if (!hasSignedDevice && !process.env.NOVA_GATEWAY_TOKEN?.trim() && !/^[a-f0-9]{24}$/.test(clientId)) {
    return NextResponse.json({ ok: false, error: "Use the Nova desktop client." }, { status: 401 });
  }
  if (!req.headers.get("content-type")?.toLowerCase().startsWith("application/json")) {
    return NextResponse.json({ ok: false, error: "Expected JSON." }, { status: 415 });
  }
  const ip = req.headers.get("x-vercel-forwarded-for")?.split(",")[0]?.trim()
    || req.headers.get("x-forwarded-for")?.split(",")[0]?.trim() || "unknown";

  let body: GatewayRequestBody;
  try {
    const limit = 4_050_000;
    if (Number(req.headers.get("content-length")) > limit) {
      return NextResponse.json({ ok: false, error: "Request too large." }, { status: 413 });
    }
    const bytes = Buffer.from(await req.arrayBuffer());
    if (bytes.length > limit) return NextResponse.json({ok:false}, {status:413});
    const auth = authorizedGatewayRequest(req, bytes);
    if (!auth.ok) {
      return NextResponse.json({ ok: false, error: "Unauthorized gateway request." }, { status: 401 });
    }
    body = JSON.parse(bytes.toString("utf8")) as GatewayRequestBody;
    if (!body || typeof body !== "object" || Array.isArray(body)) throw new Error("Invalid body");
    if (body.task_type === "transcription") return transcribe(body, auth.rateKey || ip);
    const rate = checkRateLimit(ip);
    if (!rate.allowed) {
      return NextResponse.json(
        { ok: false, error: "Rate limit reached. Please retry shortly." },
        { status: 429, headers: { "Retry-After": String(rate.retryAfterSec || 60) } }
      );
    }
    if (bytes.length > 256_000) return NextResponse.json({ok:false}, {status:413});
  } catch {
    const rate = checkRateLimit(ip);
    if (!rate.allowed) {
      return NextResponse.json(
        { ok: false, error: "Rate limit reached. Please retry shortly." },
        { status: 429, headers: { "Retry-After": String(rate.retryAfterSec || 60) } }
      );
    }
    return NextResponse.json({ ok: false, error: "Invalid JSON payload." }, { status: 400 });
  }

  const normalized = normalizeMessages(body);
  if ("error" in normalized) {
    return NextResponse.json({ ok: false, error: normalized.error }, { status: 400 });
  }

  const available = getConfiguredProviders();
  if (available.length === 0) {
    return NextResponse.json(
      { ok: false, error: "Cloud AI gateway has no server-side provider keys configured yet." },
      { status: 503 }
    );
  }

  const order =
    normalized.taskType === "coding"
      ? ["groq", "gemini", "openrouter", "deepseek", "openai"]
      : ["groq", "gemini", "openrouter", "openai", "deepseek"];

  const groqKey = process.env.GROQ_API_KEY?.trim() || "";
  const geminiKey = process.env.GEMINI_API_KEY?.trim() || "";
  const deepseekKey = process.env.DEEPSEEK_API_KEY?.trim() || "";
  const openaiRaw = process.env.OPENAI_API_KEY?.trim() || "";
  const openrouterKey =
    process.env.OPENROUTER_API_KEY?.trim() || (openaiRaw.startsWith("sk-or-") ? openaiRaw : "");
  const openaiKey = openaiRaw && !openaiRaw.startsWith("sk-or-") ? openaiRaw : "";

  // Leave room for a fallback within the desktop client's 25 second timeout.
  const deadline = Date.now() + 22_000;
  const normalizedTask = normalized.taskType;
  let attempts = 0;
  function nextTimeout() {
    const remaining = deadline - Date.now();
    if (req.signal.aborted || remaining < 600 || ++attempts > 6) throw new Error("Request budget exhausted");
    return Math.min(normalizedTask === "coding" ? 14500 : 9500, remaining);
  }

  for (const provider of order) {
    if (req.signal.aborted || Date.now() >= deadline || attempts >= 6) break;
    try {
      if (provider === "groq" && groqKey) {
        const candidates = [
          process.env.NOVA_GROQ_MODEL?.trim(),
          normalizedTask === "coding" ? "openai/gpt-oss-120b" : undefined,
          "qwen/qwen3.8-27b",
          "openai/gpt-oss-120b",
          "llama-3.3-70b-versatile",
          "llama-3.1-8b-instant",
        ].filter((x): x is string => Boolean(x));
        let discover = true;
        for (const model of [...new Set(candidates)]) {
          try {
            const reply = await callOpenAiCompatible(
              "https://api.groq.com/openai/v1/chat/completions",
              groqKey,
              model,
              normalized.messages,
              normalized.systemPrompt,
              normalized.temperature,
              normalized.maxTokens, nextTimeout()
            );
            return NextResponse.json({ ok: true, reply, provider: "groq", model }, { status: 200 });
          } catch (err) {
            const msg = err instanceof Error ? err.message : "Failed";
            if (!msg.includes("HTTP 404") && !msg.includes("400")) { discover = false; break; }
          }
        }
        if (attempts >= 6 || Date.now() >= deadline || req.signal.aborted) continue;
        if (!discover) continue;
        const liveGroq = await discoverGroqModels(groqKey);
        for (const model of liveGroq.slice(0, 2)) {
          try {
            const reply = await callOpenAiCompatible(
              "https://api.groq.com/openai/v1/chat/completions",
              groqKey,
              model,
              normalized.messages,
              normalized.systemPrompt,
              normalized.temperature,
              normalized.maxTokens, nextTimeout()
            );
            return NextResponse.json({ ok: true, reply, provider: "groq", model }, { status: 200 });
          } catch {
            // Try the next available provider without disclosing upstream errors.
          }
        }
        continue;
      }
      if (provider === "gemini" && geminiKey) {
        const candidates = [
          process.env.NOVA_GEMINI_MODEL?.trim(),
          "gemini-2.5-flash",
          "gemini-2.5-flash-lite",
          "gemini-2.0-flash",
        ].filter((x): x is string => Boolean(x));
        let discover = true;
        for (const model of [...new Set(candidates)]) {
          try {
            const reply = await callGemini(
              geminiKey,
              model,
              normalized.messages,
              normalized.systemPrompt,
              normalized.temperature,
              normalized.maxTokens, nextTimeout()
            );
            return NextResponse.json({ ok: true, reply, provider: "gemini", model }, { status: 200 });
          } catch (err) {
            const msg = err instanceof Error ? err.message : "Failed";
            if (!msg.includes("HTTP 404")) { discover = false; break; }
          }
        }
        if (attempts >= 6 || Date.now() >= deadline || req.signal.aborted) continue;
        if (!discover) continue;
        const liveGemini = await discoverGeminiModels(geminiKey);
        for (const model of liveGemini.slice(0, 2)) {
          try {
            const reply = await callGemini(
              geminiKey,
              model,
              normalized.messages,
              normalized.systemPrompt,
              normalized.temperature,
              normalized.maxTokens, nextTimeout()
            );
            return NextResponse.json({ ok: true, reply, provider: "gemini", model }, { status: 200 });
          } catch {
            // Try the next available provider without disclosing upstream errors.
          }
        }
        continue;
      }
      if (provider === "deepseek" && deepseekKey) {
        const model = process.env.NOVA_DEEPSEEK_MODEL?.trim() || "deepseek-chat";
        const reply = await callOpenAiCompatible(
          "https://api.deepseek.com/chat/completions",
          deepseekKey,
          model,
          normalized.messages,
          normalized.systemPrompt,
          normalized.temperature,
          normalized.maxTokens, nextTimeout()
        );
        return NextResponse.json({ ok: true, reply, provider: "deepseek", model }, { status: 200 });
      }
      if (provider === "openrouter" && openrouterKey) {
        const candidates = [
          process.env.NOVA_OPENROUTER_MODEL?.trim(),
          "openrouter/free",
          "meta-llama/llama-3.3-70b-instruct:free",
          "google/gemma-3-27b-it:free",
          "nvidia/nemotron-3.5-lightning:free",
        ].filter((x): x is string => Boolean(x));
        for (const model of [...new Set(candidates)]) {
          try {
            const reply = await callOpenAiCompatible(
              "https://openrouter.ai/api/v1/chat/completions",
              openrouterKey,
              model,
              normalized.messages,
              normalized.systemPrompt,
              normalized.temperature,
              normalized.maxTokens, nextTimeout()
            );
            return NextResponse.json({ ok: true, reply, provider: "openrouter", model }, { status: 200 });
          } catch {
            // Try the next available provider without disclosing upstream errors.
          }
        }
        continue;
      }
      if (provider === "openai" && openaiKey) {
        const model = process.env.NOVA_OPENAI_MODEL?.trim() || "gpt-4.1-mini";
        const reply = await callOpenAiCompatible(
          "https://api.openai.com/v1/chat/completions",
          openaiKey,
          model,
          normalized.messages,
          normalized.systemPrompt,
          normalized.temperature,
          normalized.maxTokens, nextTimeout()
        );
        return NextResponse.json({ ok: true, reply, provider: "openai", model }, { status: 200 });
      }
    } catch {
      // Try the next available provider without disclosing upstream errors.
    }
  }

  return NextResponse.json(
    { ok: false, error: "Upstream AI providers did not return a valid reply." },
    { status: 502 }
  );
}
