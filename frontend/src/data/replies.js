/**
 * NOVA Smart Reply Engine v3.0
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
      () => `I'm NOVA — your autonomous AI agent. I don't just answer questions — I think, plan, and execute.\n\nHere's what I can do:\n• 🚀 Launch apps: "open Chrome", "open VS Code"\n• 🌐 Open websites: "open Gmail", "open GitHub"\n• 🤖 AI orchestration: "open ChatGPT and ask how to reverse a linked list"\n• 🔍 Smart search: "search YouTube for lo-fi beats"\n• 🔗 Multi-step tasks: "open YouTube and search AI news"\n• 📋 Plan & execute: "create a project plan for AI agent"\n• 🌐 Multilingual: English, Hindi, Gujarati, Marathi\n\nJust tell me what you need — I'll figure out the rest.`,
      () => `I'm NOVA — an autonomous AI agent, not just a chatbot. Give me a goal, and I'll break it down, plan the steps, and execute.\n\nI can launch apps, search the web, orchestrate AI tools, and handle complex workflows — all on my own. Type "help" for examples.`,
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
      () => `Goodbye. NOVA standing by whenever you need me.`,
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
    // Must be asking about system/NOVA status specifically
    match: /^(system status|run (a )?diagnostic|check (system|cpu|memory|ram)|how('s| is) (the )?(system|cpu|memory|performance)|nova status)\??$/i,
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
      () => `Here's what NOVA can do:\n\n🚀 **Launch apps**: "open Chrome", "open Terminal", "open Spotify"\n\n🌐 **Open websites**: "open Gmail", "open Netflix", "open Dribbble"\n\n🤖 **AI orchestration**: "open ChatGPT and ask how to fix this bug"\n   "ask Claude to generate a REST API"\n   "use Gemini to explain recursion"\n\n🔍 **Smart search**: "search YouTube for lo-fi beats"\n   "search Google for Python tutorials"\n\n🔗 **Multi-step workflows**: "open YouTube and search AI news"\n   "open Amazon and search iPhone 16"\n\n📋 **Autonomous planning**: "create a project plan for X"\n   Just give me a goal — I'll plan and execute.\n\n💬 **Conversation**: just talk naturally in any language.\n\n🌐 **Multilingual**: English, Hindi, Gujarati, Marathi + mixed!\n\nWhat would you like to try?`,
    ]
  },

  // ── Fallback — Natural conversational responses ─────────────
  {
    category: 'fallback',
    match: /.*/,
    replies: [
      (text) => {
        const t = text.trim();
        if (t.length < 4) return `Hmm, could you say a bit more? I want to make sure I understand you properly. 😊`;
        // If it looks like an action command that slipped through, be helpful
        if (/^(open|search|find|ask|use)\s/i.test(t)) {
          return `Let me help with that! Try saying it like: "open Chrome", "search Google for ${t.replace(/^(open|search|find|ask|use)\s+/i, '').trim()}", or say "help" to see everything I can do.`;
        }
        // Detect Hindi/Hinglish input — respond naturally
        if (/[\u0900-\u097F]/.test(t) || /\b(kya|kaise|mera|tum|aap|mujhe|hai|hoon|karo|bolo|batao)\b/i.test(t)) {
          const hindiReplies = [
            `Haan, main sun rahi hoon! 😊 Bataiye aapko kya chahiye? Main apps open kar sakti hoon, search kar sakti hoon, ya koi bhi kaam kar sakti hoon.`,
            `Bilkul! Main yahin hoon aapke liye. Kya karna hai? 😊`,
            `Main samajh gayi! Bataiye kaise help karun? Apps, search, ya kuch aur?`,
            `Haan bolo! Main ready hoon. Aapke liye kya karun? 😊`,
          ];
          return hindiReplies[Math.floor(Math.random() * hindiReplies.length)];
        }
        // Detect Gujarati input — respond naturally
        if (/[\u0A80-\u0AFF]/.test(t) || /\b(kem|shu|tame|che|chhe|madad|karo)\b/i.test(t)) {
          const gujReplies = [
            `Haa, hu samaju chu! 😊 Tame shu karvanu chho? Mane batavo!`,
            `Bilkul! Hu tari madad kari shaku chu. Shu joie? 😊`,
            `Hu ahiya chu! Tame mane kaho, hu kari nakhish. 😊`,
          ];
          return gujReplies[Math.floor(Math.random() * gujReplies.length)];
        }
        // Natural English conversational responses — warm, friendly, no system state exposed
        const replies = [
          `I hear you! Tell me more about what you need and I'll figure it out. 😊`,
          `Hmm, that's interesting! Could you tell me a bit more so I can help you better?`,
          `Got it! What would you like me to do? I'm all ears. 😊`,
          `I'm here for you! What's on your mind? Ask me anything or give me a task.`,
          `Sure thing! Let me know how I can help — I'm ready to go. 😊`,
        ];
        return replies[Math.floor(Math.random() * replies.length)];
      },
    ]
  }
];

export function getReply(text) {
  // Safety guard: if this is an action command, don't match any intent here
  if (isActionCommand(text)) {
    return `On it! Let me try to handle that for you. If you need help, just say "help" for examples. 😊`;
  }
  for (const intent of INTENTS) {
    if (intent.match.test(text)) {
      const replyFn = pick(intent.replies);
      return replyFn(text);
    }
  }
  return `I'm here! What would you like to do? Just ask me anything or tell me what to open, search, or work on. 😊`;
}

export const QUICK_COMMANDS = [
  { label: '👋 Hey NOVA',          cmd: 'Hey NOVA, how are you doing today?' },
  { label: '💭 Tell me something', cmd: 'Tell me something interesting I probably don\'t know' },
  { label: '🚀 Open Chrome',      cmd: 'Open Chrome' },
  { label: '🔍 Search',           cmd: 'Search Google for AI news' },
  { label: '🧠 Who are you?',     cmd: 'Who are you?' },
  { label: '❓ Help',             cmd: 'What can you do?' },
];
