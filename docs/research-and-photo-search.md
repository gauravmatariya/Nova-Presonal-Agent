# Nova research and local photo search

Ask “Tell me about Google Chrome” for background research or “Google kholo” to open the browser. “Sources dikhao” retrieves the last research references in the current conversation. Use **Copy link** on the wake card to copy a publisher URL.

## Choose searchable folders on Windows

Run `backend/configure_search_folders.pyw`, add or remove local folders, then choose **Save**. Nova uses the new list on the next search.

Edit `%LOCALAPPDATA%\Nova\search-folders.txt` with one absolute local folder per line. Save as UTF-8. Nova reads the list for each search. An empty list disables discovery. Remove a line to revoke that folder. Close Nova and delete `%LOCALAPPDATA%\Nova\clip-v1.sqlite3` to erase cached photo embeddings and paths.

Try “find image mountains lake” or “Goa photo dhoondo”, then “doosri wali dikhao” for an inline preview. “Doosri wali kholo” explicitly opens it. The visual model works best with English descriptions. Exact text inside a screenshot requires OCR. Filename matches currently take priority over visual matches.

## Providers and local models

Windows screenshot text search uses the installed Windows OCR language and Python WinRT bindings locally. Optional Brave Search requires both `NOVA_SEARCH_PROVIDER=brave` and a backend-only `BRAVE_SEARCH_API_KEY`. The default search path does not require a Brave subscription.

Research uses the existing backend search and synthesis configuration. To prefer a local SearXNG instance, enable `json` in its `search.formats`, set `NOVA_SEARXNG_URL` to its loopback base URL, and restart Nova. The existing DuckDuckGo and Bing fallbacks run if the instance returns no results. No paid search subscription is required. [SearXNG API](https://docs.searxng.org/dev/search_api.html)

Image matching uses the CPU version of ONNX Runtime, Pillow, NumPy and the Python `tokenizers` package. Place `tokenizer.json`, `text_model_quantized.onnx` and `vision_model_quantized.onnx` together in `models/clip-vit-base-patch32` under the project root. Model inference and thumbnail generation run locally. [CLIP ONNX weights](https://huggingface.co/Xenova/clip-vit-base-patch32/tree/main/onnx)
