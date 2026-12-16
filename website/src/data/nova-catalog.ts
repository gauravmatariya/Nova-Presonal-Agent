export interface FeatureItem {
  id: string;
  title: string;
  tag: string;
  status: "available" | "preview";
  summary: string;
  highlights: string[];
  accent: "cyan" | "emerald" | "purple" | "amber";
}

export interface AgentEntry {
  id: string;
  name: string;
  domain: string;
  role: string;
}

export interface HowItWorksStep {
  badge: string;
  trigger: string;
  title: string;
  description: string;
  detail: string;
}

export interface FaqEntry {
  category: "Installation" | "Voice & Wake" | "Privacy & Security" | "Troubleshooting";
  question: string;
  answer: string;
}

export const CORE_FEATURES: FeatureItem[] = [
  {
    id: "voice-wake",
    title: "Voice Assistant & “Hey Nova” Wake Layer",
    tag: "Offline Wake + Live Audio",
    status: "available",
    accent: "emerald",
    summary:
      "Always-ready local wake detection powered by an embedded offline Vosk English voice model and a depth-layered canvas wake overlay that surfaces without stealing focus.",
    highlights: [
      "Bundled offline Vosk model for local wake & speech readiness",
      "Compact bottom-anchored orb overlay with live equalizer & silence progress bar",
      "Two-click wake activation and single-instance shutdown cleanup",
    ],
  },
  {
    id: "live-hinglish",
    title: "Live Mode & Natural Hinglish",
    tag: "Bilingual Conversational NLU",
    status: "available",
    accent: "cyan",
    summary:
      "Speak naturally across English and Hinglish in continuous Live turns — ask “Sources dikhao”, “Google kholo”, or “Goa photo dhoondo” without rigid command phrasing.",
    highlights: [
      "Continuous Live turn handling with clear transcript refill captions",
      "Context-aware follow-ups such as “doosri wali dikhao” or “doosri wali kholo”",
      "High-quality Hinglish transcription unlocks when optional cloud speech providers are configured",
    ],
  },
  {
    id: "multi-agent",
    title: "Master Orchestrator & 17-Agent Registry",
    tag: "Structured Specialist Handoffs",
    status: "available",
    accent: "purple",
    summary:
      "Nova Master decomposes complex requests into typed Assignment Packets and routes work across specialized domain agents with isolated databases and verification checks.",
    highlights: [
      "17 registered specialist entries spanning OS, Research, Code, Data, QA & Security",
      "Atomic concurrency limits, retry policies, and Task Verification sanity checks",
      "Isolated per-worker SQLite stores prevent cross-domain state corruption",
    ],
  },
  {
    id: "personal-memory",
    title: "Personal Memory & Local Visual Search",
    tag: "SQLite + CLIP ONNX + OCR",
    status: "available",
    accent: "cyan",
    summary:
      "Per-profile conversation history, procedural memory, and private local folder indexing using CPU ONNX CLIP embeddings and native Windows OCR.",
    highlights: [
      "Local photo discovery via CLIP ViT-B/32 ONNX embeddings (no cloud upload)",
      "Folder allowlist managed locally in %LOCALAPPDATA%\\Nova\\search-folders.txt",
      "Instant chat search, pinning, renaming, archiving, and restoration",
    ],
  },
  {
    id: "desktop-automation",
    title: "Permission-Gated Desktop Automation",
    tag: "Explicit Hardware & OS Toggles",
    status: "available",
    accent: "emerald",
    summary:
      "Automate apps, files, browsers, and on-screen tasks strictly when you enable Files, Screen access, and Desktop control together — otherwise Nova remains safely in chat-only mode.",
    highlights: [
      "Granular 7-switch Device Access gate during first-run onboarding",
      "Persistent Minimize, Maximize/Restore, and full-shutdown Close window controls",
      "Always-visible Ctrl+Shift+N global window toggle",
    ],
  },
  {
    id: "background-research",
    title: "Background Research & Reader Card",
    tag: "Citations + Local Search Backends",
    status: "available",
    accent: "purple",
    summary:
      "Ask factual or technical questions while working; Nova synthesizes answers silently and expands the wake surface into a readable source-cited Research Reader.",
    highlights: [
      "Works out of the box with DuckDuckGo/Bing fallbacks — no paid API required",
      "Optional local SearXNG loopback instance or backend-only Brave Search key",
      "One-click Copy link controls on every publisher reference",
    ],
  },
  {
    id: "privacy-local",
    title: "Local-First Profiles & Secure Storage",
    tag: "Zero Preconfigured Keys",
    status: "available",
    accent: "cyan",
    summary:
      "Every Nova installation starts clean with zero bundled API keys or hidden owners. Profiles live separately under %APPDATA%\\NovaAccounts\\profiles.",
    highlights: [
      "Windows protection for saved sessions and device signing keys",
      "One-time recovery codes generated locally during sign-up and password reset",
      "Owner-only admin dashboard hidden from standard users and startup flows",
    ],
  },
  {
    id: "upcoming-cloud",
    title: "Cloud Sync, Hosted Auth & Code Signing",
    tag: "Preview / Upcoming Roadmap",
    status: "preview",
    accent: "amber",
    summary:
      "Multi-device cloud sync, hosted email/SMS verification, Google OAuth, MongoDB profile sync, and Authenticode code signing are actively planned and honestly NOT shipped in 1.0.0.",
    highlights: [
      "Authenticode EV/OV certificate signing for zero-SmartScreen installs (Upcoming)",
      "Opt-in encrypted profile & chat sync via hosted Supabase/MongoDB backend (Preview)",
      "Signed update metadata and automatic installation on exit",
    ],
  },
];

export const SPECIALIST_AGENTS: AgentEntry[] = [
  { id: "os_system_agent", name: "OS System Specialist", domain: "Windows & Files", role: "System commands, directories, processes, ports, and diagnostics" },
  { id: "research_agent", name: "Deep Web & Literature Research", domain: "Research", role: "Multi-source web synthesis, academic lookup, and source citations" },
  { id: "prompt_creator_agent", name: "Prompt Creator Specialist", domain: "Orchestration", role: "Transforms raw user goals into structured specialist instruction packets" },
  { id: "file_document_agent", name: "File & Document Specialist", domain: "Documents", role: "Reads, organizes, parses, and transforms local workspace documents" },
  { id: "web_browsing_agent", name: "Web & Browsing Specialist", domain: "Browser", role: "Session-aware web navigation and page extraction" },
  { id: "developer_agent", name: "Developer / Code Agent", domain: "Engineering", role: "Code generation, refactoring, debugging, and patch execution" },
  { id: "database_agent", name: "Database Engineering Agent", domain: "SQL & Schemas", role: "SQLite/database inspection, migrations, and structured querying" },
  { id: "data_excel_agent", name: "Data & Excel Automation", domain: "Analytics", role: "Tabular computation, spreadsheets, and structured CSV/XLSX workflows" },
  { id: "testing_qa_agent", name: "Testing & QA Specialist", domain: "Verification", role: "Test suites, regression assertions, and runtime verification" },
  { id: "devops_deployment_agent", name: "DevOps & Deployment Agent", domain: "Infrastructure", role: "Build scripts, environment checks, and packaging workflows" },
  { id: "communications_agent", name: "Communications Specialist", domain: "Messaging", role: "Drafting and coordinating email or messaging workflows when permitted" },
  { id: "image_agent", name: "Image Creation Specialist", domain: "Visual Media", role: "Local visual indexing/search and image generation routing" },
  { id: "video_media_agent", name: "Video & Media Specialist", domain: "Media", role: "Video workflow assembly and media processing pipelines" },
  { id: "finance_agent", name: "Financial Intelligence Agent", domain: "Finance", role: "ROI, cash flow, margin, budget, and structured financial modeling" },
  { id: "security_agent", name: "Cybersecurity & Protection", domain: "Security", role: "Permission validation, secret hygiene checks, and audit support" },
  { id: "task_verification_agent", name: "Task Verification & Reality", domain: "Safety Gate", role: "Post-action reality verification before reporting completion" },
  { id: "os_agent", name: "OS Specialist Compatibility Alias", domain: "Legacy Bridge", role: "Compatibility alias ensuring v1/v2 OS command routing continuity" },
];

export const HOW_IT_WORKS_STEPS: HowItWorksStep[] = [
  {
    badge: "01",
    trigger: "2 Clicks (Double-Click Shortcut)",
    title: "Activate Background Wake Layer",
    description:
      "Once first-run sign-in and Microphone + Background permissions are enabled, double-clicking the Nova shortcut quietly arms the background wake listener.",
    detail: "Waits 550 ms for rapid follow-up launches before enabling wake mode.",
  },
  {
    badge: "02",
    trigger: "4 Clicks (2 Launches ≤ 550 ms)",
    title: "Open the Full Nova App",
    description:
      "Launching Nova twice within 550 ms (four rapid desktop clicks) bypasses quiet wake and immediately brings the full conversational workspace and chat history into focus.",
    detail: "Global shortcut Ctrl+Shift+N also toggles the full window anytime.",
  },
  {
    badge: "03",
    trigger: "Voice: “Hey Nova”",
    title: "Summon the Compact Overlay",
    description:
      "Say “Hey Nova” to wake the translucent eclipse orb and caption bar at the edge of your screen — or expand cleanly into the Research Reader when citations return.",
    detail: "Runs locally via Vosk wake detection with instant microphone release on exit.",
  },
  {
    badge: "04",
    trigger: "Permission Gate",
    title: "Route Across 17 Specialists",
    description:
      "With Files, Screen access, and Desktop control granted, Nova Master hands tasks to specialized workers. Leave them off to keep Nova strictly in chat-only mode.",
    detail: "Close Nova completely from window controls or tray to stop backend & mic processes.",
  },
];

export const SYSTEM_REQUIREMENTS = [
  {
    tier: "Minimum (Chat & Offline Wake)",
    specs: [
      { label: "Operating System", value: "Windows 10 or Windows 11 (64-bit / x64)" },
      { label: "Free Disk Space", value: "5 GB free during install (~1.53 GB installed)" },
      { label: "Memory (RAM)", value: "8 GB RAM (baseline UI ~394 MB working set + Python backend)" },
      { label: "Processor", value: "Modern 64-bit x86_64 quad-core CPU" },
      { label: "Audio", value: "Windows microphone input for “Hey Nova” & Live voice" },
    ],
  },
  {
    tier: "Recommended (Research, OCR & CLIP Visual Search)",
    specs: [
      { label: "Operating System", value: "Windows 11 x64 with Windows OCR language pack installed" },
      { label: "Free Disk Space", value: "8 GB+ SSD free space (for logs, SQLite memory & ONNX weights)" },
      { label: "Memory (RAM)", value: "16 GB RAM for concurrent Electron, backend & local ONNX inference" },
      { label: "Network", value: "HTTPS access for DuckDuckGo/Bing/SearXNG or optional cloud LLM keys" },
      { label: "Optional Weights", value: "CLIP ViT-B/32 quantized ONNX models in models/clip-vit-base-patch32" },
    ],
  },
];

export const FAQ_ITEMS: FaqEntry[] = [
  {
    category: "Installation",
    question: "Why does Windows SmartScreen warn when running the Nova installer?",
    answer:
      "The Windows installer does not yet carry an Authenticode certificate. Verify its SHA-256 checksum against the release page. Nova separately checks an Ed25519 signature and SHA-512 digest for automatic updates.",
  },
  {
    category: "Installation",
    question: "Does Nova preserve my existing accounts, chats, and data on upgrade?",
    answer:
      "Yes. It upgrades the original Nova installation in place under %LOCALAPPDATA%\\Programs\\Nova\\Nova.exe while keeping your profile data, SQLite conversation memory, and encrypted backups safely in %APPDATA%\\NovaAccounts\\profiles.",
  },
  {
    category: "Voice & Wake",
    question: "Does “Hey Nova” work offline without cloud API keys?",
    answer:
      "Yes. Offline speech wake readiness uses a bundled English Vosk model, and local speech synthesis checks run on-device. Cloud chat, deep research, and higher-accuracy Hinglish transcription depend on separately configured providers and network access.",
  },
  {
    category: "Voice & Wake",
    question: "What is the difference between 2 clicks, 4 clicks, and “Hey Nova”?",
    answer:
      "After first-run sign-in and permissions, double-clicking the desktop shortcut (2 clicks) enables the background wake layer. Launching twice within 550 ms (4 clicks) opens the full Nova workspace window. Saying “Hey Nova” brings up the compact wake orb overlay.",
  },
  {
    category: "Privacy & Security",
    question: "Does the installer include any preconfigured owner account or telemetry?",
    answer:
      "No. The installer ships with zero preconfigured owners, zero bundled .env secrets, and zero cloud sync between installations. Remembered sessions and migrated provider configs use Windows Credential Manager / DPAPI.",
  },
  {
    category: "Privacy & Security",
    question: "Is all backend SQLite data encrypted as an OS sandbox?",
    answer:
      "No — let’s be transparent: while remembered sessions, sidebar auth, and provider secrets use Windows secure storage, backend memory and worker SQLite databases are not fully encrypted at rest. Use separate Windows user accounts on shared PCs rather than treating Nova as an OS sandbox.",
  },
  {
    category: "Troubleshooting",
    question: "Why are desktop tasks blocked even after I enabled Microphone?",
    answer:
      "Desktop automation requires three permissions together in Account → Permissions: Files and folders, Screen access, and Desktop control. If any of those are off, Nova safely restricts execution to chat-only routing.",
  },
  {
    category: "Troubleshooting",
    question: "How do I configure or erase local photo search embeddings?",
    answer:
      "Run backend/configure_search_folders.pyw or edit %LOCALAPPDATA%\\Nova\\search-folders.txt (UTF-8, one absolute folder per line). To erase cached CLIP embeddings and paths, close Nova and delete %LOCALAPPDATA%\\Nova\\clip-v1.sqlite3.",
  },
];

export const CHANGELOG_RELEASES = [
  {
    "version": "1.0.7",
    "tag": "v1.0.7",
    "date": "2026-12-16",
    "badge": "Current release",
    "installer": "Nova-Setup-1.0.7.exe",
    "sizeLabel": "708.98 MiB",
    "sha256": "FE1453F218AA84E6C453C45F8E34CDE5EE30A913C91EBC490362C7582062D259",
    "summary": "Nova 1.0.7 improves planner and YouTube fullscreen multi-turn execution, Next.js and Hinglish coding with retry-resume recovery, compact wake overlay state and layout stability, immediate startup and login update banners with Later/Retry controls, and gateway transient 429/502 resilience.",
    "added": [
      "Planner and browser control improvements support YouTube fullscreen handling and reliable multi-turn execution.",
      "Next.js and Hinglish coding workflows add retry-resume recovery so interrupted generation continues cleanly.",
      "Compact wake overlay fixes state transitions and orb/caption layout alignment across wake and response phases.",
      "Immediate startup and post-login update banner surfaces pending upgrades with clear Later and Retry controls.",
      "Managed Cloud AI gateway and client handling add transient 429 and 502 resilience for chat and speech flows."
    ],
    "verified": [
      "Verified Nova-Setup-1.0.7.exe (708.98 MiB) and Nova-Online-1.0.7.exe (191.88 KiB) SHA-256 digests.",
      "Website gateway, release manifest resolution, TypeScript lint, and production Next.js build checks pass."
    ],
    "upcoming": [
      "Windows Authenticode signing",
      "Cross-machine GPU benchmarking"
    ]
  },
  {
    "version": "1.0.6",
    "tag": "v1.0.6",
    "date": "2026-12-15",
    "badge": "Previous update",
    "installer": "Nova-Setup-1.0.6.exe",
    "sizeLabel": "743.06 MB",
    "sha256": "7C89FCC0D294FADD1069BADB21CB3252EFC3FD3E4DEB143C1998CD35083ED172",
    "summary": "Nova 1.0.6 removes user API key setup via server-managed Cloud AI, adds DPAPI Ed25519 device signing, opt-in cloud Whisper command transcription, silent main chat, reliable updater exit recovery, and a lightweight Online Setup option.",
    "added": [
      "Server-managed Cloud AI routing removes the Providers API key screen and filters inherited secrets automatically.",
      "Per-profile DPAPI Ed25519 request proofs, gateway replay/revocation enforcement, and opt-in Whisper cloud speech while keeping wake detection local.",
      "Main-window chat responds silently with text while compact wake overlay preserves female Hinglish/English speech and single-dispatch same-breath handling.",
      "Immediate startup update checks, 15-minute polling, reliable quit-to-install teardown, and dual Online Setup + Full Offline download resolution."
    ],
    "verified": [
      "Backend and desktop regression checks cover silent chat, account isolation and signed updates.",
      "Verified frozen DirectML backend, Ed25519 identity persistence, and SHA-512 + Ed25519 offline/online installer signatures."
    ],
    "upcoming": [
      "Windows Authenticode signing",
      "Cross-machine GPU benchmarking"
    ]
  },
  {
    "version": "1.0.5",
    "tag": "v1.0.5",
    "date": "2026-12-15",
    "badge": "Previous update",
    "installer": "Nova-Setup-1.0.5.exe",
    "sizeLabel": "755.97 MB",
    "sha256": "2EE688A518492F3B1847C4631B96A8AF9C6613930803DDD377662C195CAB3879",
    "summary": "Nova 1.0.5 shows progress while you work, checks generated website files and adds eight public data sources.",
    "added": [
      "See the current step, elapsed time and task results in chat. Ask what happened to the previous task.",
      "Website tasks check linked files, build scripts and edits before saving. Large files support targeted changes.",
      "Look up package versions, public repositories, exchange rates, indicators, books, papers and NASA pictures with source links.",
      "Use your own OpenRouter, Gemini or optional Cloudflare Workers AI credentials. Provider limits and pricing apply."
    ],
    "verified": [
      "267 backend tests, 42 desktop tests and six gateway tests passed.",
      "Verified the thinking indicator, profile isolation, simulated wake and signed update delivery in local tests."
    ],
    "upcoming": [
      "Windows Authenticode signing",
      "Cross-machine GPU benchmarking"
    ]
  },
  {
    "version": "1.0.4",
    "tag": "v1.0.4",
    "date": "2026-12-15",
    "badge": "Previous update",
    "installer": "Nova-Setup-1.0.4.exe",
    "sizeLabel": "755.95 MB",
    "sha256": "04BB00B1C4D8DCD010B72EDF777FBFF2FBE559A8A5AFD8230FDE1E63650F807F",
    "summary": "Nova 1.0.4 keeps chat and wake connected when the usual local port is busy. It adds device checks, voice setup guidance and local profile recall.",
    "added": [
      "Open Account > System > Device check to test local and cloud availability.",
      "Select the voice and desktop permissions you want, then minimize Nova for background wake.",
      "Ask for battery and Bluetooth status together. Both readings are checked on this PC.",
      "Recall supported profile preferences in Hinglish or English without opening a browser."
    ],
    "verified": [
      "111 backend tests, 36 desktop tests and four gateway tests passed.",
      "Checked offline memory across restarts, local device status, port conflicts and signed updates."
    ],
    "upcoming": [
      "Windows Authenticode signing",
      "Cross-machine GPU benchmarking"
    ]
  },
  {
    version: "1.0.3",
    tag: "v1.0.3",
    date: "2026-12-14",
    badge: "Previous update",
    installer: "Nova-Setup-1.0.3.exe",
    sizeLabel: "755.77 MB",
    sha256: "7CA48447AAEE6FA939547DA94313B7E6C9DBB23DF832C0073594397E8FC43544",
    summary:
      "In-place upgrade adding SQLite-backed TargetMemory persistence across restarts, dual offline English/Hindi wake model preloading, US-accent and Hinglish ASR repairs, negated system-control guards, and lazy local chat routing.",
    added: [
      "Upgrades %LOCALAPPDATA%\\Programs\\Nova\\Nova.exe in place while preserving accounts, recovery backups, and conversation history.",
      "Preloads offline English and Hindi Vosk models with Hey Nova / Hey Noah detection and US-accent karo normalization.",
      "Persists Live Mode TargetMemory across restarts and enforces negation on sleep/power and Bluetooth/Wi-Fi requests.",
      "Strips <think> reasoning tags safely before planner JSON parsing and defers brain initialization cleanly on fast routes.",
    ],
    verified: [
      "11 wake lifecycle tests, 5 account security tests, 8 live transcript tests, and 74 backend pytest cases passed with 0 failures.",
      "Frozen DirectML backend smoke tests, packaged smoke-packaged.cjs, local updater E2E, and SHA-256 + Ed25519 checks verified.",
    ],
    upcoming: [
      "Windows Authenticode signing",
      "Cross-machine GPU benchmarking",
    ],
  },
  {
    version: "1.0.2",
    tag: "v1.0.2",
    date: "2026-12-14",
    badge: "Previous update",
    installer: "Nova-Setup-1.0.2.exe",
    sizeLabel: "755.93 MB",
    sha256: "6CB4440C3C39F18871699F20F5D5FDA1EB8D5B447E110D6B09E442CDF15326BA",
    summary:
      "Updated Nova release upgrading the single Windows installation in place with refreshed wake reliability, local Hindi and English command recognition, and permission-gated Bluetooth/Wi-Fi controls.",
    added: [
      "Install once over your existing Nova installation. Exit Nova before setup.",
      "Current-user Windows setup under %LOCALAPPDATA%\\Programs\\Nova\\Nova.exe. Your Nova account determines your role.",
      "Updated wake listener and bundled Vosk English + Hindi local command recognition.",
      "Verified Bluetooth and Wi-Fi actions gated by Desktop control permission.",
    ],
    verified: [
      "32 frontend Node tests, 26 backend tests, and packaged smoke suite passed before release.",
      "Public GitHub release assets verified with matching SHA-256 digests and Ed25519 signature.",
    ],
    upcoming: [
      "Windows Authenticode signing",
      "Cross-machine GPU benchmarking",
    ],
  },
  {
  "version": "1.0.1",
  "tag": "v1.0.1",
  "date": "2026-12-14",
  "badge": "Previous release • In-Place Upgrade",
  "installer": "Nova-Setup-1.0.1.exe",
  "sizeLabel": "753.49 MB",
  "sha256": "CFD16B5113496644E14F4B5A0F2D28BADBCA1A8ED59E616C98C556020A8B5025",
  "summary": "Nova for Windows with verified updates, local profiles and hardware-aware text search.",
  "added": [
    "Install over the previous version once. Exit Nova before running Setup.",
    "Updates download automatically and install on normal exit. Check progress in Settings > System.",
    "Text embeddings can use compatible DirectML GPUs. Speech and image processing run on the local CPU.",
    "The redesigned profile panel keeps account controls accessible in compact windows."
  ],
  "verified": [
    "In-place upgrade from 0.0.0 on Windows x64.",
    "Two isolated profiles passed offline backend checks.",
    "Local updater test verified the installer and reached the exit hook."
  ],
  "upcoming": [
    "Windows Authenticode signing",
    "Cross-machine GPU benchmarking"
  ]
},
  {
    version: "1.0.0",
    tag: "v1.0.0",
    date: "2026-12-14",
    badge: "Previous release • In-Place Upgrade",
    installer: "Nova Setup 1.0.0.exe",
    sizeLabel: "725.33 MB (760,561,664 bytes)",
    sha256: "3E251D1760F486CCAB3C06BF216D9F796DE362C4D5D608C4350E777BC32222A4",
    summary:
      "Major Windows x64 local preview upgrading Nova’s core runtime with multi-account isolation, recovery codes, secure Windows credential storage, compact wake overlay + Research Reader, and the 17-agent backend registry.",
    added: [
      "Per-account profile separation under %APPDATA%\\NovaAccounts\\profiles with local Create Account, Password Change, and single-use recovery code workflows.",
      "7-permission Device Access onboarding (Microphone, Background mode, Launch at sign-in, Files & folders, Screen access, Desktop control, Notifications).",
      "Depth-layered eclipse canvas wake overlay with live Hinglish/English captions, silence bar, and expandable Research Reader with publisher source citations.",
      "17-agent registry loaded in frozen Python backend with isolated worker SQLite databases, offline Vosk English model, and CLIP ONNX + Windows OCR photo search support.",
      "Double-click shortcut wake activation, <550 ms quick double-launch full-window restore, Ctrl+Shift+N toggle, and reliable full-tree shutdown.",
    ],
    verified: [
      "44 Node tests and 3 targeted backend regressions passed on test Windows PC.",
      "Silent NSIS install verified alongside previous installation (exit code 0) with exact exe/asar/backend hash matches.",
      "Frozen backend passed two-profile health, unauthorized admin rejection, memory separation, wake, silent audio transcription, and speech synthesis checks.",
      "Archive scan across app.asar, entry point, and 192 app modules confirmed zero embedded provider API keys.",
    ],
    upcoming: [
      "Authenticode code signing (installer is currently unsigned).",
      "Hosted identity, email/phone verification, Google OAuth, MongoDB cloud sync, and global analytics.",
      "Auto-updater, rollback mechanism, full account erasure/export, and cross-machine GPU/load validation.",
    ],
  },
  {
    version: "0.0.0",
    tag: "v0.0.0",
    date: "2026-09-12",
    badge: "Original Baseline",
    installer: "Nova Setup 0.0.0.exe",
    sizeLabel: "229.68 MB (240,840,689 bytes)",
    sha256: "F67ACB3E3E9BD89A5BF9F1237F76915D395241C48B6F67E11A61A9488DD97865",
    summary:
      "Initial NSIS Electron packaging baseline for Nova / JARVIS OS desktop assistant prior to multi-account isolation and the expanded 1.0.0 backend bundle.",
    added: [
      "Original Electron main window, 3D Three.js/VRM hologram view, and core Nova HUD.",
      "Initial Python sidecar launch integration and baseline NSIS user installer.",
    ],
    verified: [
      "Baseline artifact archived in frontend/dist_electron/Nova Setup 0.0.0.exe.",
    ],
    upcoming: [],
  },
];
