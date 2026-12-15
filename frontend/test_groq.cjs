const fs = require('fs');

async function test() {
  const key = process.env.GROQ_API_KEY || "";
  if (!key) {
    console.log("Skipping live Groq Whisper check (set GROQ_API_KEY in env to run).");
    return;
  }
  const fd = new FormData();
  fd.append("model", "whisper-large-v3-turbo");
  fd.append("temperature", "0");
  fd.append("prompt", "Nova personal AI assistant.");
  fd.append("file", new Blob([Buffer.from([0x1a, 0x45, 0xdf, 0xa3])], { type: "audio/webm" }), "speech.webm");

  const res = await fetch("https://api.groq.com/openai/v1/audio/transcriptions", {
    method: "POST",
    headers: { Authorization: "Bearer " + key },
    body: fd
  });

  console.log("Status:", res.status);
  console.log("Body:", await res.text());
}

test().catch(console.error);
