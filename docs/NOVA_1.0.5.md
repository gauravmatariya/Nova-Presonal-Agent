# Nova 1.0.5 for Windows

This is an update to the existing Nova installation. Install over the same Windows account. After setup, minimize Nova for background wake. Double-click the shortcut to activate the background layer. Two quick double-clicks open the main window.

## Try it in chat

| Request | What to check |
| --- | --- |
| Battery status aur Bluetooth status | Two results from the current device |
| Pichhle task ka kya hua? | Status for the current session, including incomplete steps |
| Ek hi folder mein coffee website banao, menu filter aur animation ke saath | One project root. Review the build and test results before using the website |
| Sources dikhao | Sources from the most recent lookup in this session |

The main chat shows a waveform, elapsed time and the current stage. A step counter appears when the planner supplies totals. The counter measures steps, not time remaining. The in-memory direct plan status list keeps up to 100 finished plans until restart. Saved conversations and resumable checkpoints are separate.

## Public lookups without a personal API key

These specific requests use a shared read-only route before general research. They do not open the browser. The selected public service receives the query terms, package name, repository name, country or currency pair and the normal network address. The adapter does not send conversation history or local files. Use public search terms only. Links lead to the source. Remote content may carry its own reuse conditions.

| Example | Source |
| --- | --- |
| npm react ka latest version kya hai | [npm registry](https://github.com/npm/registry/blob/main/docs/REGISTRY-API.md) |
| PyPI requests latest version | [PyPI](https://docs.pypi.org/api/json/) |
| GitHub microsoft/vscode stars | [GitHub public repositories](https://docs.github.com/en/rest/repos/repos) |
| Research papers on semiconductors | [Crossref](https://www.crossref.org/documentation/retrieve-metadata/rest-api/access-and-authentication/) |
| Books on physics | [Open Library](https://openlibrary.org/developers/api) |
| NASA images of moon | [NASA image library](https://images.nasa.gov/docs/images.nasa.gov_api_docs.pdf) |
| World Bank GDP India | [World Bank indicators](https://datahelpdesk.worldbank.org/knowledgebase/articles/889392-about-the-indicators-api-documentation) |
| 100 USD to INR | [Frankfurter reference rates](https://frankfurter.dev/) |

Availability and limits vary. Books, papers and NASA results are metadata and links. Rates include a date. A failed lookup returns an unverified result instead of inventing a value. These lookups do not install packages or download media.

## Agents and providers

The 17 registry entries cover two OS workers, research, prompt creation, documents, browsing, development, databases, data and Excel, QA, deployment, communications, images, video, finance, security and verification. Registration indicates that an adapter exists. Each agent still needs its tool permissions, local dependencies or provider access. Public lookups run through the shared router. No separate cloud account is created for each agent.

The existing cloud gateway is available without sharing the owner's API keys. Local profile credentials are optional. Open Account → Providers to add them. [OpenRouter Free](https://openrouter.ai/openrouter/free/) selects a free model when no model override is set. [Gemini](https://ai.google.dev/gemini-api/docs/openai) uses the account's own quota. [Workers AI](https://developers.cloudflare.com/workers-ai/platform/pricing/) needs both the Cloudflare account ID and a Workers AI API token. Only use accounts whose spending limits you have checked. Free quotas can be exhausted. Local device controls do not need a separate language model key.

Coding requests through the hosted gateway support up to 48,000 input characters across retained messages and 8,192 output tokens. Individual providers may impose lower limits. The planner can retry a rejected plan once. Existing projects need review and test runs. Generated code can still contain errors.

The Windows update metadata has an Ed25519 signature. The installer has no Windows Authenticode signature.
