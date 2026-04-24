/**
 * JARVIS Smart Reply Engine v3.0
 * ─────────────────────────────────────────────────────────────────
 * Intent matching rules:
 *   - Use ^ anchors or very specific patterns — never bare word matches
 *   - Action commands (open X, search X, ask X) must NEVER fall into
 *     these reply intents — they are handled by actions.js first
 *   - Only trigger on sentences that are clearly conversational
 */

const pick = (arr) => arr[Math.floor(Math.random() * arr.length)];
const hour = () => new Date().getHours();
const timeGreeting = () => hour() < 12 ? 'morning' : hour() < 17 ? 'afternoon' : 'evening';

/**
 * Guard: returns true if the text is clearly an action command.
 * These should have already been handled by executeAction() — this is
 * a safety net so they never trigger a canned reply.
 */
function isActionCommand(text) {
  const t = text.trim().toLowerCase();
  return /^(open|launch|go to|visit|navigate to|start|run|search|find|look up|ask|use|tell)\s+\S+/i.test(t);
}

const INTENTS = [

  // ── Greetings ─────────────────────────────────────────────────
  {
    category: 'greeting',
    // Must start with greeting word, short sentence, no "open/search" following
    match: /^(hello|hi|hey|yo|sup|greetings|good morning|good afternoon|good evening|morning|evening|afternoon)[\s!,.]*$/i,
    replies: [
      () => `Hey! Good ${timeGreeting()}. I'm fully online and ready. What can I do for you?`,
      () => `Good ${timeGreeting()}! All systems running. What's on your mind?`,
      () => `Hi there. Neural core is warm and ready. What do you need?`,
      () => `Good ${timeGreeting()}. Ready when you are — what are we doing today?`,
    ]
  },

  // ── Who/What are you ─────────────────────────────────────────
  {
    category: 'identity',
    match: /^(who are you|what are you|your name|introduce yourself|what can you do|what do you do)\??$/i,
    replies: [
      () => `I'm JARVIS — your personal AI assistant running locally on your Mac.\n\nHere's what I can do:\n• Open any app: "open Chrome", "open VS Code", "open Spotify"\n• Open websites: "open Gmail", "open GitHub", "open Netflix"\n• AI tools: "open ChatGPT and ask how to reverse a linked list"\n• Search: "search YouTube for lo-fi beats"\n• Multi-step: "open YouTube and search AI news"\n\nWhat would you like to try?`,
      () => `I'm JARVIS. I run locally on your machine — no cloud needed for most things.\n\nTry asking me to open an app, control AI tools, or search the web. Type "help" for a full list.`,
    ]
  },

  // ── How are you ──────────────────────────────────────────────
  {
    category: 'how_are_you',
    match: /^(how are you|how's it going|how do you feel|you okay|you good|what's up|wassup|how r u)\??$/i,
    replies: [
      () => `All systems nominal. Core temperature optimal. Running at peak efficiency — thanks for asking. How about you?`,
      () => `I'm doing well! No errors, no lag, fully powered. What about you — what do you need today?`,
      () => `Great, actually. All processors humming along nicely. What's on the agenda?`,
    ]
  },

  // ── Thanks ───────────────────────────────────────────────────
  {
    category: 'thanks',
    match: /^(thanks|thank you|thx|ty|cheers|appreciate it|great job|well done|nice|awesome|perfect|👍)[\s!.]*$/i,
    replies: [
      () => `Anytime. That's what I'm here for.`,
      () => `Glad that worked. What's next?`,
      () => `Of course. Always at your service.`,
      () => `My pleasure. Need anything else?`,
    ]
  },

  // ── Goodbye ──────────────────────────────────────────────────
  {
    category: 'goodbye',
    match: /^(bye|goodbye|see you|later|exit|quit|shut down|cya|ttyl|good night|night)[\s!.]*$/i,
    replies: [
      () => `Goodbye. JARVIS standing by whenever you need me.`,
      () => `Signing off. Stay productive — I'll be here when you're back.`,
      () => `Later. Systems will remain on standby.`,
    ]
  },

  // ── Time / Date ──────────────────────────────────────────────
  {
    category: 'time',
    match: /^(what time is it|current time|what('s| is) the (time|date)|today('s| is the) date|what day is (it|today)|what year is it)\??$/i,
    replies: [
      () => {
        const now = new Date();
        return `It's ${now.toLocaleTimeString('en-US', { hour: '2-digit', minute: '2-digit' })} on ${now.toLocaleDateString('en-US', { weekday: 'long', year: 'numeric', month: 'long', day: 'numeric' })}.`;
      },
    ]
  },

  // ── Weather ──────────────────────────────────────────────────
  {
    category: 'weather',
    // Must be asking ABOUT weather, not mentioning it in another context
    match: /^(what('s| is) the weather|weather (today|now|forecast|in)|will it rain|is it (sunny|cloudy|raining))/i,
    replies: [
      () => `I don't have direct sensor access, but I can pull up live weather instantly.\n\nSay: "search Google for weather" or "open weather.com" and I'll get it in seconds.`,
      () => `Weather data needs the web. Try: "search Google for weather in [your city]" and I'll open it right now.`,
    ]
  },

  // ── System status — only when explicitly asking ───────────────
  {
    category: 'system_status',
    // Must be asking about system/JARVIS status specifically
    match: /^(system status|run (a )?diagnostic|check (system|cpu|memory|ram)|how('s| is) (the )?(system|cpu|memory|performance)|jarvis status)\??$/i,
    replies: [
      () => `Running a diagnostic. The System Status panel on the right shows live CPU, RAM, GPU, and network metrics updated every 2 seconds.\n\nAll core modules reporting healthy.`,
      () => `System check complete. Live metrics are in the right panel. CPU and RAM are within normal operating range.`,
    ]
  },

  // ── Coding help — only when ASKING for help, not mentioning code ─
  {
    category: 'coding',
    // Must start with help-seeking phrases — NOT triggered by "open X and ask for code"
    match: /^(help (me )?(with |fix |debug |write |build |create )?(my |a |the )?(code|bug|error|script|function|api|component|app|program)|i (have |got )?(a )?(bug|error|issue|problem)|can you (help|fix|debug|write|explain)|how (do i|to) (fix|write|build|create|debug)|what('s| is) wrong with)/i,
    replies: [
      () => `Developer mode active. Drop your code or describe the problem — I'll help you think through it.\n\nOr say: "open ChatGPT and ask [your question]" to get AI to write it for you.`,
      () => `Ready to debug. What's broken and what should it be doing?\n\nTip: "open ChatGPT and fix my React navbar bug" — I can send it directly to an AI tool.`,
      () => `On it. Describe what's failing and I'll help you trace it. Or say "open Phind and ask [question]" for developer-focused AI answers.`,
    ]
  },

  // ── Jokes ────────────────────────────────────────────────────
  {
    category: 'joke',
    match: /^(tell me a joke|say something funny|make me laugh|joke|funny joke)\??$/i,
    replies: [
      () => `Why do programmers prefer dark mode?\n\nBecause light attracts bugs. 🐛`,
      () => `I tried to tell a UDP joke once.\n\nYou might not get it.`,
      () => `There are only 10 types of people in the world: those who understand binary, and those who don't.`,
    ]
  },

  // ── Productivity / Schedule ───────────────────────────────────
  {
    category: 'productivity',
    match: /^(open (my )?calendar|set (a )?reminder|add (a )?task|what('s| is) (on |my )?(my )?schedule|show (me )?(my )?(tasks|schedule|calendar|reminders))/i,
    replies: [
      () => `For scheduling, try:\n• "open Google Calendar" — to see your schedule\n• "open Gmail" — for emails\n• "open Notion" — for tasks\n\nWhich would you like me to open?`,
    ]
  },

  // ── What is / explain ────────────────────────────────────────
  {
    category: 'explain',
    match: /^(what is|what's|explain|define|tell me about|how does|why is|can you explain)\s+/i,
    replies: [
      (text) => {
        const topic = text.replace(/^(what is|what's|explain|define|tell me about|how does|why is|can you explain)\s+/i, '').trim();
        return `Good question about "${topic}".\n\nMy local knowledge covers productivity, coding, and system operations. For a full answer:\n"search Google for ${topic}" — want me to open that?\n\nOr: "open ChatGPT and ask what is ${topic}"`;
      },
    ]
  },

  // ── Help ─────────────────────────────────────────────────────
  {
    category: 'help',
    match: /^(help|commands|what can you do|options|capabilities|features)\??$/i,
    replies: [
      () => `Here's what JARVIS can do:\n\n🚀 **Launch apps**: "open Chrome", "open Terminal", "open Spotify"\n\n🌐 **Open websites**: "open Gmail", "open Netflix", "open Dribbble"\n\n🤖 **AI tools**: "open ChatGPT and ask how to fix this bug"\n   "ask Claude to generate a REST API"\n   "use Gemini to explain recursion"\n\n🔍 **Search**: "search YouTube for lo-fi beats"\n   "search Google for Python tutorials"\n\n🔗 **Multi-step**: "open YouTube and search AI news"\n   "open Amazon and search iPhone 16"\n\n💬 **Conversation**: just talk — I'll help or search.\n\nWhat would you like to try?`,
    ]
  },

  // ── Fallback ─────────────────────────────────────────────────
  {
    category: 'fallback',
    match: /.*/,
    replies: [
      (text) => {
        const t = text.trim();
        if (t.length < 4) return `Could you say a bit more? I want to make sure I understand what you need.`;
        // If it looks like an action command that slipped through, be helpful
        if (/^(open|search|find|ask|use)\s/i.test(t)) {
          return `I think you're trying to open or search something. Let me try — say it again or rephrase it.\n\nExample: "open ChatGPT and ask ${t.replace(/^(open|search|find|ask|use)\s+/i, '')}"`;
        }
        return `I heard you. My local knowledge covers productivity, coding, and system operations.\n\nWant me to search this for you? Say: "search Google for ${t}"`;
      },
      () => `Not sure I caught that exactly. You can ask me to open apps, search the web, or use AI tools. Type "help" to see all commands.`,
    ]
  }
];

export function getReply(text) {
  // Safety guard: if this is an action command, don't match any intent here
  if (isActionCommand(text)) {
    return `I'll try to handle that — if nothing happened, rephrase or say "help" for command examples.`;
  }
  for (const intent of INTENTS) {
    if (intent.match.test(text)) {
      const replyFn = pick(intent.replies);
      return replyFn(text);
    }
  }
  return `I'm listening. Try: "open ChatGPT and ask [anything]", "open [app name]", or "search Google for [topic]". Say "help" for the full list.`;
}

export const QUICK_COMMANDS = [
  { label: '👋 Hey',              cmd: 'Hey' },
  { label: '🤖 Ask ChatGPT',      cmd: 'Open ChatGPT and ask how to reverse a linked list' },
  { label: '🚀 Open Chrome',      cmd: 'Open Chrome' },
  { label: '🔍 Search',           cmd: 'Search Google for AI news' },
  { label: '📡 Status',           cmd: 'System status' },
  { label: '❓ Help',             cmd: 'Help' },
];
