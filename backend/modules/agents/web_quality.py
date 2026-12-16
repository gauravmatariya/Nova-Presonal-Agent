"""Project-local checks shared by Nova's two website generation paths."""
import json
import re
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote, urlsplit


WEB_BRIEF = """
For web work, implement the user's actual journey, including error and empty states.
Preserve existing structure, selectors, content and behavior on follow-ups. Edit the
files the page actually loads. Match the requested language, brand and constraints.
For a new site choose a distinctive visual direction specific to its subject. Use
purposeful type hierarchy, spacing, responsive layout, strong contrast and keyboard
focus. Give it a descriptive title and mobile viewport. Avoid generic starter cards,
placeholder copy and inert buttons. Supply all referenced assets. Prefer local assets
or original inline SVG to invented image URLs. Respect prefers-reduced-motion.
Verify every requested interaction, including navigation, forms and state changes.
"""


class Page(HTMLParser):
    """Only consider resources loaded by the page, never arbitrary hyperlinks."""

    def __init__(self, html):
        super().__init__()
        self.resources = []
        self.viewport = False
        self.title = ""
        self.in_title = False
        self.feed(html)
        self.close()

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "title":
            self.in_title = True
        if tag == "meta" and (attrs.get("name") or "").lower() == "viewport":
            self.viewport = bool(attrs.get("content"))
        value = None
        if tag == "link" and "stylesheet" in (attrs.get("rel") or "").lower().split():
            value = attrs.get("href")
        elif tag in ("script", "img", "source", "video", "audio"):
            value = attrs.get("src")
        if value:
            url = urlsplit(value)
            if not url.scheme and not url.netloc and url.path:
                self.resources.append(unquote(url.path).lstrip("/"))

    def handle_endtag(self, tag):
        if tag == "title":
            self.in_title = False

    def handle_data(self, data):
        if self.in_title:
            self.title += data


def project_path(root, name):
    """Resolve local paths before any read/write, including symlink targets."""
    path = Path(name)
    if path.anchor.startswith("\\\\") or ".." in path.parts:
        raise ValueError("Use paths inside the assigned project")
    root = root.resolve()
    target = (root / path).resolve()
    if target == root or not target.is_relative_to(root):
        raise ValueError("Use paths inside the assigned project")
    return target


def _is_nextjs_project(files: dict, objective: str) -> bool:
    pkg_raw = files.get("package.json") or ""
    if isinstance(pkg_raw, str) and pkg_raw.strip():
        try:
            pkg = json.loads(pkg_raw)
            deps = {**(pkg.get("dependencies") or {}), **(pkg.get("devDependencies") or {})}
            if "next" in deps:
                return True
        except Exception:
            pass
    if any(
        f in files or any(k.startswith(f + "/") for k in files)
        for f in ("app/page.tsx", "app/page.jsx", "app/page.js", "src/app/page.tsx", "src/app/page.jsx", "src/app/page.js", "pages/index.tsx", "pages/index.jsx", "pages/index.js")
    ):
        return True
    return bool(re.search(r"\bnext\.?js\b", objective or "", re.I))


def check_new_site(root: Path, files: dict, objective: str, *, require_scripts: bool, allow_existing=True):
    """Check a proposed fresh site before creating any files. Tests still run separately."""
    issues = []
    if require_scripts:
        package = json.loads(files.get("package.json") or "{}")
        scripts = package.get("scripts") if isinstance(package, dict) else None
        for name in ("build", "test", "start"):
            command = scripts.get(name) if isinstance(scripts, dict) else None
            if not isinstance(command, str) or not command.strip() or re.match(
                r"^\s*(?:echo\b|true\s*$|exit\s+0\b)", command, re.I
            ):
                issues.append(f"add a real package.json {name} script")
        if isinstance(scripts, dict) and str(scripts.get("test", "")).strip() == "node --test":
            if not any(re.search(r"(?:^|/)(?:test/.*|test|test-.+|.+[.-]test)\.[cm]?[jt]s$", f) for f in files):
                issues.append("include a discoverable *.test.js exercising production behavior")

    if _is_nextjs_project(files, objective):
        next_entries = (
            "src/app/page.tsx", "src/app/page.jsx", "src/app/page.js",
            "app/page.tsx", "app/page.jsx", "app/page.js",
            "src/pages/index.tsx", "src/pages/index.jsx", "src/pages/index.js",
            "pages/index.tsx", "pages/index.jsx", "pages/index.js",
        )
        entry_key = next((k for k in next_entries if k in files or (allow_existing and (root / k).is_file())), None)
        if not entry_key:
            issues.append("provide a Next.js entry page (app/page.tsx or src/app/page.tsx or pages/index.tsx)")
        layouts = ("src/app/layout.tsx", "src/app/layout.jsx", "app/layout.tsx", "app/layout.jsx")
        layout_key = next((k for k in layouts if k in files or (allow_existing and (root / k).is_file())), None)
        has_css = any(str(f).endswith(".css") for f in files) or any(
            p.suffix.lower() == ".css" for p in root.rglob("*.css") if "node_modules" not in p.parts
        ) if root.is_dir() else any(str(f).endswith(".css") for f in files)
        if not has_css:
            issues.append("include a CSS or Tailwind stylesheet (e.g. globals.css)")
        combined = "\n".join(str(v) for k, v in files.items() if isinstance(v, str) and k.endswith((".tsx", ".jsx", ".ts", ".js", ".css")))
        for placeholder in ("hello, world!", "lorem ipsum", "created by nova ai"):
            if placeholder in combined.lower() and placeholder not in (objective or "").lower():
                issues.append("replace generic starter copy with the requested content")
                break
        if issues:
            raise ValueError("Website incomplete: " + ", ".join(issues[:8]))
        return

    html = files.get("index.html")
    if not html:
        issues.append("provide index.html at the project root")
    else:
        page = Page(html)
        if not page.title.strip():
            issues.append("add a descriptive page title")
        if not page.viewport:
            issues.append("add a mobile viewport")
        for resource in page.resources:
            path = project_path(root, resource)
            name = path.relative_to(root.resolve()).as_posix()
            if name not in files and not (allow_existing and path.is_file()):
                issues.append(f"missing linked file {name[:120]}")
        for placeholder in ("hello, world!", "lorem ipsum", "created by nova ai"):
            if placeholder in html.lower() and placeholder not in objective.lower():
                issues.append("replace generic starter copy with the requested content")
                break
    if issues:
        raise ValueError("Website incomplete: " + ", ".join(issues[:8]))
