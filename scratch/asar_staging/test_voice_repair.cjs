/**
 * Automated Verification Suite for Nova Desktop Voice Pipeline Repair
 */

// 1. Test Command Normalizer
function testNormalizer() {
  const technicalKeywords = [
    { regex: /\bvs\s*code\b/gi, rep: 'VS Code' },
    { regex: /\bjavascript\b/gi, rep: 'JavaScript' },
    { regex: /\btypescript\b/gi, rep: 'TypeScript' },
    { regex: /\bpython\b/gi, rep: 'Python' },
    { regex: /\breact\b/gi, rep: 'React' },
    { regex: /\bmongodb\b/gi, rep: 'MongoDB' },
    { regex: /\bcmd\b/gi, rep: 'CMD' },
    { regex: /\bnpm\b/gi, rep: 'npm' },
    { regex: /\bchrome\b/gi, rep: 'Chrome' },
    { regex: /\bapi\b/gi, rep: 'API' },
    { regex: /\blocalhost\b/gi, rep: 'localhost' },
    { regex: /\bdesktop\b/gi, rep: 'Desktop' },
  ];

  const devanagariActionMap = [
    { regex: /खोलो/g, rep: 'kholo' },
    { regex: /बनाओ/g, rep: 'banao' },
    { regex: /चलाओ/g, rep: 'chalao' },
    { regex: /करो/g, rep: 'karo' },
    { regex: /समझाओ/g, rep: 'samjhao' },
    { regex: /लिखो/g, rep: 'likho' },
    { regex: /सेव/g, rep: 'save' },
    { regex: /कालकुलेटर|कैलकुलेटर/g, rep: 'calculator' },
    { regex: /डेस्कटॉप/g, rep: 'Desktop' },
    { regex: /फोल्डर/g, rep: 'folder' },
    { regex: /प्रोजेक्ट/g, rep: 'project' },
    { regex: /मल्टिप्लाइ/g, rep: 'multiply' },
    { regex: /कोड/g, rep: 'code' },
    { regex: /और/g, rep: 'aur' },
    { regex: /मेरा/g, rep: 'mera' },
    { regex: /मुझे/g, rep: 'mujhe' },
    { regex: /अब/g, rep: 'ab' },
    { regex: /इसको/g, rep: 'isko' },
    { regex: /पर/g, rep: 'par' },
    { regex: /एक/g, rep: 'ek' },
  ];

  function normalizeTranscript(raw) {
    if (!raw) return '';
    let text = raw.trim();
    text = text.replace(/^[.,;:!?\-_'"]+/, '').replace(/[.,;:\-_'"]+$/, '').trim();
    if (!text || text.length < 2) return '';

    const lower = text.toLowerCase();
    const hallucinations = [
      'thank you', 'thank you.', 'thank you very much', 'thank you so much',
      'you', 'subtitles by', 'subtitles by the amara.org community', 'bye',
      'watching', '[blank_audio]', 'blank_audio', 'silence', 'inaudible'
    ];
    if (hallucinations.includes(lower)) return '';

    const wakeRegex = /^(hey|ok|okay|hi|hello|oh)?\s*(nova|nava|no\s+va|नोवा|नौवा)[,.\s]*/i;
    if (wakeRegex.test(text)) {
      const stripped = text.replace(wakeRegex, '').replace(/^[.,;:!?\-_'"]+/, '').trim();
      if (stripped.length >= 2) text = stripped;
    }

    // 1. Acoustic confusion & known entity normalizations
    text = text.replace(/\b(one|on|open)\s+(youtuber|youtube)\b/gi, 'open YouTube');
    text = text.replace(/\b(one|on)\s+(chrome|google|vs\s*code|visual\s*studio\s*code|powershell|cmd|calculator|folder)\b/gi, 'open $2');

    text = text.replace(/\b(youtuber|you\s*tube|u\s*tube)\b/gi, 'YouTube');
    text = text.replace(/\b(visual\s*studio\s*code|versus\s*code|v\s*s\s*code)\b/gi, 'VS Code');
    text = text.replace(/\b(no\s+va|nauva|नोवा|नौवा)\b/gi, 'Nova');
    text = text.replace(/\b(node\s*js|nodejs)\b/gi, 'Node.js');
    text = text.replace(/\b(git\s*hub|github)\b/gi, 'GitHub');
    text = text.replace(/\b(power\s*shell|powershell)\b/gi, 'PowerShell');
    text = text.replace(/\b(open\s*ai|openai)\b/gi, 'OpenAI');
    text = text.replace(/\b(calcy|calculater)\b/gi, 'calculator');
    text = text.replace(/\b(goggle|googal)\b/gi, 'Google');

    for (const { regex, rep } of technicalKeywords) {
      text = text.replace(regex, rep);
    }

    for (const { regex, rep } of devanagariActionMap) {
      text = text.replace(regex, rep);
    }

    return text.replace(/\s{2,}/g, ' ').trim();
  }

  const testCases = [
    { input: "one youtuber", expected: "open YouTube" },
    { input: "on youtuber", expected: "open YouTube" },
    { input: "open youtuber", expected: "open YouTube" },
    { input: "one youtube", expected: "open YouTube" },
    { input: "open YouTube", expected: "open YouTube" },
    { input: "one chrome", expected: "open Chrome" },
    { input: "one google", expected: "open Google" },
    { input: "one vs code", expected: "open VS Code" },
    { input: "one calculator", expected: "open calculator" },
    { input: "one powershell", expected: "open PowerShell" },
    { input: "one cmd", expected: "open CMD" },
    { input: "Hey Nova, open YouTube", expected: "open YouTube" },
    { input: "YouTube kholo", expected: "YouTube kholo" },
    { input: "Chrome kholo", expected: "Chrome kholo" },
    { input: "VS Code kholo", expected: "VS Code kholo" },
    { input: "PowerShell kholo", expected: "PowerShell kholo" },
    { input: "CMD kholo", expected: "CMD kholo" },
    { input: "folder banao", expected: "folder banao" },
    { input: "Desktop par folder banao", expected: "Desktop par folder banao" },
    { input: "code run karo", expected: "code run karo" },
    { input: "यू ट्यूब खोलो", expected: "YouTube kholo" },
    { input: "कैलकुलेटर खोलो", expected: "calculator kholo" },
    { input: "डेस्कटॉप पर फोल्डर बनाओ", expected: "Desktop par folder banao" },
    { input: "Open Node.js", expected: "Open Node.js" },
    { input: "Open GitHub", expected: "Open GitHub" },
  ];

  console.log("=================================================");
  console.log("TEST SUITE 1: NORMALIZATION & ENTITY RESOLUTION");
  console.log("=================================================");
  let passed = 0;
  for (const tc of testCases) {
    const res = normalizeTranscript(tc.input);
    const ok = res.toLowerCase() === tc.expected.toLowerCase();
    if (ok) passed++;
    console.log(`[${ok ? 'PASS' : 'FAIL'}] "${tc.input}" → "${res}" (Expected: "${tc.expected}")`);
  }
  console.log(`\nResult: ${passed} / ${testCases.length} Passed (${Math.round((passed / testCases.length) * 100)}%)\n`);
}

testNormalizer();
