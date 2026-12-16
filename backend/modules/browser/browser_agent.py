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
import threading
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

        # Reuse the existing controlled session. A normally launched Chrome
        # cannot acquire CDP flags after startup; keep its tabs intact and use
        # Nova's already established dedicated profile for controlled actions.
        if self.is_cdp_available():
            return True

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
            logger.warning("Chrome launched but CDP not responding")
            return False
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
        self._active_page = None
        self._launcher = ChromeLauncher()
        self._connected = False
        self._cdp_disabled_until = 0.0
        self.stop_event = None

    def interaction_closed(self):
        return self.stop_event is not None and self.stop_event.is_set()

    def _use_existing_chrome(self):
        if getattr(self, '_legacy_fallback_scope', False):
            return False
        from modules.existing_chrome import preferred_profile
        if preferred_profile():
            return True
        return os.environ.get('NOVA_BROWSER_MODE', 'existing') != 'cdp'

    def _native(self):
        from modules.existing_chrome import ExistingChrome
        return ExistingChrome(stop_event=self.stop_event)

    def _native_or_fallback(self, method, fallback, *args, **kwargs):
        from modules.existing_chrome import NoChromeWindow
        try:
            result = getattr(self._native(), method)(*args, **kwargs)
            if not isinstance(result, dict) or result.get('no_browser') is not True:
                return result
        except NoChromeWindow:
            pass
        if self.interaction_closed():
            return [] if method == 'results' else {'success': False, 'cancelled': True}
        # Only absent normal windows permit fallback. Never replay an uncertain action.
        self._legacy_fallback_scope = True
        try:
            return fallback()
        finally:
            self._legacy_fallback_scope = False

    def _ensure_connected(self) -> bool:
        """Connect to active Chrome via CDP. Auto-launches if not running."""
        if self._use_existing_chrome():
            return False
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

    def open_tab(self, url: str, wait_for_load: bool = True, allow_new_tab: bool = False, reuse_compatible: bool = True) -> Dict[str, Any]:
        if self.interaction_closed():
            return {"success": False, "cancelled": True, "message": "Interaction closed"}
        if self._use_existing_chrome():
            return self._native_or_fallback('navigate', lambda: self.open_tab(url, wait_for_load=wait_for_load,
                                            allow_new_tab=allow_new_tab, reuse_compatible=reuse_compatible),
                                            url, new_tab=allow_new_tab)
        result = self._open_tab(url, wait_for_load, allow_new_tab, reuse_compatible)
        if self.interaction_closed():
            return {"success": False, "cancelled": True, "message": "Interaction closed"}
        if result.get("success"):
            observation = self.wait_for_tab(url)
            result.update(verified=observation.get("verified", False), observation=observation)
            result["success"] = result["verified"]
            if not result["verified"]:
                result.update(failure_class="VERIFICATION_FAILURE", message=observation["message"])
        return result

    def _open_tab(self, url: str, wait_for_load: bool = True, allow_new_tab: bool = False, reuse_compatible: bool = True) -> Dict[str, Any]:
        """
        Open or reuse a URL tab in the user's active Chrome window.
        By default (reuse_compatible=True, allow_new_tab=False), reuses an existing matching tab.
        """
        nova_broadcast("BROWSER_ACTION", {
            "message": f"{'Opening new tab' if allow_new_tab else 'Navigating target'}: {url}",
            "url": url,
        })

        target_domain = ""
        try:
            from urllib.parse import urlparse
            p_domain = urlparse(url).netloc.lower().replace("www.", "")
            target_domain = p_domain
        except Exception:
            pass

        # Try Playwright CDP first
        ctx = self._get_active_context()
        if self.interaction_closed():
            return {"success": False, "cancelled": True, "message": "Interaction closed"}
        if ctx:
            try:
                page_to_use = None
                if not allow_new_tab and reuse_compatible and ctx.pages:
                    for p in ctx.pages:
                        try:
                            p_url = p.url.lower()
                            if target_domain and target_domain in p_url:
                                page_to_use = p
                                break
                            if any(b in p_url for b in ["chrome://newtab", "about:blank"]):
                                page_to_use = p
                                break
                        except Exception:
                            continue

                if page_to_use is None:
                    if allow_new_tab or not ctx.pages:
                        page_to_use = ctx.new_page()
                    else:
                        page_to_use = ctx.pages[0]

                page_to_use.goto(url, timeout=30000, wait_until="domcontentloaded" if wait_for_load else "commit")
                page_to_use.bring_to_front()
                self._active_page = page_to_use
                title = page_to_use.title()
                logger.info(f"✓ Opened/reused tab: {url} — '{title}'")
                nova_broadcast("BROWSER_ACTION", {
                    "message": f"✓ Tab ready: {title or url}",
                    "url": url,
                })
                return {"success": True, "url": url, "title": title}
            except Exception as e:
                # Navigation may already have happened, or the user closed the
                # target. Do not replay it in another window on transport loss.
                logger.warning(f"Playwright open_tab failed without replay: {e}")
                return {"success": False, "verified": False, "error": str(e), "message": "Browser navigation could not be verified"}

        if self.interaction_closed():
            return {"success": False, "cancelled": True, "message": "Interaction closed"}

        # Fallback: Google Chrome / system browser
        # If reuse requested and Chrome is already open with matching target, foreground it and navigate in-place
        if not allow_new_tab and target_domain:
            try:
                from modules.automation import WindowManager, ReliableTyper
                wm = WindowManager()
                target_keyword = "youtube" if "youtube" in target_domain else target_domain.split(".")[0]
                focused = wm.focus_window(target_keyword)
                if not focused.get("success"):
                    focused = wm.focus_window("Chrome")
                if focused.get("success"):
                    time.sleep(0.15)
                    typer = ReliableTyper()
                    typer.hotkey("ctrl", "l")
                    time.sleep(0.1)
                    typer.type_text(url)
                    time.sleep(0.05)
                    typer.press_key("enter")
                    logger.info(f"[BROWSER_AGENT] Reused active Chrome window via desktop automation for {url}")
                    return {"success": True, "url": url, "title": target_keyword, "method": "desktop_automation_reuse", "verified": True}
            except Exception as desk_err:
                logger.debug(f"[BROWSER_AGENT] Desktop automation reuse fallback failed: {desk_err}")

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
                    cmd_args = [exe, url] if not allow_new_tab else [exe, "--new-tab", url]
                    subprocess.Popen(cmd_args)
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
            webbrowser.open(url, new=2 if allow_new_tab else 0)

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
        """Observe without launching or navigating a browser. Never trust dispatch as proof."""
        if self._use_existing_chrome():
            return self._native_or_fallback('verify', lambda: self.verify_tab(url_or_keyword), url_or_keyword)
        kw = url_or_keyword.lower()
        expected = urllib.parse.urlsplit(url_or_keyword)
        def matches(actual):
            if not expected.hostname:
                return kw in actual.lower()
            observed = urllib.parse.urlsplit(actual)
            expected_query = urllib.parse.parse_qs(expected.query)
            observed_query = urllib.parse.parse_qs(observed.query)
            if expected.hostname.removeprefix("www.") == "youtube.com" and expected.path == "/watch":
                # Search-result navigation drops YouTube's `pp` tracking token.
                # Still require the exact video id and every semantic parameter.
                expected_query.pop("pp", None)
                observed_query.pop("pp", None)
            return (
                (observed.hostname or "").removeprefix("www.") == expected.hostname.removeprefix("www.")
                and (observed.path.rstrip("/") or "/") == (expected.path.rstrip("/") or "/")
                and observed_query == expected_query
            )
        try:
            tabs = get_chrome_tabs_via_cdp()
            for t in tabs:
                if t.get("type") == "page" and matches(t.get("url", "")) and t.get("title"):
                    return {"verified": True, "type": "cdp_tab", "url": t.get("url"), "title": t.get("title"), "tab_id": t.get("id"), "observed_at": time.time()}
        except Exception:
            pass
        # Without a DOM bridge, a responsive foreground Chrome window can prove
        # a root-site open only. It cannot prove search queries or video selection.
        try:
            from modules.automation import WindowManager
            host = (expected.hostname or "").removeprefix("www.")
            site = {"youtube.com": "youtube", "google.com": "google"}.get(host)
            for w in WindowManager().get_running_windows_with_pids() if site and expected.path in ("", "/") and not expected.query else []:
                title = (w.get("title") or "").lower()
                page_title = title.removesuffix(" - google chrome")
                if (w.get("process_name", "").lower() == "chrome.exe"
                        and w.get("is_foreground") and w.get("is_responsive")
                        and (page_title == site or page_title.endswith(" - " + site))):
                    return {"verified": True, "type": "foreground_window", "title": w.get("title"), "hwnd": w.get("hwnd"), "pid": w.get("pid"), "observed_at": time.time(), "scope": "site_available; URL not observed"}
        except Exception:
            pass
        return {"verified": False, "message": f"Chrome tab/window matching '{url_or_keyword}' not verified"}

    def wait_for_tab(self, url: str, timeout: float = 8.0) -> Dict[str, Any]:
        deadline = time.monotonic() + timeout
        while True:
            observation = self.verify_tab(url)
            if observation.get("verified") or time.monotonic() >= deadline:
                return observation
            time.sleep(0.25)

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

    def extract_search_results(self, page=None, query: str = "", session_id: str = "default") -> List[Dict[str, Any]]:
        """Extract top 5 regular video results from active YouTube/Google search page and sync to ActiveContext."""
        from modules.nova_context_engine import get_active_context
        ctx_obj = get_active_context(session_id)
        if not query:
            srl = getattr(ctx_obj, "current_search_results", None)
            query = getattr(srl, "query", "") if srl else ""
        # A failed refresh must not leave the previous page selectable.
        ctx_obj.update_search_results([], query=query)
        if self.interaction_closed():
            return []
        if self._use_existing_chrome():
            results = self._native_or_fallback('results', lambda: self.extract_search_results(page, query, session_id))
            ctx_obj = get_active_context(session_id)
            srl = getattr(ctx_obj, "current_search_results", None)
            page_rev = int(getattr(srl, "version", 0) or 0) + 1
            for item in results:
                item.setdefault("session_id", session_id)
                item.setdefault("query", query)
                item.setdefault("page_revision", page_rev)
            ctx_obj.update_search_results(results, query=query)
            return results
        ctx = self._get_active_context()
        page = page or self._active_page or (ctx.pages[-1] if (ctx and ctx.pages) else None)
        results = []
        if not page:
            return results
        try:
            url = page.url.lower()
            if "youtube.com" in url:
                page.wait_for_selector('ytd-video-renderer a#video-title, ytd-rich-item-renderer a#video-title', timeout=8000)
                raw_items = page.evaluate("""() => {
                    const items = [];
                    const seen = new Set();
                    const nodes = document.querySelectorAll('ytd-video-renderer, ytd-rich-item-renderer');
                    for (let i = 0; i < nodes.length && items.length < 10; i++) {
                        const node = nodes[i];
                        if (node.closest('ytd-ad-slot-renderer, ytd-promoted-sparkles-web-renderer, ytd-reel-shelf-renderer')) continue;
                        if (node.querySelector('ytd-badge-supported-renderer[aria-label*="Sponsored"], [aria-label*="Sponsored"]')) continue;
                        const titleEl = node.querySelector('a#video-title, #video-title');
                        const channelEl = node.querySelector('#channel-name, .ytd-channel-name');
                        const href = titleEl ? (titleEl.href || (titleEl.getAttribute('href') ? 'https://www.youtube.com' + titleEl.getAttribute('href') : '')) : '';
                        if (!titleEl || !titleEl.innerText.trim() || !href.includes('/watch?v=')) continue;
                        if (href.includes('/shorts/') || href.includes('/aclk') || href.includes('googleadservices')) continue;
                        let vid = '';
                        try { vid = new URL(href, 'https://www.youtube.com').searchParams.get('v') || ''; } catch (_) {}
                        if (!vid || seen.has(vid)) continue;
                        seen.add(vid);
                        items.push({
                            title: titleEl.innerText.trim(),
                            url: href,
                            video_id: vid,
                            author_or_channel: channelEl ? channelEl.innerText.trim() : '',
                            snippet: ''
                        });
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
            act_ctx = get_active_context(session_id)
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
        if self.interaction_closed():
            return {"success": False, "cancelled": True}
        if self._use_existing_chrome():
            return self._native_or_fallback('action', lambda: self.execute_browser_action(action, params), action, params)
        action_low = action.lower().strip()
        ctx = self._get_active_context()
        page = self._active_page or (ctx.pages[-1] if (ctx and ctx.pages) else None)

        try:
            from modules.nova_context_engine import get_active_context
            interaction = get_active_context(params.get('session_id', 'default'))
            expected = getattr(interaction, 'current_page', '') or getattr(interaction, 'current_url', '')
            matching = [tab for tab in (ctx.pages if ctx else []) if not tab.is_closed() and expected and tab.url == expected]
            if matching:
                page = matching[-1]
                self._active_page = page
        except Exception:
            pass

        result = {"success": False, "action": action_low}
        repeat_target = params.get('repeat_target')
        if repeat_target:
            from modules.existing_chrome import same_url
            if (not page or not same_url(repeat_target['url'], page.url)
                    or not same_url(page.url, repeat_target['url'])):
                return {'success': False, 'verified': False, 'target_changed': True,
                        'error': 'Repeat target changed; give an explicit command for this page'}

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
                    self.extract_search_results(page, query=query, session_id=params.get("session_id", "default"))
                except Exception:
                    result = self.open_tab(search_url, allow_new_tab=False)
            else:
                result = self.open_tab(search_url, allow_new_tab=False)

            if session:
                session.update_context(app="chrome", query=query, url=search_url, action="search")

        elif action_low in ("scroll", "scroll_up", "scroll_down"):
            direction = params.get("direction", "up" if action_low == "scroll_up" else "down")
            pixels = 600 if direction == "down" else -600
            if page:
                try:
                    before = page.evaluate("window.scrollY")
                    page.evaluate("pixels => window.scrollBy(0, pixels)", pixels)
                    page.wait_for_timeout(200)
                    after = page.evaluate("window.scrollY")
                    moved = after > before if direction == "down" else after < before
                    result = {"success": moved, "action": "scroll", "direction": direction,
                              "url": page.url,
                              "verified": moved, "before": before, "after": after,
                              "message": "Page moved" if moved else "Page did not move; may be at its boundary"}
                except Exception as exc:
                    result = {"success": False, "verified": False, "error": str(exc)}
            else:
                result = {"success": False, "verified": False, "error": "No controlled browser page"}
            if session and result.get("success"):
                session.update_context(action="scroll")

        elif action_low in ("pause", "pause_media", "play", "play_pause", "media_play", "media_pause", "media_toggle"):
            if page:
                try:
                    expected_vid = str(params.get("expected_video_id") or "").strip()
                    observation = page.evaluate("""async payload => {
                        const { action, expectedVid } = payload;
                        const locHref = location.href || '';
                        if (expectedVid) {
                            let curVid = '';
                            try { curVid = new URL(locHref).searchParams.get('v') || ''; } catch (_) {}
                            if (curVid && curVid !== expectedVid) {
                                return { found: false, videoMismatch: true, expectedVid, curVid, url: locHref };
                            }
                        }
                        const media = document.querySelector('video, audio');
                        if (!media) {
                            const hasConsent = /consent|sign in|before you continue/i.test(document.body?.innerText || '');
                            return { found: false, consentBlocked: hasConsent, url: locHref };
                        }
                        const pause = ['pause', 'pause_media', 'media_pause'].includes(action)
                            || (['play_pause', 'media_toggle'].includes(action) && !media.paused);
                        const beforeTime = media.currentTime || 0;
                        let gestureRequired = false;
                        let playErr = '';
                        if (pause) {
                            media.pause();
                        } else {
                            try {
                                await media.play();
                            } catch (err) {
                                playErr = String(err && err.name ? err.name : err);
                                gestureRequired = playErr.includes('NotAllowedError');
                            }
                            await new Promise(r => setTimeout(r, 350));
                        }
                        const afterTime = media.currentTime || 0;
                        const playing = !media.paused && (afterTime > beforeTime || media.readyState >= 2);
                        return {
                            found: true,
                            paused: media.paused,
                            playing,
                            expectedPaused: pause,
                            currentTime: afterTime,
                            advanced: afterTime > beforeTime,
                            gestureRequired,
                            playErr,
                            url: locHref,
                        };
                    }""", {"action": action_low, "expectedVid": expected_vid})
                    verified = (
                        observation.get("found") is True
                        and observation.get("paused") == observation.get("expectedPaused")
                        and (observation.get("expectedPaused") or observation.get("playing"))
                    )
                    result = {
                        "success": verified,
                        "action": action_low,
                        "verified": verified,
                        "observation": observation,
                        "requires_user": bool(observation.get("gestureRequired") or observation.get("consentBlocked")),
                    }
                    if not verified:
                        if observation.get("videoMismatch"):
                            result["error"] = f"Active video '{observation.get('curVid')}' does not match selected video '{expected_vid}'"
                        elif observation.get("gestureRequired") or observation.get("consentBlocked"):
                            result["status"] = "NEEDS_USER"
                            result["error"] = "Browser blocked autoplay or requires consent/sign-in click to play."
                        else:
                            result["error"] = observation.get("playErr") or "Media element did not enter requested playback state"
                except Exception as e:
                    result = {"success": False, "verified": False, "error": str(e)}
            else:
                result = {"success": False, "verified": False, "error": "No controlled media page available"}
            try:
                from modules.nova_context_engine import get_active_context
                act_ctx = get_active_context(params.get("session_id", "default"))
                if result.get("verified"):
                    act_ctx.current_media.paused = result["observation"]["paused"]
                    act_ctx.current_media.playing = not act_ctx.current_media.paused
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
                    already_fs = bool(page.evaluate("() => Boolean(document.fullscreenElement || document.webkitFullscreenElement)"))
                    if not already_fs:
                        fs_btn = page.locator(".ytp-fullscreen-button").first
                        if fs_btn.count() > 0:
                            fs_btn.click(timeout=2000)
                        else:
                            page.keyboard.press("f")
                        page.wait_for_timeout(300)
                    now_fs = bool(page.evaluate("() => Boolean(document.fullscreenElement || document.webkitFullscreenElement)"))
                    result = {
                        "success": now_fs,
                        "action": "fullscreen",
                        "fullscreen": now_fs,
                        "verified": now_fs,
                    }
                    if not now_fs:
                        result["requires_user"] = True
                        result["status"] = "NEEDS_USER"
                        result["error"] = "Fullscreen requires a direct browser gesture; click Fullscreen or press 'f' in the player."
                except Exception as e:
                    result = {"success": False, "verified": False, "fullscreen": False, "error": str(e)}
            else:
                result = {"success": False, "verified": False, "fullscreen": False, "error": "No controlled browser page for fullscreen"}
            try:
                from modules.nova_context_engine import get_active_context
                act_ctx = get_active_context(params.get("session_id", "default"))
                if result.get("verified"):
                    act_ctx.current_media.fullscreen = True
                act_ctx.record_semantic_action("fullscreen", target="current_media", app="chrome", status="success" if result.get("verified") else "failed")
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
            target_url = params.get("url")
            if not target_url:
                try:
                    from modules.nova_context_engine import get_active_context
                    act_ctx = get_active_context()
                    if act_ctx and act_ctx.current_search_results:
                        item = act_ctx.current_search_results.get_item(index)
                        if item and item.url and not item.url.endswith(f"&index={index}"):
                            target_url = item.url
                except Exception:
                    pass

            if target_url and page:
                try:
                    page.goto(target_url, timeout=20000, wait_until="domcontentloaded")
                    result = {"success": True, "action": "click_result", "index": index, "url": target_url, "verified": True}
                except Exception:
                    pass

            if not result.get("success") and page:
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
            # Disconnect only: closing a CDP browser can close the user window.
            self._browser = None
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

_browser_agents = threading.local()


def get_browser_agent() -> BrowserAgent:
    """Thread-owned connection to the same existing Chrome session."""
    agent = getattr(_browser_agents, "agent", None)
    if agent is None:
        agent = BrowserAgent()
        _browser_agents.agent = agent
    return agent
