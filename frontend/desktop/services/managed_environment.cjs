'use strict';

// Desktop accounts use the Nova gateway. Old encrypted profile data stays untouched.
function managedEnvironment(parent, port) {
  const env = { ...parent, PYTHONUNBUFFERED: '1', NOVA_PORT: String(port) };
  if (!parent.NOVA_SESSION_TOKEN && parent.NOVA_MANAGED_AI !== '1') return env;
  for (const key of Object.keys(env)) {
    if (key === 'NOVA_SESSION_TOKEN') continue;
    if (/^NOVA_(?:ALLOWED_DEVICES|REVOKED_DEVICES|GATEWAY_.*|RELEASE_.*KEY|UPDATE_.*KEY)$|^MONGODB_|^UPSTASH_/i.test(key)) {
      delete env[key];
      continue;
    }
    if (/(?:_API_KEY|_API_TOKEN|_AUTH_TOKEN|_SECRET|_SERVICE_ROLE_KEY)$|^CLOUDFLARE_|^SUPABASE_|^HF_TOKEN$|^BRAVE_|^TAVILY_|^ELEVENLABS_|^PUTER_|^OPENAI_|^ANTHROPIC_|^GEMINI_|^GROQ_|^DEEPSEEK_|^OPENROUTER_|^NVIDIA_|^AGENTSOURCE_|^RESEARCH_MODEL$|^MONGODB_URI$|^MEMORY_ENCRYPTION_KEY$|^NOVA_(?:CLOUD_AI|GATEWAY)_|^OLLAMA_|^GITHUB_TOKEN$|^GH_TOKEN$|^VERCEL_TOKEN$/i.test(key)) {
      delete env[key];
    }
  }
  env.NOVA_MANAGED_AI = '1';
  env.NOVA_CLOUD_AI_URL = 'https://nova-ai-blond-pi.vercel.app/api/ai/chat';
  return env;
}
module.exports = { managedEnvironment };
