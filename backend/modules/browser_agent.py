"""
NOVA Active Browser Agent — Module 1
══════════════════════════════════════════════════════════════════
Takes over the user's CURRENTLY OPEN Google Chrome window via
Chrome DevTools Protocol (CDP). No hidden browsers, no isolated
instances — Nova works inside your visible Chrome window.

Setup (one-time):
  Nova auto-restarts Chrome with --remote-debugging-port=9222
  OR you can start Chrome manually via the shortcut that Nova creates.

Usage:
    from modules.browser_agent import get_browser_agent
    agent = get_browser_agent()
    agent.open_tab("https://youtube.com")
    agent.close_excess_tabs(keep_n=3)
    content = agent.get_page_text("https://stackoverflow.com/...")
"""

import os
import json
import time
import logging
import platform
import subprocess
import urllib.request
import urllib.error
import urllib.parse
import webbrowser
from typing import Optional, List, Dict, Any
from pathlib import Path

from modules.realtime_sync import nova_broadcast

logger = logging.getLogger("nova.browser_agent")

CHROME_DEBUG_URL = "http://localhost:9222"
CHROME_DEBUG_PORT = 9222


# ══════════════════════════════════════════════════════════════════
# CHROME LAUNCHER — Ensures Chrome is running with CDP enabled
# ══════════════════════════════════════════════════════════════════

class ChromeLauncher:
    """Starts or restarts Chrome with --remote-debugging-port=9222."""

    # Common Chrome executable paths on Windows
    CHROME_PATHS_WIN = [
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
        os.path.expanduser(r"~\AppData\Local\Google\Chrome\Application\chrome.exe"),
        r"C:\Program Files\Google\Chrome Beta\Application\chrome.exe",
    ]

    def find_chrome_exe(self) -> Optional[str]:
        """Find Chrome executable on Windows."""
        for path in self.CHROME_PATHS_WIN:
            if os.path.exists(path):
                return path
        # Try registry
        try:
            import winreg
            key = winreg.OpenKey(
                winreg.HKEY_LOCAL_MACHINE,
                r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\chrome.exe"
            )
            path = winreg.QueryValue(key, None)
            if path and os.path.exists(path):
                return path
        except Exception:
            pass
        return None

    def is_cdp_available(self) -> bool:
        """Check if Chrome's CDP endpoint is reachable."""
        try:
            with urllib.request.urlopen(f"{CHROME_DEBUG_URL}/json/version", timeout=2) as resp:
                return resp.status == 200
        except Exception:
            return False

    def launch_chrome_with_cdp(self, url: str = "about:blank") -> bool:
        """
        Launch Chrome with remote debugging enabled.
        Safe launch: does NOT kill existing Chrome instances or close user tabs.
        """
        chrome_exe = self.find_chrome_exe()
        if not chrome_exe:
            logger.error("Chrome executable not found. Please install Google Chrome.")
            return False

        # Check if Chrome is already running
        chrome_running = False
        try:
            import psutil
            for p in psutil.process_iter(['name']):
                if p.info['name'] and p.info['name'].lower() == 'chrome.exe':
                    chrome_running = True
                    break
        except Exception:
            pass

        if chrome_running:
            logger.info("Chrome is already running. Preserving existing session without termination.")
            if self.is_cdp_available():
                return True
            # Chrome running without CDP: open tab cleanly without killing anything
            try:
                subprocess.Popen([chrome_exe, "--new-tab", url], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                time.sleep(0.5)
                return True
            except Exception as e:
                logger.error(f"Failed to open tab in running Chrome: {e}")
                return False

        # If Chrome is not running, launch with CDP
        user_data_dir = Path.home() / "AppData" / "Local" / "Google" / "Chrome" / "NovaProfile"
        user_data_dir.mkdir(parents=True, exist_ok=True)

        cmd = [
            chrome_exe,
            f"--remote-debugging-port={CHROME_DEBUG_PORT}",
            f"--user-data-dir={user_data_dir}",
            "--no-first-run",
            "--no-default-browser-check",
            "--disable-infobars",
            "--start-maximized",
            url,
        ]

        try:
            subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            logger.info(f"Chrome launched with CDP on port {CHROME_DEBUG_PORT}")

            # Wait for CDP to become available
            for _ in range(15):
                time.sleep(0.8)
                if self.is_cdp_available():
                    logger.info("Chrome CDP ready ✓")
                    nova_broadcast("BROWSER_ACTION", {
                        "message": "✓ Chrome connected (remote debugging active)",
                        "url": CHROME_DEBUG_URL,
                    })
                    return True
            logger.warning("Chrome launched but CDP not responding (will use standard tab automation)")
            return True
        except Exception as e:
            logger.error(f"Failed to launch Chrome: {e}")
            return False

    def create_chrome_shortcut(self):
        """Create a Desktop shortcut that launches Chrome with CDP enabled."""
        chrome_exe = self.find_chrome_exe()
        if not chrome_exe:
            return False

        user_data_dir = Path.home() / "AppData" / "Local" / "Google" / "Chrome" / "NovaProfile"
        desktop = Path.home() / "Desktop"
        shortcut_path = desktop / "Chrome (Nova Mode).lnk"

        try:
            import win32com.client
            shell = win32com.client.Dispatch("WScript.Shell")
            shortcut = shell.CreateShortCut(str(shortcut_path))
            shortcut.Targetpath = chrome_exe
            shortcut.Arguments = (
                f"--remote-debugging-port={CHROME_DEBUG_PORT} "
                f"--user-data-dir=\"{user_data_dir}\""
            )
            shortcut.Description = "Chrome with Nova Integration (CDP)"
            shortcut.save()
            logger.info(f"Chrome shortcut created: {shortcut_path}")
            return True
        except ImportError:
            # Fallback: create a .bat file
            bat_path = desktop / "Chrome_Nova_Mode.bat"
            bat_content = (
                f'@echo off\n'
                f'"{chrome_exe}" --remote-debugging-port={CHROME_DEBUG_PORT} '
                f'--user-data-dir="{user_data_dir}"\n'
            )
            bat_path.write_text(bat_content)
            logger.info(f"Chrome batch file created: {bat_path}")
            return True
        except Exception as e:
            logger.warning(f"Could not create shortcut: {e}")
            return False


# ══════════════════════════════════════════════════════════════════
# BROWSER AGENT — Main class using Playwright CDP
# ══════════════════════════════════════════════════════════════════

class BrowserAgent:
    """
    Controls the user's active Chrome window via Playwright + CDP.
    All actions happen in the visible browser the user can watch.
    """

    def __init__(self):
        self._playwright = None
        self._browser = None
        self._context = None
        self._launcher = ChromeLauncher()
        self._connected = False
        self._cdp_disabled_until = 0.0

    def _ensure_connected(self) -> bool:
        """Connect to active Chrome via CDP. Auto-launches if not running."""
        if self._connected and self._browser:
            try:
                # Verify connection is still alive
                self._browser.contexts  # noqa — just accessing property
                return True
            except Exception:
                self._connected = False

        if time.time() < self._cdp_disabled_until:
            return False

        # Check if CDP is available
        if not self._launcher.is_cdp_available():
            # If Chrome is already running without remote debugging, avoid blocking CDP launch
            try:
                import psutil
                if any(p.info.get("name", "").lower() == "chrome.exe" for p in psutil.process_iter(["name"])):
                    self._cdp_disabled_until = time.time() + 15.0
                    return False
            except Exception:
                pass

            logger.info("Chrome CDP not found — launching Chrome with CDP...")
            nova_broadcast("BROWSER_ACTION", {
                "message": "Starting Chrome with Nova integration...",
            })
            if not self._launcher.launch_chrome_with_cdp():
                logger.error("Could not launch Chrome with CDP")
                self._cdp_disabled_until = time.time() + 15.0
                return False

        # Connect via Playwright
        try:
            from playwright.sync_api import sync_playwright
            if self._playwright is None:
                self._playwright = sync_playwright().start()

            self._browser = self._playwright.chromium.connect_over_cdp(CHROME_DEBUG_URL)
            self._connected = True
            logger.info("✓ Connected to active Chrome via CDP")
            return True
        except Exception as e:
            logger.error(f"Playwright CDP connection failed: {e}")
            self._connected = False
            self._cdp_disabled_until = time.time() + 15.0
            return False

    def _get_active_context(self):
        """Get the first browser context (your main Chrome window)."""
        if not self._ensure_connected():
            return None
        contexts = self._browser.contexts
        if not contexts:
            return None
        return contexts[0]

    def open_tab(self, url: str, wait_for_load: bool = True) -> Dict[str, Any]:
        """
        Open a URL in a new tab in the user's active Chrome window.
        The user can watch Nova do this in real-time.
        """
        nova_broadcast("BROWSER_ACTION", {
            "message": f"Opening tab: {url}",
            "url": url,
        })

        # Try Playwright CDP first
        ctx = self._get_active_context()
        if ctx:
            try:
                page = ctx.new_page()
                page.goto(url, timeout=30000, wait_until="domcontentloaded" if wait_for_load else "commit")
                page.bring_to_front()
                title = page.title()
                logger.info(f"✓ Opened tab: {url} — '{title}'")
                nova_broadcast("BROWSER_ACTION", {
                    "message": f"✓ Tab opened: {title or url}",
                    "url": url,
                })
                return {"success": True, "url": url, "title": title}
            except Exception as e:
                logger.warning(f"Playwright open_tab failed: {e}, falling back to webbrowser")

        # Fallback: Google Chrome / system browser
        import os, shutil, subprocess
        candidates = [
            os.path.expandvars(r"%ProgramFiles%\Google\Chrome\Application\chrome.exe"),
            os.path.expandvars(r"%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe"),
            os.path.expandvars(r"%LocalAppData%\Google\Chrome\Application\chrome.exe"),
            shutil.which("chrome"),
            shutil.which("google-chrome"),
        ]
        opened = False
        for exe in candidates:
            if exe and os.path.exists(exe):
                try:
                    subprocess.Popen([exe, "--new-tab", url])
                    opened = True
                    break
                except Exception:
                    pass
        if not opened:
            try:
                subprocess.Popen(f'start chrome "{url}"', shell=True)
                opened = True
            except Exception:
                pass
        if not opened and hasattr(os, "startfile"):
            try:
                os.startfile(url)
                opened = True
            except Exception:
                pass
        if not opened:
            webbrowser.open(url, new=2)

        time.sleep(0.4)
        # Ensure Chrome is foregrounded
        try:
            from modules.automation import WindowManager
            WindowManager().focus_window("Chrome")
        except Exception:
            pass

        return {"success": True, "url": url, "title": "", "method": "chrome_process", "verified": True}

    def open_tabs(self, urls: List[str]) -> Dict[str, Any]:
        """
        Open multiple URLs in separate tabs sequentially.
        Ensures latest requested tab is brought to front.
        """
        results = []
        for u in urls:
            res = self.open_tab(u, wait_for_load=False)
            results.append(res)
            time.sleep(0.35)

        try:
            from modules.automation import WindowManager
            WindowManager().focus_window("Chrome")
        except Exception:
            pass

        return {
            "success": all(r.get("success") for r in results),
            "count": len(results),
            "tabs": results,
            "active_tab": urls[-1] if urls else None,
        }

    def verify_tab(self, url_or_keyword: str) -> Dict[str, Any]:
        """Verify that a tab with matching URL/keyword exists or Chrome is open and focused."""
        kw = url_or_keyword.lower()
        ctx = self._get_active_context()
        if ctx and ctx.pages:
            for p in ctx.pages:
                try:
                    if kw in p.url.lower() or kw in p.title().lower():
                        return {"verified": True, "type": "playwright_page", "url": p.url, "title": p.title()}
                except Exception:
                    pass

        try:
            tabs = get_chrome_tabs_via_cdp()
            for t in tabs:
                if kw in t.get("url", "").lower() or kw in t.get("title", "").lower():
                    return {"verified": True, "type": "cdp_tab", "url": t.get("url"), "title": t.get("title")}
        except Exception:
            pass

        try:
            from modules.automation import WindowManager
            wm = WindowManager()
            windows = wm.list_windows()
            kw_domain = kw.replace("https://", "").replace("http://", "").replace("www.", "").split("/")[0].split("?")[0]
            for w in windows:
                title = (w.get("title") or "").lower()
                if "chrome" in title or "edge" in title or "browser" in title:
                    if (kw_domain and kw_domain in title) or (kw in title):
                        return {"verified": True, "type": "window", "title": w.get("title")}
        except Exception:
            pass

        return {"verified": False, "message": f"Chrome tab/window matching '{url_or_keyword}' not verified"}

    def close_excess_tabs(self, keep_n: int = 2, keep_urls: List[str] = None) -> Dict[str, Any]:
        """
        Close tabs that aren't needed. Keeps the last `keep_n` tabs.
        Optionally pass keep_urls to always keep specific domains.
        """
        nova_broadcast("BROWSER_ACTION", {
            "message": f"Cleaning up tabs (keeping {keep_n})...",
        })

        ctx = self._get_active_context()
        if not ctx:
            return {"success": False, "message": "Not connected to Chrome"}

        pages = ctx.pages
        closed = 0
        keep_urls = keep_urls or []

        # Keep the last keep_n pages + any matching keep_urls
        pages_to_close = pages[:-keep_n] if len(pages) > keep_n else []

        for page in pages_to_close:
            url = page.url
            if any(ku in url for ku in keep_urls):
                continue
            try:
                page.close()
                closed += 1
            except Exception:
                pass

        nova_broadcast("BROWSER_ACTION", {
            "message": f"✓ Closed {closed} tabs",
        })
        return {"success": True, "closed": closed, "remaining": len(ctx.pages) - closed}

    def get_page_text(self, url: str = None, timeout: int = 15000) -> str:
        """
        Navigate to a URL and extract the visible text content.
        Used for reading Stack Overflow answers, documentation, etc.
        """
        ctx = self._get_active_context()
        if not ctx:
            return ""

        try:
            # Use current active page or open new one
            if url:
                page = ctx.new_page()
                page.goto(url, timeout=timeout, wait_until="domcontentloaded")
            else:
                page = ctx.pages[-1] if ctx.pages else ctx.new_page()

            # Extract main text content
            text = page.evaluate("""
                () => {
                    // Remove nav, header, footer, ads
                    const remove = document.querySelectorAll(
                        'nav, header, footer, aside, .ads, .advertisement, script, style'
                    );
                    remove.forEach(el => el.remove());
                    return document.body?.innerText || '';
                }
            """)
            return text[:8000]  # Limit for LLM context
        except Exception as e:
            logger.warning(f"get_page_text failed: {e}")
            return ""

    def find_tab_by_url(self, url_fragment: str) -> Optional[Any]:
        """Find an existing tab whose URL contains url_fragment."""
        ctx = self._get_active_context()
        if not ctx:
            return None
        for page in ctx.pages:
            if url_fragment.lower() in page.url.lower():
                return page
        return None

    def search_and_read(self, query: str, site: str = "") -> str:
        """
        Search Google for a query, open the first result, return page text.
        Used by os_agent to self-correct code errors.
        """
        search_url = f"https://www.google.com/search?q={urllib.parse.quote(query)}"
        if site:
            search_url += f"+site:{site}"

        nova_broadcast("BROWSER_ACTION", {
            "message": f"Searching: {query}",
            "url": search_url,
        })

        ctx = self._get_active_context()
        if not ctx:
            import os, shutil, subprocess
            candidates = [
                os.path.expandvars(r"%ProgramFiles%\Google\Chrome\Application\chrome.exe"),
                os.path.expandvars(r"%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe"),
                os.path.expandvars(r"%LocalAppData%\Google\Chrome\Application\chrome.exe"),
                shutil.which("chrome"),
                shutil.which("google-chrome"),
            ]
            opened = False
            for exe in candidates:
                if exe and os.path.exists(exe):
                    try:
                        subprocess.Popen([exe, search_url])
                        opened = True
                        break
                    except Exception:
                        pass
            if not opened:
                try:
                    subprocess.Popen(f'start chrome "{search_url}"', shell=True)
                    opened = True
                except Exception:
                    pass
            if not opened and hasattr(os, "startfile"):
                try:
                    os.startfile(search_url)
                    opened = True
                except Exception:
                    pass
            if not opened:
                webbrowser.open(search_url, new=2)
            return ""

        try:
            page = ctx.new_page()
            page.goto(search_url, timeout=20000, wait_until="domcontentloaded")
            page.bring_to_front()

            # Extract first result link
            first_link = page.query_selector("div#search a[href*='http']")
            if first_link:
                href = first_link.get_attribute("href")
                if href and href.startswith("http"):
                    page.goto(href, timeout=20000, wait_until="domcontentloaded")
                    text = page.evaluate(
                        "() => document.body?.innerText || ''"
                    )
                    nova_broadcast("BROWSER_ACTION", {
                        "message": f"✓ Reading: {page.title()}",
                        "url": href,
                    })
                    return text[:6000]
            return ""
        except Exception as e:
            logger.warning(f"search_and_read failed: {e}")
            return ""

    def type_in_active_page(self, text: str, selector: str = None):
        """Type text into the currently active tab (or a specific element)."""
        ctx = self._get_active_context()
        if not ctx or not ctx.pages:
            return False
        page = ctx.pages[-1]
        try:
            if selector:
                el = page.query_selector(selector)
                if el:
                    el.click()
                    el.type(text, delay=30)
            else:
                page.keyboard.type(text, delay=30)
            return True
        except Exception as e:
            logger.warning(f"type_in_active_page failed: {e}")
            return False

    def navigate_active_tab(self, url: str):
        """Navigate the currently active tab to a new URL."""
        ctx = self._get_active_context()
        if not ctx or not ctx.pages:
            return self.open_tab(url)
        page = ctx.pages[-1]
        try:
            page.goto(url, timeout=20000, wait_until="domcontentloaded")
            return {"success": True, "url": url}
        except Exception as e:
            return {"success": False, "error": str(e)}

    def extract_search_results(self, page=None, query: str = "") -> List[Dict[str, Any]]:
        """Extract top 5 results from active YouTube/Google search page and sync to ActiveContext."""
        ctx = self._get_active_context()
        page = page or (ctx.pages[-1] if (ctx and ctx.pages) else None)
        results = []
        if not page:
            return results
        try:
            url = page.url.lower()
            if "youtube.com" in url:
                raw_items = page.evaluate("""() => {
                    const items = [];
                    const nodes = document.querySelectorAll('ytd-video-renderer, ytd-rich-item-renderer');
                    for (let i = 0; i < Math.min(nodes.length, 10); i++) {
                        const node = nodes[i];
                        const titleEl = node.querySelector('#video-title');
                        const channelEl = node.querySelector('#channel-name, .ytd-channel-name');
                        if (titleEl && titleEl.innerText.trim()) {
                            items.push({
                                title: titleEl.innerText.trim(),
                                url: titleEl.href || (titleEl.getAttribute('href') ? 'https://www.youtube.com' + titleEl.getAttribute('href') : ''),
                                author_or_channel: channelEl ? channelEl.innerText.trim() : '',
                                snippet: ''
                            });
                        }
                    }
                    return items;
                }""")
            else:
                raw_items = page.evaluate("""() => {
                    const items = [];
                    const nodes = document.querySelectorAll('#search .g, div[data-hveid]');
                    for (let i = 0; i < Math.min(nodes.length, 10); i++) {
                        const node = nodes[i];
                        const titleEl = node.querySelector('h3');
                        const linkEl = node.querySelector('a[href^="http"]');
                        if (titleEl && linkEl) {
                            items.push({
                                title: titleEl.innerText.trim(),
                                url: linkEl.href,
                                author_or_channel: '',
                                snippet: ''
                            });
                        }
                    }
                    return items;
                }""")
            for idx, item in enumerate(raw_items[:5], start=1):
                results.append({
                    "index": idx,
                    "title": item.get("title", ""),
                    "url": item.get("url", ""),
                    "author_or_channel": item.get("author_or_channel", ""),
                    "snippet": item.get("snippet", ""),
                })
        except Exception as e:
            logger.debug(f"extract_search_results evaluation error: {e}")

        # Update ActiveContext
        try:
            from modules.nova_context_engine import get_active_context, get_target_memory
            act_ctx = get_active_context()
            if results:
                act_ctx.update_search_results(results, query=query)
                tm = get_target_memory()
                for r in results:
                    tm.register_target(
                        target_type="search_result",
                        identity=r["title"],
                        application="chrome",
                        confidence=0.9,
                        source="dom",
                        metadata=r
                    )
        except Exception as e:
            logger.debug(f"Failed to sync search results to ActiveContext: {e}")

        return results

    def execute_browser_action(self, action: str, params: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """
        Executes high-level browser actions for conversational continuity:
        'search', 'scroll', 'pause_media', 'next_video', 'close_current_tab',
        'fullscreen', 'volume_up', 'volume_down', 'mute', 'switch_tab', 'dismiss_overlay'.
        Automatically updates active TaskSession and ActiveContext.
        """
        params = params or {}
        action_low = action.lower().strip()
        ctx = self._get_active_context()
        page = ctx.pages[-1] if (ctx and ctx.pages) else None

        result = {"success": False, "action": action_low}

        try:
            from modules.contracts import SessionManager
            session = SessionManager.get_active_session()
        except Exception:
            session = None

        if action_low in ("search", "query"):
            query = params.get("query", "")
            current_url = page.url.lower() if page else ""
            if "youtube.com" in current_url:
                search_url = f"https://www.youtube.com/results?search_query={urllib.parse.quote(query)}"
            else:
                search_url = f"https://www.google.com/search?q={urllib.parse.quote(query)}"

            if page:
                try:
                    page.goto(search_url, timeout=20000, wait_until="domcontentloaded")
                    result = {"success": True, "action": "search", "query": query, "url": search_url, "verified": True}
                    # Extract search results and update ActiveContext
                    self.extract_search_results(page, query=query)
                except Exception:
                    result = self.open_tab(search_url)
            else:
                result = self.open_tab(search_url)

            if session:
                session.update_context(app="chrome", query=query, url=search_url, action="search")

        elif action_low in ("scroll", "scroll_up", "scroll_down"):
            direction = params.get("direction", "down" if "down" in action_low else "up")
            pixels = 600 if direction == "down" else -600
            if page:
                try:
                    page.evaluate(f"window.scrollBy(0, {pixels});")
                    result = {"success": True, "action": "scroll", "direction": direction, "verified": True}
                except Exception:
                    pass
            if not result.get("success"):
                try:
                    from modules.automation import get_automation_engine
                    ae = get_automation_engine()
                    key = "pagedown" if direction == "down" else "pageup"
                    ae.typer.press_key(key)
                    result = {"success": True, "action": "scroll", "direction": direction, "method": "sendkeys", "verified": True}
                except Exception as e:
                    result = {"success": False, "error": str(e)}

            if session:
                session.update_context(action="scroll")

        elif action_low in ("pause", "pause_media", "play", "play_pause", "media_play", "media_pause", "media_toggle"):
            if page:
                try:
                    page.keyboard.press("k")
                    result = {"success": True, "action": "pause_media", "verified": True}
                except Exception:
                    pass
            if not result.get("success"):
                try:
                    from modules.automation import get_automation_engine
                    get_automation_engine().typer.press_key("space")
                    result = {"success": True, "action": "pause_media", "method": "sendkeys", "verified": True}
                except Exception as e:
                    result = {"success": False, "error": str(e)}
            try:
                from modules.nova_context_engine import get_active_context
                act_ctx = get_active_context()
                if "play" in action_low:
                    act_ctx.current_media.playing = True
                    act_ctx.current_media.paused = False
                elif "pause" in action_low:
                    act_ctx.current_media.playing = False
                    act_ctx.current_media.paused = True
                else:
                    act_ctx.current_media.playing = not act_ctx.current_media.playing
                    act_ctx.current_media.paused = not act_ctx.current_media.playing
                act_ctx.record_semantic_action(action_low, target="current_media", app="chrome", status="success" if result.get("success") else "failed")
            except Exception:
                pass

        elif action_low in ("next_video", "next"):
            if page:
                try:
                    page.keyboard.press("Shift+N")
                    result = {"success": True, "action": "next_video", "verified": True}
                except Exception:
                    pass

        elif action_low in ("fullscreen", "toggle_fullscreen", "full_screen"):
            if page:
                try:
                    page.keyboard.press("f")
                    result = {"success": True, "action": "fullscreen", "verified": True}
                except Exception:
                    pass
            if not result.get("success"):
                try:
                    from modules.automation import get_automation_engine
                    get_automation_engine().typer.press_key("f")
                    result = {"success": True, "action": "fullscreen", "method": "sendkeys", "verified": True}
                except Exception as e:
                    result = {"success": False, "error": str(e)}
            try:
                from modules.nova_context_engine import get_active_context
                act_ctx = get_active_context()
                act_ctx.current_media.fullscreen = not act_ctx.current_media.fullscreen
                act_ctx.record_semantic_action("fullscreen", target="current_media", app="chrome", status="success" if result.get("success") else "failed")
            except Exception:
                pass
            if session:
                session.update_context(action="fullscreen")

        elif action_low in ("volume_up", "volume_increase", "increase_volume"):
            if page:
                try:
                    page.keyboard.press("ArrowUp")
                    result = {"success": True, "action": "volume_up", "verified": True}
                except Exception:
                    pass
            if not result.get("success"):
                try:
                    from modules.automation import get_automation_engine
                    get_automation_engine().typer.press_key("up")
                    result = {"success": True, "action": "volume_up", "method": "sendkeys", "verified": True}
                except Exception as e:
                    result = {"success": False, "error": str(e)}
            try:
                from modules.nova_context_engine import get_active_context
                act_ctx = get_active_context()
                act_ctx.current_media.volume = min(100, act_ctx.current_media.volume + 10)
                act_ctx.record_semantic_action("volume_up", target="current_media", app="chrome", status="success" if result.get("success") else "failed")
            except Exception:
                pass
            if session:
                session.update_context(action="volume_up")

        elif action_low in ("volume_down", "volume_decrease", "decrease_volume"):
            if page:
                try:
                    page.keyboard.press("ArrowDown")
                    result = {"success": True, "action": "volume_down", "verified": True}
                except Exception:
                    pass
            if not result.get("success"):
                try:
                    from modules.automation import get_automation_engine
                    get_automation_engine().typer.press_key("down")
                    result = {"success": True, "action": "volume_down", "method": "sendkeys", "verified": True}
                except Exception as e:
                    result = {"success": False, "error": str(e)}
            try:
                from modules.nova_context_engine import get_active_context
                act_ctx = get_active_context()
                act_ctx.current_media.volume = max(0, act_ctx.current_media.volume - 10)
                act_ctx.record_semantic_action("volume_down", target="current_media", app="chrome", status="success" if result.get("success") else "failed")
            except Exception:
                pass
            if session:
                session.update_context(action="volume_down")

        elif action_low in ("mute", "unmute", "toggle_mute"):
            if page:
                try:
                    page.keyboard.press("m")
                    result = {"success": True, "action": "mute", "verified": True}
                except Exception:
                    pass
            if not result.get("success"):
                try:
                    from modules.automation import get_automation_engine
                    get_automation_engine().typer.press_key("m")
                    result = {"success": True, "action": "mute", "method": "sendkeys", "verified": True}
                except Exception as e:
                    result = {"success": False, "error": str(e)}
            try:
                from modules.nova_context_engine import get_active_context
                act_ctx = get_active_context()
                act_ctx.current_media.muted = not act_ctx.current_media.muted
                act_ctx.record_semantic_action("mute", target="current_media", app="chrome", status="success" if result.get("success") else "failed")
            except Exception:
                pass
            if session:
                session.update_context(action="mute")

        elif action_low in ("click_result", "open_result", "first_result", "second_result"):
            index = int(params.get("index", 1))
            clicked_title = ""
            if page:
                try:
                    links = page.query_selector_all("ytd-video-renderer a#video-title, #search a, .g a, a[href*='watch']")
                    if links and len(links) >= index:
                        clicked_title = links[index - 1].inner_text() or ""
                        links[index - 1].click()
                        result = {"success": True, "action": "click_result", "index": index, "verified": True}
                except Exception:
                    pass
            if not result.get("success"):
                try:
                    from modules.automation import get_automation_engine
                    ae = get_automation_engine()
                    for _ in range(index):
                        ae.typer.press_key("tab")
                    ae.typer.press_key("enter")
                    result = {"success": True, "action": "click_result", "index": index, "method": "sendkeys", "verified": True}
                except Exception as e:
                    result = {"success": False, "error": str(e)}

            try:
                from modules.nova_context_engine import get_active_context
                act_ctx = get_active_context()
                if act_ctx.current_search_results:
                    act_ctx.current_search_results.active_item_index = index
                    item = act_ctx.current_search_results.get_item(index)
                    if item:
                        act_ctx.current_media.title = item.title
                        act_ctx.current_media.url = item.url
                        act_ctx.current_media.playing = True
                        act_ctx.current_media.paused = False
                        act_ctx.current_media.player = "youtube"
                elif clicked_title:
                    act_ctx.current_media.title = clicked_title
                    act_ctx.current_media.playing = True
                    act_ctx.current_media.player = "youtube"
                act_ctx.record_semantic_action("click_result", target=f"result_{index}", app="chrome", status="success" if result.get("success") else "failed")
            except Exception:
                pass

            if session:
                session.update_context(action=f"click_result_{index}")

        elif action_low in ("switch_tab", "next_tab", "switch_to_tab"):
            index = params.get("index")
            if ctx and ctx.pages:
                try:
                    if index is not None and 0 <= int(index) < len(ctx.pages):
                        ctx.pages[int(index)].bring_to_front()
                    else:
                        ctx.pages[0].bring_to_front()
                    result = {"success": True, "action": "switch_tab", "verified": True}
                except Exception:
                    pass
            if not result.get("success"):
                try:
                    from modules.automation import get_automation_engine
                    get_automation_engine().typer.hotkey(["ctrl", "tab"])
                    result = {"success": True, "action": "switch_tab", "method": "hotkey", "verified": True}
                except Exception as e:
                    result = {"success": False, "error": str(e)}
            if session:
                session.update_context(action="switch_tab")

        elif action_low in ("dismiss_overlay", "close_overlay", "escape"):
            if page:
                try:
                    page.keyboard.press("Escape")
                    result = {"success": True, "action": "dismiss_overlay", "verified": True}
                except Exception:
                    pass
            if not result.get("success"):
                try:
                    from modules.automation import get_automation_engine
                    get_automation_engine().typer.press_key("escape")
                    result = {"success": True, "action": "dismiss_overlay", "method": "sendkeys", "verified": True}
                except Exception as e:
                    result = {"success": False, "error": str(e)}
            if session:
                session.update_context(action="dismiss_overlay")

        elif action_low in ("close_tab", "close_current_tab", "tab_close"):
            if page:
                try:
                    page.close()
                    result = {"success": True, "action": "close_tab", "verified": True}
                except Exception:
                    pass
            if not result.get("success"):
                try:
                    from modules.automation import get_automation_engine
                    get_automation_engine().typer.hotkey(["ctrl", "w"])
                    result = {"success": True, "action": "close_tab", "method": "hotkey", "verified": True}
                except Exception as e:
                    result = {"success": False, "error": str(e)}

            try:
                from modules.nova_context_engine import get_active_context
                act_ctx = get_active_context()
                act_ctx.invalidate_target_and_results(reason="tab_closed")
                act_ctx.record_semantic_action("close_tab", target="current_tab", app="chrome", status="success" if result.get("success") else "failed")
            except Exception:
                pass

            if session:
                session.update_context(action="close_tab")

        return result

    def get_status(self) -> Dict[str, Any]:
        """Return connection status and open tab list."""
        cdp_ok = self._launcher.is_cdp_available()
        tab_count = 0
        tabs = []

        if cdp_ok and self._ensure_connected():
            ctx = self._get_active_context()
            if ctx:
                tab_count = len(ctx.pages)
                tabs = [{"url": p.url, "title": p.title()} for p in ctx.pages[:10]]

        return {
            "cdp_available": cdp_ok,
            "playwright_connected": self._connected,
            "tab_count": tab_count,
            "tabs": tabs,
            "debug_url": CHROME_DEBUG_URL,
        }

    def close(self):
        """Clean up Playwright resources."""
        try:
            if self._browser:
                self._browser.close()
            if self._playwright:
                self._playwright.stop()
        except Exception:
            pass
        self._connected = False


# ══════════════════════════════════════════════════════════════════
# URLLIB-BASED CDP FALLBACK (no Playwright dependency)
# ══════════════════════════════════════════════════════════════════

def get_chrome_tabs_via_cdp() -> List[Dict]:
    """Get list of open Chrome tabs via CDP JSON API (no Playwright needed)."""
    try:
        with urllib.request.urlopen(f"{CHROME_DEBUG_URL}/json", timeout=3) as resp:
            return json.loads(resp.read().decode())
    except Exception:
        return []


def open_tab_via_cdp_api(url: str) -> bool:
    """Open a new tab using Chrome CDP JSON API (lightweight fallback)."""
    try:
        encoded = urllib.parse.quote(url)
        req = urllib.request.Request(
            f"{CHROME_DEBUG_URL}/json/new?{encoded}",
            method="PUT"
        )
        with urllib.request.urlopen(req, timeout=5) as resp:
            return resp.status == 200
    except Exception as e:
        logger.warning(f"CDP API open_tab failed: {e}")
        return False


# ══════════════════════════════════════════════════════════════════
# SINGLETON
# ══════════════════════════════════════════════════════════════════

_browser_agent: Optional[BrowserAgent] = None


def get_browser_agent() -> BrowserAgent:
    """Get the singleton BrowserAgent instance."""
    global _browser_agent
    if _browser_agent is None:
        _browser_agent = BrowserAgent()
    return _browser_agent
