/**
 * NOVA Universal Intent Router v3.0
 * ─────────────────────────────────────────────────────────────────
 * Classifies any user message into the correct action type and
 * executes it. Works for ANY app, ANY website, multi-step tasks.
 *
 * Architecture:
 *   1. Frontend classifies intent (fast, no network)
 *   2. Routes to the best executor:
 *      - URL / domain → open in browser (no backend needed)
 *      - App launch   → /api/launch-app or /api/agent (dynamic)
 *      - Multi-step   → /api/agent (handles chaining)
 *      - Search       → build URL, open in browser
 *   3. Falls back gracefully at every level
 *
 * Extending:
 *   Add new app aliases     → APP_ALIASES
 *   Add new search engines  → SEARCH_ENGINES
 *   Add site search patterns → SITE_SEARCH_URLS in agent.py
 */

import { STATUS } from '../services/status.js';

const BACKEND = `http://127.0.0.1:${globalThis.novaDesktop?.localPort || 8000}`;

// ════════════════════════════════════════════════════════════════
// STATIC APP ALIASES — maps user words to macOS app names
// Used for instant local matching before hitting the backend
// ════════════════════════════════════════════════════════════════

export const APP_ALIASES = {
  // Browsers
  chrome: 'Google Chrome', safari: 'Safari', firefox: 'Firefox',
  brave: 'Brave Browser', arc: 'Arc', opera: 'Opera', edge: 'Microsoft Edge',
  // Dev
  terminal: 'Terminal', iterm: 'iTerm', iterm2: 'iTerm',
  vscode: 'Visual Studio Code', code: 'Visual Studio Code',
  cursor: 'Cursor', xcode: 'Xcode', sublime: 'Sublime Text',
  // Files & System
  finder: 'Finder', settings: 'System Settings', prefs: 'System Settings',
  activity: 'Activity Monitor', activitymonitor: 'Activity Monitor',
  disk: 'Disk Utility', keychain: 'Keychain Access',
  // Productivity
  notes: 'Notes', calendar: 'Calendar', reminders: 'Reminders',
  mail: 'Mail', messages: 'Messages', facetime: 'FaceTime',
  maps: 'Maps', photos: 'Photos', contacts: 'Contacts',
  // Utilities
  calculator: 'Calculator', preview: 'Preview', textedit: 'TextEdit',
  stickies: 'Stickies', screenshot: 'Screenshot',
  // Communication
  slack: 'Slack', discord: 'Discord', zoom: 'zoom.us',
  teams: 'Microsoft Teams', telegram: 'Telegram',
  whatsapp: 'WhatsApp', signal: 'Signal', skype: 'Skype',
  // Media
  spotify: 'Spotify', music: 'Music', podcasts: 'Podcasts', vlc: 'VLC',
  // Design
  figma: 'Figma', sketch: 'Sketch', notion: 'Notion', obsidian: 'Obsidian',
  // Office
  word: 'Microsoft Word', excel: 'Microsoft Excel',
  powerpoint: 'Microsoft PowerPoint', outlook: 'Microsoft Outlook',
  pages: 'Pages', numbers: 'Numbers', keynote: 'Keynote',
};

// ════════════════════════════════════════════════════════════════
// WEBSITE RESOLVER — brand names → canonical URLs
// No .com required. Handles spoken names + common misspellings.
// ════════════════════════════════════════════════════════════════

const WEBSITE_RESOLVER = {
  // ── Google ecosystem ──────────────────────────────────────────
  google:           'https://www.google.com',
  gmail:            'https://mail.google.com',
  'google mail':    'https://mail.google.com',
  'google drive':   'https://drive.google.com',
  drive:            'https://drive.google.com',
  'google docs':    'https://docs.google.com',
  docs:             'https://docs.google.com',
  'google sheets':  'https://sheets.google.com',
  sheets:           'https://sheets.google.com',
  'google slides':  'https://slides.google.com',
  slides:           'https://slides.google.com',
  'google maps':    'https://maps.google.com',
  'google photos':  'https://photos.google.com',
  'google translate': 'https://translate.google.com',
  'google calendar': 'https://calendar.google.com',
  meet:             'https://meet.google.com',
  'google meet':    'https://meet.google.com',
  gemini:           'https://gemini.google.com',
  'google gemini':  'https://gemini.google.com',
  classroom:        'https://classroom.google.com',

  // ── AI / LLM tools ────────────────────────────────────────────
  chatgpt:          'https://chat.openai.com',
  'chat gpt':       'https://chat.openai.com',
  gpt:              'https://chat.openai.com',
  openai:           'https://chat.openai.com',
  claude:           'https://claude.ai',
  anthropic:        'https://claude.ai',
  perplexity:       'https://www.perplexity.ai',
  'perplexity ai':  'https://www.perplexity.ai',
  mistral:          'https://chat.mistral.ai',
  groq:             'https://groq.com',
  huggingface:      'https://huggingface.co',
  'hugging face':   'https://huggingface.co',
  'character ai':   'https://character.ai',
  'poe':            'https://poe.com',
  copilot:          'https://copilot.microsoft.com',
  midjourney:       'https://www.midjourney.com',
  'stable diffusion': 'https://stability.ai',
  runway:           'https://runwayml.com',
  sora:             'https://openai.com/sora',
  bolt:             'https://bolt.new',
  'v0':             'https://v0.dev',
  lovable:          'https://lovable.dev',
  cursor:           'https://www.cursor.com',

  // ── Video ─────────────────────────────────────────────────────
  youtube:          'https://www.youtube.com',
  yt:               'https://www.youtube.com',
  netflix:          'https://www.netflix.com',
  netfix:           'https://www.netflix.com',   // common misspelling
  'prime video':    'https://www.amazon.com/prime-video',
  'amazon prime':   'https://www.amazon.com/prime-video',
  'prime':          'https://www.amazon.com/prime-video',
  hotstar:          'https://www.hotstar.com',
  'disney hotstar': 'https://www.hotstar.com',
  disney:           'https://www.disneyplus.com',
  'disney plus':    'https://www.disneyplus.com',
  hulu:             'https://www.hulu.com',
  twitch:           'https://www.twitch.tv',
  vimeo:            'https://vimeo.com',
  dailymotion:      'https://www.dailymotion.com',
  zee5:             'https://www.zee5.com',
  sonyliv:          'https://www.sonyliv.com',
  jiocinema:        'https://www.jiocinema.com',
  mxplayer:         'https://www.mxplayer.in',
  crunchyroll:      'https://www.crunchyroll.com',

  // ── Social ────────────────────────────────────────────────────
  facebook:         'https://www.facebook.com',
  fb:               'https://www.facebook.com',
  instagram:        'https://www.instagram.com',
  insta:            'https://www.instagram.com',
  twitter:          'https://x.com',
  x:                'https://x.com',
  'x twitter':      'https://x.com',
  reddit:           'https://www.reddit.com',
  linkedin:         'https://www.linkedin.com',
  pinterest:        'https://www.pinterest.com',
  snapchat:         'https://www.snapchat.com',
  tiktok:           'https://www.tiktok.com',
  'tik tok':        'https://www.tiktok.com',
  tumblr:           'https://www.tumblr.com',
  quora:            'https://www.quora.com',
  threads:          'https://www.threads.net',
  mastodon:         'https://mastodon.social',
  bluesky:          'https://bsky.app',
  'blue sky':       'https://bsky.app',
  discord:          'https://discord.com',
  slack:            'https://slack.com',
  telegram:         'https://web.telegram.org',
  whatsapp:         'https://web.whatsapp.com',
  'whatsapp web':   'https://web.whatsapp.com',
  signal:           'https://signal.org',

  // ── Shopping ─────────────────────────────────────────────────
  amazon:           'https://www.amazon.com',
  'amazon india':   'https://www.amazon.in',
  flipkart:         'https://www.flipkart.com',
  meesho:           'https://www.meesho.com',
  myntra:           'https://www.myntra.com',
  ajio:             'https://www.ajio.com',
  nykaa:            'https://www.nykaa.com',
  snapdeal:         'https://www.snapdeal.com',
  ebay:             'https://www.ebay.com',
  etsy:             'https://www.etsy.com',
  shopify:          'https://www.shopify.com',
  walmart:          'https://www.walmart.com',

  // ── Dev & Tech ────────────────────────────────────────────────
  github:           'https://github.com',
  gitlab:           'https://gitlab.com',
  bitbucket:        'https://bitbucket.org',
  stackoverflow:    'https://stackoverflow.com',
  'stack overflow': 'https://stackoverflow.com',
  mdn:              'https://developer.mozilla.org',
  devto:            'https://dev.to',
  'dev to':         'https://dev.to',
  'hacker news':    'https://news.ycombinator.com',
  hackernews:       'https://news.ycombinator.com',
  npm:              'https://www.npmjs.com',
  pypi:             'https://pypi.org',
  codepen:          'https://codepen.io',
  replit:           'https://replit.com',
  codesandbox:      'https://codesandbox.io',
  vercel:           'https://vercel.com',
  netlify:          'https://www.netlify.com',
  'railway':        'https://railway.app',
  supabase:         'https://supabase.com',
  firebase:         'https://firebase.google.com',
  'cloud flare':    'https://www.cloudflare.com',
  cloudflare:       'https://www.cloudflare.com',
  digitalocean:     'https://www.digitalocean.com',
  aws:              'https://aws.amazon.com',
  azure:            'https://azure.microsoft.com',
  'google cloud':   'https://cloud.google.com',
  gcp:              'https://cloud.google.com',

  // ── News & Info ───────────────────────────────────────────────
  wikipedia:        'https://en.wikipedia.org',
  wiki:             'https://en.wikipedia.org',
  bbc:              'https://www.bbc.com',
  'bbc news':       'https://www.bbc.com/news',
  cnn:              'https://www.cnn.com',
  reuters:          'https://www.reuters.com',
  techcrunch:       'https://techcrunch.com',
  theverge:         'https://www.theverge.com',
  wired:            'https://www.wired.com',
  medium:           'https://medium.com',
  substack:         'https://substack.com',
  'times of india': 'https://timesofindia.indiatimes.com',
  ndtv:             'https://www.ndtv.com',

  // ── Productivity / Tools ──────────────────────────────────────
  notion:           'https://www.notion.so',
  obsidian:         'https://obsidian.md',
  trello:           'https://trello.com',
  asana:            'https://asana.com',
  jira:             'https://www.atlassian.com/software/jira',
  confluence:       'https://www.atlassian.com/software/confluence',
  'monday':         'https://monday.com',
  clickup:          'https://clickup.com',
  airtable:         'https://airtable.com',
  miro:             'https://miro.com',
  figma:            'https://www.figma.com',
  canva:            'https://www.canva.com',
  loom:             'https://www.loom.com',
  calendly:         'https://calendly.com',
  typeform:         'https://www.typeform.com',
  zapier:           'https://zapier.com',

  // ── Finance ───────────────────────────────────────────────────
  paypal:           'https://www.paypal.com',
  stripe:           'https://dashboard.stripe.com',
  'google pay':     'https://pay.google.com',
  paytm:            'https://paytm.com',
  phonepe:          'https://www.phonepe.com',
  zerodha:          'https://zerodha.com',
  groww:            'https://groww.in',

  // ── Music ─────────────────────────────────────────────────────
  spotify:          'https://open.spotify.com',
  'apple music':    'https://music.apple.com',
  soundcloud:       'https://soundcloud.com',
  'amazon music':   'https://music.amazon.com',
  gaana:            'https://gaana.com',
  jiosaavn:         'https://www.jiosaavn.com',
  'youtube music':  'https://music.youtube.com',

  // ── Email / Comms ────────────────────────────────────────────
  outlook:          'https://outlook.live.com',
  'hotmail':        'https://outlook.live.com',
  'yahoo mail':     'https://mail.yahoo.com',
  yahoo:            'https://www.yahoo.com',
  protonmail:       'https://mail.proton.me',
  'proton mail':    'https://mail.proton.me',

  // ── Microsoft ─────────────────────────────────────────────────
  microsoft:        'https://www.microsoft.com',
  'office 365':     'https://www.office.com',
  office:           'https://www.office.com',
  'microsoft teams': 'https://teams.microsoft.com',
  teams:            'https://teams.microsoft.com',
  'one drive':      'https://onedrive.live.com',
  onedrive:         'https://onedrive.live.com',
  'one note':       'https://onenote.com',
  onenote:          'https://onenote.com',
  bing:             'https://www.bing.com',

  // ── Misc popular ─────────────────────────────────────────────
  zoom:             'https://zoom.us',
  'zoom meeting':   'https://zoom.us',
  dropbox:          'https://www.dropbox.com',
  'product hunt':   'https://www.producthunt.com',
  producthunt:      'https://www.producthunt.com',
  upwork:           'https://www.upwork.com',
  fiverr:           'https://www.fiverr.com',
  coursera:         'https://www.coursera.org',
  udemy:            'https://www.udemy.com',
  'khan academy':   'https://www.khanacademy.org',
  duolingo:         'https://www.duolingo.com',
  chess:            'https://www.chess.com',
  lichess:          'https://lichess.org',
  imdb:             'https://www.imdb.com',
  booking:          'https://www.booking.com',
  airbnb:           'https://www.airbnb.com',
  'make my trip':   'https://www.makemytrip.com',
  makemytrip:       'https://www.makemytrip.com',
};

/**
 * Stage 1-3: Synchronous registry lookup for instant known brands.
 * Returns { url, label } or null.
 */
function resolveWebsite(raw) {
  const key = raw.trim().toLowerCase()
    .replace(/\s*(dot com|dot in|dot org|dot net|dot io|dot co)\s*$/i, '') // strip spoken TLDs
    .replace(/^(the|go to|open|visit|show me|take me to)\s+/i, '')          // strip leading verbs
    .replace(/\s+/g, ' ')
    .trim();

  // 1. Direct match
  if (WEBSITE_RESOLVER[key]) return { url: WEBSITE_RESOLVER[key], label: key };

  // 2. Space-stripped match: "you tube" → "youtube", "git hub" → "github"
  const joined = key.replace(/\s+/g, '');
  if (WEBSITE_RESOLVER[joined]) return { url: WEBSITE_RESOLVER[joined], label: joined };

  // 3. Reverse partial — a known key starts with the user's input
  for (const [k, url] of Object.entries(WEBSITE_RESOLVER)) {
    if (k === joined.slice(0, k.length) && Math.abs(k.length - key.length) <= 2) {
      return { url, label: k };
    }
  }

  return null; // → caller tries async probe chain
}

// Common voice mis-hearings → corrected brand name
const SPOKEN_CORRECTIONS = {
  'net flix': 'netflix',  'you tube': 'youtube',  'face book': 'facebook',
  'what sapp': 'whatsapp', 'insta gram': 'instagram', 'twit ter': 'twitter',
  'git hub': 'github', 'linked in': 'linkedin', 'tick tock': 'tiktok',
  'snap chat': 'snapchat', 'drop box': 'dropbox', 'air bnb': 'airbnb',
  'chat g p t': 'chatgpt', 'open a i': 'openai',
  'dribble': 'dribbble',   // 1-b misspelling
  'dribbbble': 'dribbble', // 4-b misspelling
};

/**
 * Stage 4-5: Async URL probing — tries name.com, name.in, name.co
 * by pinging them via a no-cors fetch. Falls back to Google search.
 *
 * @param {string} name - clean brand word (e.g. "dribbble")
 * @returns {Promise<{ url, label, fallback? }>}
 */
async function probeURL(name) {
  const slug = name.toLowerCase().replace(/\s+/g, '');
  const candidates = [
    `https://www.${slug}.com`,
    `https://${slug}.com`,
    `https://www.${slug}.in`,
    `https://www.${slug}.co`,
    `https://www.${slug}.io`,
    `https://www.${slug}.org`,
    `https://www.${slug}.net`,
  ];

  for (const url of candidates) {
    try {
      // no-cors HEAD — we can't read the response but a non-network-error means reachable
      await fetch(url, { method: 'HEAD', mode: 'no-cors', signal: AbortSignal.timeout(2500) });
      // If fetch resolves (even opaque), URL is likely valid
      return { url, label: name, probed: true };
    } catch {
      // Network error or timeout — try next
    }
  }
  return null; // all probes failed → caller falls back to Google
}

// ════════════════════════════════════════════════════════════════
// SEARCH ENGINES
// ════════════════════════════════════════════════════════════════

const SEARCH_ENGINES = {
  google:       (q) => `https://www.google.com/search?q=${encodeURIComponent(q)}`,
  youtube:      (q) => `https://www.youtube.com/results?search_query=${encodeURIComponent(q)}`,
  bing:         (q) => `https://www.bing.com/search?q=${encodeURIComponent(q)}`,
  duckduckgo:   (q) => `https://duckduckgo.com/?q=${encodeURIComponent(q)}`,
  ddg:          (q) => `https://duckduckgo.com/?q=${encodeURIComponent(q)}`,
  reddit:       (q) => `https://www.reddit.com/search/?q=${encodeURIComponent(q)}`,
  amazon:       (q) => `https://www.amazon.com/s?k=${encodeURIComponent(q)}`,
  github:       (q) => `https://github.com/search?q=${encodeURIComponent(q)}`,
  stackoverflow:(q) => `https://stackoverflow.com/search?q=${encodeURIComponent(q)}`,
  wikipedia:    (q) => `https://en.wikipedia.org/w/index.php?search=${encodeURIComponent(q)}`,
  twitter:      (q) => `https://x.com/search?q=${encodeURIComponent(q)}`,
  npm:          (q) => `https://www.npmjs.com/search?q=${encodeURIComponent(q)}`,
  flipkart:     (q) => `https://www.flipkart.com/search?q=${encodeURIComponent(q)}`,
  ebay:         (q) => `https://www.ebay.com/sch/i.html?_nkw=${encodeURIComponent(q)}`,
};

// ════════════════════════════════════════════════════════════════
// AI TOOL ORCHESTRATOR
// Detect "open ChatGPT and ask X" → open with prompt pre-filled
// Most AI tools support ?q= URL parameter for prompt injection
// ════════════════════════════════════════════════════════════════

const AI_TOOLS = {
  chatgpt: {
    name: 'ChatGPT',
    aliases: ['chat gpt', 'gpt', 'gpt4', 'gpt-4', 'openai chat', 'openai', 'chat openai'],
    // chatgpt.com/?q= pre-fills AND auto-submits on load
    url: (p) => `https://chatgpt.com/?q=${encodeURIComponent(p)}`,
  },
  claude: {
    name: 'Claude',
    aliases: ['anthropic', 'claude ai', 'claude 3', 'sonnet', 'opus', 'claude sonnet'],
    url: (p) => `https://claude.ai/new?q=${encodeURIComponent(p)}`,
  },
  gemini: {
    name: 'Gemini',
    aliases: ['google gemini', 'bard', 'google bard', 'gemini ai', 'gemini pro'],
    url: (p) => `https://gemini.google.com/app?q=${encodeURIComponent(p)}`,
  },
  perplexity: {
    name: 'Perplexity',
    aliases: ['perplexity ai', 'perplx', 'perplexity search'],
    url: (p) => `https://www.perplexity.ai/search?q=${encodeURIComponent(p)}`,
  },
  grok: {
    name: 'Grok',
    aliases: ['grok ai', 'xai', 'x ai', 'x grok'],
    url: (p) => `https://grok.com/?q=${encodeURIComponent(p)}`,
  },
  copilot: {
    name: 'Copilot',
    aliases: ['microsoft copilot', 'bing copilot', 'bing chat', 'bing ai', 'ms copilot'],
    url: (p) => `https://copilot.microsoft.com/?q=${encodeURIComponent(p)}`,
  },
  codex: {
    name: 'OpenAI Codex',
    aliases: ['openai codex', 'codex ai', 'code ai', 'ai coder', 'openai code'],
    url: (p) => `https://chat.openai.com/?q=${encodeURIComponent(p)}`,
  },
  cursor_ai: {
    name: 'Cursor AI',
    aliases: ['cursor', 'cursor ai', 'cursor chat', 'cursor ide'],
    url: (p) => `https://www.cursor.com/?q=${encodeURIComponent(p)}`,
  },

  phind: {
    name: 'Phind',
    aliases: ['phind ai', 'phind search', 'phind code'],
    url: (p) => `https://www.phind.com/search?q=${encodeURIComponent(p)}`,
  },
  you: {
    name: 'You.com',
    aliases: ['you.com', 'you ai', 'youcom', 'you chat'],
    url: (p) => `https://you.com/search?q=${encodeURIComponent(p)}&tbm=youchat`,
  },
  mistral: {
    name: 'Mistral',
    aliases: ['mistral ai', 'le chat', 'lechat', 'mistral chat'],
    url: (p) => `https://chat.mistral.ai/chat?q=${encodeURIComponent(p)}`,
  },
  poe: {
    name: 'Poe',
    aliases: ['poe ai', 'poe chat'],
    url: (p) => `https://poe.com/s?q=${encodeURIComponent(p)}`,
  },
  groq: {
    name: 'Groq',
    aliases: ['groq ai', 'groq chat'],
    url: (p) => `https://groq.com/?q=${encodeURIComponent(p)}`,
  },
  blackbox: {
    name: 'Blackbox AI',
    aliases: ['blackbox', 'blackbox ai', 'blackboxai'],
    url: (p) => `https://www.blackbox.ai/?q=${encodeURIComponent(p)}`,
  },
  codeium: {
    name: 'Codeium',
    aliases: ['codeium ai', 'windsurf'],
    url: (p) => `https://codeium.com/chat?q=${encodeURIComponent(p)}`,
  },
};

// Flat alias → tool key map
const AI_TOOL_ALIASES = {};
for (const [key, tool] of Object.entries(AI_TOOLS)) {
  AI_TOOL_ALIASES[key] = key;
  for (const alias of tool.aliases) AI_TOOL_ALIASES[alias] = key;
}

function parseAIOrchestrator(text) {
  const t = text.trim();
  const actionVerbs = 'ask|tell|type|generate|write|fix|do|explain|help|create|code|build|analyze|review|check|search|summarize|translate|convert|debug|solve|make|show|give|produce|draft|design|suggest|improve|optimize|refactor|test|implement|send|submit|post|enter|run|start|try|use|get|find|look|answer|respond|reply';

  // Pattern 1: "open <tool> and <verb> <prompt>"
  // e.g. "open ChatGPT and ask for prime number code"
  const p1 = t.match(new RegExp(
    `^(?:open|launch|go to|use)\\s+(.+?)\\s+and\\s+(?:${actionVerbs})(?:\\s+(?:me|for|a|an|the))?\\s+(.+)$`, 'i'
  ));
  if (p1) {
    const toolKey = AI_TOOL_ALIASES[p1[1].trim().toLowerCase()];
    if (toolKey) return { tool: AI_TOOLS[toolKey], toolKey, prompt: p1[2].trim() };
  }

  // Pattern 2: "ask/tell/use <tool> to/about/for <prompt>"
  // e.g. "ask ChatGPT to solve recursion question"
  const p2 = t.match(/^(?:ask|tell|use|have)\s+(.+?)\s+(?:to|about|for)\s+(.+)$/i);
  if (p2) {
    const toolKey = AI_TOOL_ALIASES[p2[1].trim().toLowerCase()];
    if (toolKey) return { tool: AI_TOOLS[toolKey], toolKey, prompt: p2[2].trim() };
  }

  // Pattern 3: "<tool>: <prompt>" or "<tool>, <prompt>"
  // e.g. "ChatGPT: write login page code"
  const p3 = t.match(/^(.+?)[,:]\s+(.+)$/);
  if (p3) {
    const toolKey = AI_TOOL_ALIASES[p3[1].trim().toLowerCase()];
    if (toolKey && p3[2].length > 3) return { tool: AI_TOOLS[toolKey], toolKey, prompt: p3[2].trim() };
  }

  // Pattern 4: "open <tool> and write/generate/fix <prompt>" (verb at start of prompt)
  // e.g. "open ChatGPT and write Python code for binary search"
  const p4 = t.match(new RegExp(
    `^(?:open|launch)\\s+(.+?)\\s+and\\s+(.+)$`, 'i'
  ));
  if (p4) {
    const toolKey = AI_TOOL_ALIASES[p4[1].trim().toLowerCase()];
    // Only match if second part doesn't look like a simple search (no 'search' verb)
    if (toolKey && !/^(?:search|find|look)\s/i.test(p4[2])) {
      return { tool: AI_TOOLS[toolKey], toolKey, prompt: p4[2].trim() };
    }
  }

  // Pattern 5: "<tool> <verb> <prompt>" — bare tool name as first word
  // e.g. "ChatGPT write me a login component"
  const p5 = t.match(new RegExp(
    `^(${Object.keys(AI_TOOL_ALIASES).filter(k => !k.includes(' ')).join('|')})\\s+(?:${actionVerbs})\\s+(.+)$`, 'i'
  ));
  if (p5) {
    const toolKey = AI_TOOL_ALIASES[p5[1].trim().toLowerCase()];
    if (toolKey) return { tool: AI_TOOLS[toolKey], toolKey, prompt: p5[2].trim() };
  }

  // Pattern 6: ChatGPT catch-all — ANY command mentioning chatgpt/gpt/openai
  // that wasn't matched above still goes to ChatGPT, never to Google search
  const chatgptCatchAll = t.match(/^.*(?:chatgpt|chat gpt|gpt|openai)\s+(?:and\s+)?(.+)$/i);
  if (chatgptCatchAll) {
    const prompt = chatgptCatchAll[1].replace(/^(?:and|to|for|about)\s+/i, '').trim();
    if (prompt.length > 2) {
      return { tool: AI_TOOLS.chatgpt, toolKey: 'chatgpt', prompt };
    }
  }
  // Also catch "open chatgpt" with NO prompt — just open the site
  if (/(?:chatgpt|chat\s*gpt|openai)/i.test(t)) {
    // Extract anything after the tool name as prompt, or empty string
    const afterTool = t.replace(/^.*?(?:chatgpt|chat\s*gpt|openai)\s*/i, '').replace(/^(?:and|to|for|about)\s+/i, '').trim();
    return {
      tool: AI_TOOLS.chatgpt,
      toolKey: 'chatgpt',
      prompt: afterTool || '',
    };
  }

  return null;
}

/**
 * Execute AI orchestrator:
 * - ChatGPT: uses /api/chatgpt-send (open + JXA auto-submit)
 * - Other AI tools: uses /api/open-url with ?q= pre-fill
 * - Always copies prompt to clipboard as backup
 */
async function executeAIOrchestrator(parsed) {
  const { tool, toolKey, prompt } = parsed;

  // ── Empty prompt: just open the tool's homepage ───────────────
  if (!prompt || !prompt.trim()) {
    const baseUrl = toolKey === 'chatgpt' ? 'https://chatgpt.com' : tool.url('');
    const online = await isBackendUp();
    let opened = false;
    if (online) {
      try {
        const r = await fetch(`${BACKEND}/api/open-url`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ url: baseUrl, tool: toolKey, prompt: '' }),
        });
        if ((await r.json()).success) opened = true;
      } catch { /* offline */ }
    }
    if (!opened) window.open(baseUrl, '_blank');
    return ok(`✅ Opening ${tool.name} in your browser.`, { intentType: 'AI_ORCHESTRATE' });
  }

  const short = prompt.length > 80 ? prompt.slice(0, 77) + '…' : prompt;

  // ── ChatGPT: dedicated send endpoint with JXA auto-submit ─────
  // chatgpt.com/?q= fills the textarea but doesn't auto-submit.
  // /api/chatgpt-send opens the page, waits for load, then uses
  // macOS JXA to click the Send button programmatically.
  if (toolKey === 'chatgpt' || toolKey === 'codex') {
    const online = await isBackendUp();
    if (online) {
      try {
        const resp = await fetch(`${BACKEND}/api/chatgpt-send`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ prompt, tool: toolKey }),
        });
        const data = await resp.json();
        // Copy to clipboard as backup
        try { await navigator.clipboard.writeText(prompt); } catch { /* blocked */ }

        if (data.sent) {
          return ok(
            `✅ Opening ChatGPT…\n⌨️ Typing: "${short}"\n📤 Message sent!\n\n💡 Prompt copied to clipboard as backup.`,
            { intentType: 'AI_ORCHESTRATE' }
          );
        }
        // Opened but auto-send didn't confirm
        return ok(
          `✅ ChatGPT opened with your prompt pre-filled.\n📝 "${short}"\n\n⚠️ Auto-send result: ${data.automation || 'unknown'}\n👆 Press Enter in ChatGPT to send if not already sent.\n💡 Prompt copied to clipboard.`,
          { intentType: 'AI_ORCHESTRATE' }
        );
      } catch { /* backend error — fall through to window.open */ }
    }

    // Backend offline: open URL + clipboard fallback
    const url = tool.url(encodeURIComponent(prompt));
    window.open(url, '_blank');
    try { await navigator.clipboard.writeText(prompt); } catch { /* blocked */ }
    return ok(
      `✅ ChatGPT opened with your prompt.\n📝 Prompt: "${short}"\n💡 Copied to clipboard — paste and press Enter.`,
      { intentType: 'AI_ORCHESTRATE' }
    );
  }

  // ── Other AI tools: /api/open-url with ?q= pre-fill ──────────
  const url = tool.url(prompt);
  const online = await isBackendUp();
  let openedViaBackend = false;
  if (online) {
    try {
      const resp = await fetch(`${BACKEND}/api/open-url`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ url, tool: toolKey, prompt }),
      });
      if ((await resp.json()).success) openedViaBackend = true;
    } catch { /* offline */ }
  }
  if (!openedViaBackend) window.open(url, '_blank');
  try { await navigator.clipboard.writeText(prompt); } catch { /* blocked */ }

  const method = openedViaBackend ? 'via system browser' : 'in new tab';
  return ok(
    `✅ Opening ${tool.name} ${method}\n📝 Prompt: "${short}"\n\nPrompt is pre-filled and will auto-submit on load.\n💡 Also copied to clipboard.`,
    { intentType: 'AI_ORCHESTRATE' }
  );
}


// ════════════════════════════════════════════════════════════════
// URL DETECTION — catches any domain.tld pattern
// ════════════════════════════════════════════════════════════════

const DOMAIN_RE = /^(?:https?:\/\/)?(?:www\.)?[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?(?:\.[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?)*\.[a-zA-Z]{2,10}(?:\/[^\s]*)?$/;

function isURL(text) {
  const t = text.trim();
  if (t.startsWith('http://') || t.startsWith('https://')) return true;
  return DOMAIN_RE.test(t);
}

function normalizeURL(text) {
  const t = text.trim();
  if (t.startsWith('http://') || t.startsWith('https://')) return t;
  return 'https://' + t.replace(/^www\./, '');
}

// ════════════════════════════════════════════════════════════════
// MULTI-STEP DETECTION
// "open youtube and search AI news" → [{open: youtube}, {search: ...}]
// ════════════════════════════════════════════════════════════════

function parseMultiStep(text) {
  // "open X and search/find/type Y" or "X open karo aur Y search karo"
  const m = text.match(
    /^(?:open|go to|visit|launch|navigate to)\s+(.+?)\s+(?:and|aur)\s+(?:search|find|look for|look up|type|ask|query|search for)\s+(.+)$/i
  );
  if (m) {
    const targetKey = AI_TOOL_ALIASES[m[1].trim().toLowerCase()];
    if (targetKey) return null;
    return { isMulti: true, target: m[1].trim(), query: m[2].trim() };
  }

  // Hinglish specific: "X open karo aur Y search karo"
  const mHinglish = text.match(
    /^(.+?)\s+(?:open|khol|chalu)\s*(?:karo|do|kar|de)?\s+(?:aur|and)\s+(.+?)\s+(?:search|dhund|find)\s*(?:karo|do|kar|de)?$/i
  );
  if (mHinglish) {
    return { isMulti: true, target: mHinglish[1].trim(), query: mHinglish[2].trim() };
  }

  // "search X on Y"
  const m2 = text.match(
    /^(?:search|find|look for)\s+(.+?)\s+on\s+(.+)$/i
  );
  if (m2) {
    return { isMulti: true, target: m2[2].trim(), query: m2[1].trim() };
  }

  // Hinglish: "Y par X search karo"
  const m2Hinglish = text.match(
    /^(.+?)\s+(?:pe|par|me|mein)\s+(.+?)\s+(?:search|dhund|find)\s*(?:karo|do|kar|de)?$/i
  );
  if (m2Hinglish) {
    return { isMulti: true, target: m2Hinglish[1].trim(), query: m2Hinglish[2].trim() };
  }

  return null;
}

// Get site-specific search URL for known platforms
function buildSiteSearchURL(site, query) {
  const q = encodeURIComponent(query);
  const s = site.toLowerCase().replace(/^www\./, '').split('/')[0];

  const siteMap = {
    'youtube.com': `https://www.youtube.com/results?search_query=${q}`,
    'youtube':     `https://www.youtube.com/results?search_query=${q}`,
    'google.com':  `https://www.google.com/search?q=${q}`,
    'google':      `https://www.google.com/search?q=${q}`,
    'reddit.com':  `https://www.reddit.com/search/?q=${q}`,
    'reddit':      `https://www.reddit.com/search/?q=${q}`,
    'amazon.com':  `https://www.amazon.com/s?k=${q}`,
    'amazon':      `https://www.amazon.com/s?k=${q}`,
    'github.com':  `https://github.com/search?q=${q}`,
    'github':      `https://github.com/search?q=${q}`,
    'x.com':       `https://x.com/search?q=${q}`,
    'twitter.com': `https://x.com/search?q=${q}`,
    'twitter':     `https://x.com/search?q=${q}`,
    'stackoverflow.com': `https://stackoverflow.com/search?q=${q}`,
    'npmjs.com':   `https://www.npmjs.com/search?q=${q}`,
    'npm':         `https://www.npmjs.com/search?q=${q}`,
    'bing.com':    `https://www.bing.com/search?q=${q}`,
    'duckduckgo.com': `https://duckduckgo.com/?q=${q}`,
    'flipkart.com':`https://www.flipkart.com/search?q=${q}`,
    'ebay.com':    `https://www.ebay.com/sch/i.html?_nkw=${q}`,
    'wikipedia.org':`https://en.wikipedia.org/w/index.php?search=${q}`,
  };

  if (siteMap[s]) return siteMap[s];
  // Fallback: Google site: search
  return `https://www.google.com/search?q=${q}+site:${s}`;
}


// ════════════════════════════════════════════════════════════════
// BACKEND COMMUNICATION
// ════════════════════════════════════════════════════════════════

async function isBackendUp() {
  try {
    const res = await fetch(`${BACKEND}/health`, { signal: AbortSignal.timeout(1800) });
    return res.ok;
  } catch {
    return false;
  }
}

async function callLaunchApp(appKey) {
  try {
    const res = await fetch(`${BACKEND}/api/launch-app`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ app: appKey }),
      signal: AbortSignal.timeout(8000),
    });
    if (res.ok) return await res.json();
    const err = await res.json().catch(() => ({}));
    return { success: false, message: err.detail || `Backend error ${res.status}` };
  } catch (e) {
    return { success: false, message: `Connection error: ${e.message}` };
  }
}

async function callAgent(command) {
  try {
    const res = await fetch(`${BACKEND}/api/agent`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ command }),
      signal: AbortSignal.timeout(12000),
    });
    if (res.ok) return await res.json();
    return null;
  } catch {
    return null;
  }
}


// ════════════════════════════════════════════════════════════════
// INTENT EXECUTORS
// ════════════════════════════════════════════════════════════════

function ok(text, extra = {})   { return { isAction: true, success: true,  text, ...extra }; }
function fail(text, extra = {}) { return { isAction: true, success: false, text, ...extra }; }

async function executeOpenURL(url, label) {
  window.open(url, '_blank');
  return ok(`Opening ${label || url} in your browser.`, { intentType: 'URL_OPEN' });
}

async function executeAppLaunch(rawKey, appName) {
  // Check if it's actually a website first
  if (isURL(rawKey)) {
    return executeOpenURL(normalizeURL(rawKey), rawKey);
  }

  const online = await isBackendUp();
  if (!online) {
    return fail(
      `Couldn't launch "${appName || rawKey}" right now. Make sure the backend server is running and try again.`,
      { intentType: 'APP_LAUNCH' }
    );
  }

  const res = await callLaunchApp(rawKey);
  if (res.success) {
    return ok(res.message || `Launched ${res.app || appName}.`, { intentType: 'APP_LAUNCH' });
  }
  return fail(res.message || `Couldn't launch ${appName || rawKey}.`, { intentType: 'APP_LAUNCH' });
}

async function executeSearch(engine, query) {
  const builder = SEARCH_ENGINES[engine] || SEARCH_ENGINES.google;
  window.open(builder(query), '_blank');
  const label = engine.charAt(0).toUpperCase() + engine.slice(1);
  return ok(`Searching ${label} for "${query}". Opening results now.`, { intentType: 'SEARCH_QUERY' });
}

async function executeMultiStep(target, query) {
  const targetLower = target.toLowerCase().trim();

  // ── Browser-as-target: "open Chrome and search X" ─────────────
  // Chrome/Safari/Firefox/etc. are browsers — interpret as Google search
  const BROWSER_NAMES = new Set(['chrome','google chrome','safari','firefox','brave','arc','edge','opera','microsoft edge','brave browser']);
  if (BROWSER_NAMES.has(targetLower)) {
    const searchURL = SEARCH_ENGINES.google(query);
    window.open(searchURL, '_blank');
    return ok(`Searching Google for "${query}" — opening now.`, { intentType: 'MULTI_STEP' });
  }

  // ── URL target ────────────────────────────────────────────────
  if (isURL(target)) {
    const searchURL = buildSiteSearchURL(target, query);
    window.open(searchURL, '_blank');
    return ok(`Searching "${query}" on ${target}.`, { intentType: 'MULTI_STEP' });
  }

  // ── Known site by name ────────────────────────────────────────
  const siteResolved = resolveWebsite(targetLower);
  if (siteResolved) {
    // Extract domain for search URL
    const domain = siteResolved.url.replace(/^https?:\/\/(www\.)?/, '').split('/')[0];
    const searchURL = buildSiteSearchURL(domain, query);
    window.open(searchURL, '_blank');
    return ok(`Searching "${query}" on ${target}.`, { intentType: 'MULTI_STEP' });
  }

  // ── Backend agent for unknown cases ──────────────────────────
  const online = await isBackendUp();
  if (online) {
    const agentResult = await callAgent(`open ${target} and search ${query}`);
    if (agentResult) {
      for (const step of agentResult.steps || []) {
        if (step.url) window.open(step.url, '_blank');
      }
      if (agentResult.success) {
        return ok(agentResult.message || `Task complete.`, { intentType: 'MULTI_STEP' });
      }
    }
  }

  // ── Smart fallback: search Google ────────────────────────────
  window.open(SEARCH_ENGINES.google(query), '_blank');
  return ok(`Opened a Google search for "${query}".`, { intentType: 'MULTI_STEP' });
}


// ════════════════════════════════════════════════════════════════
// CLASSIFICATION RULES
// Checked in order — first match wins
// ════════════════════════════════════════════════════════════════

const RULES = [

  // ── 0. AI Tool Orchestrator: "open ChatGPT and ask X" ────────
  //    Highest priority — checked before generic multi-step
  {
    test: (t) => !!parseAIOrchestrator(t),
    async exec(t) {
      return executeAIOrchestrator(parseAIOrchestrator(t));
    }
  },

  // ── 1. Multi-step: "open X and search Y" ─────────────────────
  {
    test: (t) => parseMultiStep(t),
    async exec(t) {
      const parsed = parseMultiStep(t);
      return executeMultiStep(parsed.target, parsed.query);
    }
  },

  // ── 2. Explicit search with engine: "search youtube for X" ────
  {
    test: (t) => t.match(/^(?:search|find|look up|lookup)\s+(\w+)\s+for\s+(.+)/i),
    exec(t) {
      const m = t.match(/^(?:search|find|look up|lookup)\s+(\w+)\s+for\s+(.+)/i);
      const engine = m[1].toLowerCase();
      const query  = m[2].trim();
      if (SEARCH_ENGINES[engine]) return executeSearch(engine, query);
      return executeSearch('google', `${engine} ${query}`);
    }
  },

  // ── 3. Explicit search (no engine): "search AI news" or "AI news search karo" ─────────
  {
    test: (t) => t.match(/^(?:search|find|look up|lookup|look for)\s+(?:for\s+)?(.+)/i) || t.match(/^(.+?)\s+(?:search|dhund|find)\s*(?:karo|do|kar|de)?$/i),
    exec(t) {
      const m = t.match(/^(?:search|find|look up|lookup|look for)\s+(?:for\s+)?(.+)/i);
      if (m) return executeSearch('google', m[1].trim());
      
      const mHinglish = t.match(/^(.+?)\s+(?:search|dhund|find)\s*(?:karo|do|kar|de)?$/i);
      return executeSearch('google', mHinglish[1].trim());
    }
  },

  // ── 4. Engine-as-verb: "google weather", "youtube lo-fi" ─────
  {
    test: (t) => t.match(/^(google|bing|youtube|reddit|npm|github|duckduckgo|ddg)\s+(.+)/i),
    exec(t) {
      const m = t.match(/^(google|bing|youtube|reddit|npm|github|duckduckgo|ddg)\s+(.+)/i);
      return executeSearch(m[1].toLowerCase(), m[2].trim());
    }
  },

  // ── 5. Open/launch/go-to commands (English & Hinglish) ────────────────────────────
  {
    test: (t) => t.match(/^(?:open|launch|go to|visit|navigate to|show|show me|take me to|start|run)\s+(.+)/i) || t.match(/^(.+?)\s+(?:open|khol|chalu|start)\s*(?:karo|do|kar|de)?$/i),
    async exec(t) {
      const m = t.match(/^(?:open|launch|go to|visit|navigate to|show|show me|take me to|start|run)\s+(.+)/i);
      const mHinglish = t.match(/^(.+?)\s+(?:open|khol|chalu|start)\s*(?:karo|do|kar|de)?$/i);
      
      const raw = m ? m[1].trim() : mHinglish[1].trim();
      const rawLower = raw.toLowerCase();

      // Apply voice mis-hearing corrections first
      const corrected = SPOKEN_CORRECTIONS[rawLower] || rawLower;

      // 1. Explicit URL / domain?
      if (isURL(raw)) return executeOpenURL(normalizeURL(raw), raw);

      // 2. Known website by brand name? (registry — instant, no network)
      const site = resolveWebsite(corrected);
      if (site) return executeOpenURL(site.url, raw);

      // 3. Known desktop app alias?
      if (APP_ALIASES[corrected] || APP_ALIASES[rawLower]) {
        const key = APP_ALIASES[corrected] ? corrected : rawLower;
        return executeAppLaunch(key, APP_ALIASES[key]);
      }

      // 4. Multi-word app alias?
      for (const [key, val] of Object.entries(APP_ALIASES)) {
        if (corrected === key || rawLower === key) return executeAppLaunch(key, val);
      }

      // 5. Probe .com / .in / .co automatically (async, ~2s timeout)
      //    Works for any brand not in registry: dribbble, canva, etc.
      const probed = await probeURL(corrected);
      if (probed) {
        window.open(probed.url, '_blank');
        return ok(`Opening ${raw} — found at ${probed.url}.`, { intentType: 'URL_OPEN' });
      }

      // 6. Try backend dynamic app discovery
      const appResult = await executeAppLaunch(rawLower, raw);
      if (appResult.success) return appResult;

      // 7. Final fallback — Google search (never fails silently)
      window.open(SEARCH_ENGINES.google(raw), '_blank');
      return ok(`I searched Google for "${raw}" since I couldn't find a direct match.`, { intentType: 'SEARCH_QUERY' });
    }
  },

  // ── 6. Bare brand name (no verb): "netflix", "chatgpt", "dribbble" ─
  {
    test: (t) => {
      const k = (SPOKEN_CORRECTIONS[t.trim().toLowerCase()] || t.trim().toLowerCase());
      return !!resolveWebsite(k);
    },
    async exec(t) {
      const rawLower = t.trim().toLowerCase();
      const corrected = SPOKEN_CORRECTIONS[rawLower] || rawLower;
      const site = resolveWebsite(corrected);
      if (site) return executeOpenURL(site.url, t.trim());

      // Try probing even for bare names not in registry
      const probed = await probeURL(corrected);
      if (probed) {
        window.open(probed.url, '_blank');
        return ok(`Opening ${t.trim()} at ${probed.url}.`, { intentType: 'URL_OPEN' });
      }
      return { isAction: false };
    }
  },

  // ── 7. Bare domain typed directly: "amazon.com", "x.com" ─────
  {
    test: (t) => isURL(t.trim()),
    exec(t) {
      return executeOpenURL(normalizeURL(t.trim()), t.trim());
    }
  },

];


// ════════════════════════════════════════════════════════════════
// MAIN EXPORT
// ════════════════════════════════════════════════════════════════

/**
 * Classify and execute any user command.
 *
 * Returns { isAction: true, success, text, intentType } if action detected,
 * or      { isAction: false } for genuine conversation.
 *
 * CRITICAL: Any sentence that starts with an action verb (open, search, ask, use...)
 * will ALWAYS return isAction: true — it never falls through to the chatbot.
 */
export async function executeAction(text) {
  const t = text.trim();
  if (!t) return { isAction: false };

  // Try all rules
  for (const rule of RULES) {
    if (rule.test(t)) {
      return await rule.exec(t);
    }
  }

  // ── SAFETY NET ────────────────────────────────────────────────
  // If the input looks like a command but no rule caught it,
  // ALWAYS act on it — never return { isAction: false } for commands.
  // NOTE: 'ask', 'use', 'tell' are NOT here — they are handled by Rule 0
  //       (parseAIOrchestrator p2) and should never reach this point.
  const ACTION_VERB_RE = /^(open|launch|go to|visit|navigate to|show|start|run|search|find|look up|load|pull up|bring up)\s+\S+/i;
  if (ACTION_VERB_RE.test(t)) {
    const query = t.replace(/^(open|launch|go to|visit|navigate to|show|start|run|search|find|look up|load|pull up|bring up)\s+/i, '').trim();

    // Try resolving as a website
    const site = resolveWebsite(query);
    if (site) {
      window.open(site.url, '_blank');
      return ok(`Opening ${query}.`, { intentType: 'URL_OPEN' });
    }

    // Try probing as a URL (single word, no spaces)
    if (query.length > 2 && !query.includes(' ')) {
      const probed = await probeURL(query);
      if (probed) {
        window.open(probed.url, '_blank');
        return ok(`Opening ${query}.`, { intentType: 'URL_OPEN' });
      }
    }

    // Default: Google search
    window.open(SEARCH_ENGINES.google(query), '_blank');
    return ok(`I searched Google for "${query}" — opening results now.`, { intentType: 'SEARCH_QUERY' });
  }

  // Pure conversation — let chatbot handle it
  return { isAction: false };
}
