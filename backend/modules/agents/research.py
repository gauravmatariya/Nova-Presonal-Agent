"""
NOVA RESEARCH / KNOWLEDGE AGENT -- Phase 4 Specialist #3
=======================================================================
Production-grade Research & Knowledge Intelligence System

Architecture:
  Nova (Master Boss) -> AgentAssignmentPacket -> ResearchAgent.execute()
                    -> ResearchPlan (decompose objective into queries)
                    -> MultiSearch (parallel DuckDuckGo + page scraping)
                    -> EvidenceCollection (extract & score snippets)
                    -> ConflictDetection (compare contradicting sources)
                    -> Synthesis (Groq LLM -> structured VerifiedReport)
                    -> VerifiedResearchPacket -> Nova

Capabilities:
  multi-strategy web search (DDGS lib -> BS4 HTML -> Bing fallback)
  full-page content extraction from top sources
  evidence scoring by relevance, recency, authority
  conflict detection across contradicting sources
  uncertainty tracking and confidence bands
  source provenance and citation tracking
  Groq LLM synthesis (structured JSON output)
  fallback synthesis if LLM unavailable
  complete failure containment -- never crashes Nova
"""

from __future__ import annotations

import os
import re
import json
import time
import logging
import hashlib
import threading
from dataclasses import dataclass, field, asdict
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlparse, quote_plus

logger = logging.getLogger("nova.research_agent")

GROQ_API_URL   = "https://api.groq.com/openai/v1/chat/completions"
GROQ_MODEL     = os.environ.get("RESEARCH_MODEL", "qwen/qwen3.8-27b")
MAX_QUERIES    = 5
MAX_RESULTS    = 5
MAX_PAGE_LEN   = 6000
MAX_EVIDENCE   = 25
SEARCH_TIMEOUT = 12
PAGE_TIMEOUT   = 8
LLM_TIMEOUT    = 30

HIGH_AUTHORITY_DOMAINS = {
    "wikipedia.org", "britannica.com", "bbc.com", "reuters.com",
    "apnews.com", "nytimes.com", "theguardian.com", "nature.com",
    "science.org", "pubmed.ncbi.nlm.nih.gov", "arxiv.org",
    "who.int", "cdc.gov", "nih.gov", "gov.in", "irs.gov",
    "stackoverflow.com", "docs.python.org", "developer.mozilla.org",
    "github.com", "techcrunch.com", "wired.com", "arstechnica.com",
    "sciencedaily.com", "economist.com", "wsj.com", "ft.com",
    "harvard.edu", "mit.edu", "stanford.edu", "oxford.ac.uk",
}
LOW_CREDIBILITY_DOMAINS = {"quora.com", "yahoo.com", "answers.com"}


@dataclass
class EvidenceItem:
    evidence_id:  str
    query:        str
    title:        str
    snippet:      str
    url:          str
    domain:       str
    relevance:    float = 0.5
    credibility:  float = 0.5
    freshness:    float = 0.5
    score:        float = 0.5
    page_content: str   = ""
    source_type:  str   = "web"

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class ConflictRecord:
    conflict_id: str
    claim_a:     str
    source_a:    str
    claim_b:     str
    source_b:    str
    topic:       str
    severity:    str = "LOW"

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class VerifiedResearchPacket:
    task_id:        str
    goal_id:        str
    objective:      str
    summary:        str
    key_findings:   List[str]      = field(default_factory=list)
    sources:        List[Dict]     = field(default_factory=list)
    conflicts:      List[Dict]     = field(default_factory=list)
    confidence:     float          = 0.5
    uncertainty:    List[str]      = field(default_factory=list)
    raw_evidence:   List[Dict]     = field(default_factory=list)
    search_queries: List[str]      = field(default_factory=list)
    synthesis_time: float          = 0.0
    status:         str            = "COMPLETED"
    error:          Optional[str]  = None
    metadata:       Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    def to_nova_report(self) -> str:
        lines = [f"Research Complete: {self.objective[:80]}"]
        lines.append(f"Confidence: {self.confidence:.0%}")
        lines.append(f"\nSummary: {self.summary}")
        if self.key_findings:
            lines.append("\nKey Findings:")
            for i, f_item in enumerate(self.key_findings[:5], 1):
                lines.append(f"  {i}. {f_item}")
        if self.conflicts:
            lines.append(f"\n{len(self.conflicts)} conflicts detected between sources")
        if self.uncertainty:
            lines.append(f"\nUncertainty: {'; '.join(self.uncertainty[:2])}")
        lines.append(f"\nSources: {len(self.sources)} verified")
        lines.append(f"Research time: {self.synthesis_time:.1f}s")
        return "\n".join(lines)


class ResearchQueryPlanner:
    def plan_queries(self, objective: str, context: Dict[str, Any]) -> List[str]:
        queries = self._llm_plan(objective, context)
        if not queries:
            queries = self._rule_based_plan(objective)
        if objective not in queries:
            queries.insert(0, objective[:120])
        return queries[:MAX_QUERIES]

    def _llm_plan(self, objective: str, context: Dict) -> List[str]:
        api_key = os.environ.get("GROQ_API_KEY", "")
        if not api_key:
            return []
        try:
            import requests
            system = (
                "You are a research planning expert. Given a research objective, "
                "generate 3-5 targeted search queries to answer it comprehensively. "
                "Return ONLY a JSON array of query strings. No other text."
            )
            payload = {
                "model": GROQ_MODEL,
                "messages": [
                    {"role": "system", "content": system},
                    {"role": "user", "content": f"Research objective: {objective}"},
                ],
                "temperature": 0.3,
                "max_tokens": 300,
                "stream": False,
            }
            resp = requests.post(
                GROQ_API_URL,
                json=payload,
                headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
                timeout=10,
            )
            if resp.status_code == 200:
                content = resp.json()["choices"][0]["message"]["content"].strip()
                match = re.search(r"\[.*?\]", content, re.DOTALL)
                if match:
                    queries = json.loads(match.group(0))
                    if isinstance(queries, list) and all(isinstance(q, str) for q in queries):
                        return [q.strip() for q in queries if q.strip()]
        except Exception as exc:
            logger.warning(f"[RESEARCH] LLM query planning failed: {exc}")
        return []

    def _rule_based_plan(self, objective: str) -> List[str]:
        queries = [objective.strip()]
        if not objective.lower().startswith(("what", "how", "why", "when", "who", "where")):
            queries.append(f"what is {objective}")
        news_kw = ("news", "latest", "current", "2024", "2025", "update", "trend")
        if any(kw in objective.lower() for kw in news_kw) or len(objective.split()) <= 4:
            queries.append(f"{objective} latest 2025")
        queries.append(f"{objective} expert explanation")
        return queries[:MAX_QUERIES]


class MultiStrategySearcher:
    def search(self, query: str, max_results: int = MAX_RESULTS) -> List[Dict]:
        results = (
            self._ddgs_library(query, max_results)
            or self._ddg_html_scrape(query, max_results)
            or self._bing_scrape(query, max_results)
        )
        logger.info(f"[RESEARCH] search('{query[:50]}') -> {len(results)} results")
        return results

    def _ddgs_library(self, query: str, max_results: int) -> List[Dict]:
        try:
            try:
                from ddgs import DDGS
            except ImportError:
                from duckduckgo_search import DDGS
            with DDGS() as ddgs:
                raw = list(ddgs.text(query, max_results=max_results))
            return [
                {"title": r.get("title",""), "body": r.get("body",r.get("snippet","")), "url": r.get("href",r.get("link",""))}
                for r in raw
            ]
        except Exception as exc:
            logger.debug(f"[RESEARCH] DDGS library failed: {exc}")
            return []

    def _ddg_html_scrape(self, query: str, max_results: int) -> List[Dict]:
        try:
            import requests
            from bs4 import BeautifulSoup
            headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"}
            url = f"https://html.duckduckgo.com/html/?q={quote_plus(query)}"
            resp = requests.get(url, headers=headers, timeout=SEARCH_TIMEOUT)
            resp.raise_for_status()
            soup = BeautifulSoup(resp.text, "html.parser")
            snippets = []
            for div in soup.select(".result")[:max_results]:
                title_el = div.select_one(".result__title a, .result__a")
                snippet_el = div.select_one(".result__snippet")
                link = ""
                if title_el and title_el.get("href"):
                    raw_link = title_el["href"]
                    if "uddg=" in raw_link:
                        from urllib.parse import parse_qs, urlparse as _up
                        parsed = parse_qs(_up(raw_link).query)
                        link = parsed.get("uddg", [raw_link])[0]
                    else:
                        link = raw_link
                snippets.append({"title": title_el.get_text(strip=True) if title_el else "", "body": snippet_el.get_text(strip=True) if snippet_el else "", "url": link})
            return snippets
        except Exception as exc:
            logger.debug(f"[RESEARCH] DDG HTML scrape failed: {exc}")
            return []

    def _bing_scrape(self, query: str, max_results: int) -> List[Dict]:
        try:
            import requests
            from bs4 import BeautifulSoup
            headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"}
            url = f"https://www.bing.com/search?q={quote_plus(query)}"
            resp = requests.get(url, headers=headers, timeout=SEARCH_TIMEOUT)
            resp.raise_for_status()
            soup = BeautifulSoup(resp.text, "html.parser")
            snippets = []
            for li in soup.select("li.b_algo")[:max_results]:
                title_el = li.select_one("h2 a")
                snippet_el = li.select_one(".b_caption p, .b_excerpt")
                snippets.append({"title": title_el.get_text(strip=True) if title_el else "", "body": snippet_el.get_text(strip=True) if snippet_el else "", "url": title_el["href"] if title_el and title_el.get("href") else ""})
            return snippets
        except Exception as exc:
            logger.debug(f"[RESEARCH] Bing scrape failed: {exc}")
            return []


class PageContentExtractor:
    def extract(self, url: str, max_chars: int = MAX_PAGE_LEN) -> str:
        if not url or not url.startswith(("http://", "https://")):
            return ""
        try:
            import requests
            headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36", "Accept": "text/html,application/xhtml+xml"}
            resp = requests.get(url, headers=headers, timeout=PAGE_TIMEOUT, allow_redirects=True)
            resp.raise_for_status()
            ctype = resp.headers.get("Content-Type", "")
            if "text/html" not in ctype:
                return ""
            try:
                from bs4 import BeautifulSoup
                soup = BeautifulSoup(resp.text, "html.parser")
                for tag in soup(["script", "style", "nav", "footer", "aside", "header", "form", "noscript", "iframe"]):
                    tag.decompose()
                main = soup.find("main") or soup.find("article") or soup.find("div", class_=re.compile(r"content|article|post|body", re.I))
                text = (main or soup).get_text(separator=" ", strip=True)
                return re.sub(r"\s{2,}", " ", text)[:max_chars]
            except ImportError:
                return resp.text[:max_chars]
        except Exception as exc:
            logger.debug(f"[RESEARCH] Page extract failed for {url[:60]}: {exc}")
            return ""


class EvidenceScorer:
    def score(self, item: EvidenceItem, objective: str) -> EvidenceItem:
        item.relevance   = self._relevance(item, objective)
        item.credibility = self._credibility(item)
        item.freshness   = self._freshness(item)
        item.score = item.relevance * 0.50 + item.credibility * 0.30 + item.freshness * 0.20
        return item

    def _relevance(self, item: EvidenceItem, objective: str) -> float:
        stop_words = {"the","a","an","is","are","was","were","in","on","at","to","for","of","and","or","it","this","that"}
        obj_kw  = set(re.findall(r"\w+", objective.lower())) - stop_words
        text_kw = set(re.findall(r"\w+", (item.snippet + " " + item.title).lower()))
        return min(len(obj_kw & text_kw) / max(len(obj_kw), 1) * 1.2, 1.0)

    def _credibility(self, item: EvidenceItem) -> float:
        domain = re.sub(r"^www\.", "", item.domain.lower())
        if domain in HIGH_AUTHORITY_DOMAINS:
            return 0.90
        if domain.endswith((".edu", ".gov", ".ac.uk", ".ac.in")):
            return 0.85
        if domain.endswith((".org", ".int")):
            return 0.75
        if domain in LOW_CREDIBILITY_DOMAINS:
            return 0.40
        return 0.55

    def _freshness(self, item: EvidenceItem) -> float:
        years = re.findall(r"\b(202[0-9]|201[0-9])\b", item.url + " " + item.snippet)
        if not years:
            return 0.45
        age = 2025 - max(int(y) for y in years)
        if age == 0: return 1.0
        if age == 1: return 0.85
        if age <= 3: return 0.65
        return max(0.2, 0.65 - age * 0.08)


class ConflictDetector:
    _PAIRS = [
        (r"\bis\b", r"\bis\s+not\b"), (r"\bwas\b", r"\bwas\s+not\b"),
        (r"\bcan\b", r"\bcannot\b"), (r"\bwill\b", r"\bwill\s+not\b"),
        (r"\bincreased?\b", r"\bdecreased?\b"), (r"\beffective\b", r"\bineffective\b"),
        (r"\bsafe\b", r"\bdangerous\b"), (r"\bproven\b", r"\bunproven\b"),
    ]

    def detect(self, evidence: List[EvidenceItem], objective: str) -> List[ConflictRecord]:
        conflicts: List[ConflictRecord] = []
        items = evidence[:10]
        for i in range(len(items)):
            for j in range(i + 1, len(items)):
                a, b = items[i], items[j]
                if a.domain == b.domain:
                    continue
                c = self._check_pair(a, b, objective)
                if c:
                    conflicts.append(c)
                if len(conflicts) >= 5:
                    return conflicts
        return conflicts

    def _check_pair(self, a: EvidenceItem, b: EvidenceItem, objective: str) -> Optional[ConflictRecord]:
        ta = (a.title + " " + a.snippet).lower()
        tb = (b.title + " " + b.snippet).lower()
        for pos, neg in self._PAIRS:
            if re.search(pos, ta) and re.search(neg, tb):
                cid = hashlib.md5(f"{a.url}{b.url}".encode()).hexdigest()[:8]
                return ConflictRecord(f"conflict_{cid}", a.snippet[:120], a.url, b.snippet[:120], b.url, objective[:60], "MEDIUM")
        return None


class LLMSynthesizer:
    SYSTEM = (
        "You are an expert research analyst. Analyze the evidence and produce a structured report.\n"
        "Return ONLY valid JSON with this exact schema:\n"
        '{"summary":"2-3 sentence summary","key_findings":["finding1","finding2"],'
        '"confidence":0.0-1.0,"uncertainty":["gap1","gap2"],"recommended_sources":["url1"]}\n'
        "Be factual. Only state what evidence supports. No preamble, no markdown."
    )

    def synthesize(self, objective: str, evidence: List[EvidenceItem], conflicts: List[ConflictRecord], context: Dict[str, Any]) -> Tuple[str, List[str], float, List[str]]:
        api_key = os.environ.get("GROQ_API_KEY", "")
        if api_key:
            result = self._llm_synthesize(objective, evidence, conflicts, context, api_key)
            if result:
                return result
        return self._rule_based(objective, evidence, conflicts)

    def _llm_synthesize(self, objective: str, evidence: List[EvidenceItem], conflicts: List[ConflictRecord], context: Dict[str, Any], api_key: str) -> Optional[Tuple[str, List[str], float, List[str]]]:
        try:
            import requests
            corpus = "\n---\n".join(
                f"[SOURCE: {ev.domain}] {ev.title}\nSnippet: {ev.snippet[:300]}\nURL: {ev.url}"
                + (f"\nPage: {ev.page_content[:500]}" if ev.page_content else "")
                for ev in evidence[:12]
            )
            conflict_text = ""
            if conflicts:
                conflict_text = "\nCONFLICTS:\n" + "\n".join(f"- {c.claim_a[:80]} (from {c.source_a}) vs {c.claim_b[:80]} (from {c.source_b})" for c in conflicts)
            user = f"OBJECTIVE: {objective}\n\nEVIDENCE:\n{corpus}{conflict_text}"
            payload = {"model": GROQ_MODEL, "messages": [{"role":"system","content":self.SYSTEM},{"role":"user","content":user}], "temperature":0.2, "max_tokens":800, "stream":False}
            resp = requests.post(GROQ_API_URL, json=payload, headers={"Authorization":f"Bearer {api_key}","Content-Type":"application/json"}, timeout=LLM_TIMEOUT)
            if resp.status_code != 200:
                return None
            raw = resp.json()["choices"][0]["message"]["content"].strip()
            match = re.search(r"\{.*\}", raw, re.DOTALL)
            if not match:
                return None
            data = json.loads(match.group(0))
            uncertainty = data.get("uncertainty", [])
            if isinstance(uncertainty, str):
                uncertainty = [uncertainty]
            logger.info(f"[RESEARCH] LLM synthesis OK — confidence={data.get('confidence',0.5):.2f}")
            return (data.get("summary",""), data.get("key_findings",[]), float(data.get("confidence",0.5)), uncertainty)
        except Exception as exc:
            logger.warning(f"[RESEARCH] LLM synthesis failed: {exc}")
            return None

    def _rule_based(self, objective: str, evidence: List[EvidenceItem], conflicts: List[ConflictRecord]) -> Tuple[str, List[str], float, List[str]]:
        if not evidence:
            return (f"No reliable information found for: {objective}", [], 0.1, ["Insufficient evidence"])
        top = evidence[:5]
        summary = f"Research on '{objective}' found {len(evidence)} sources. Top: {top[0].domain} — {top[0].snippet[:120]}."
        key_findings = [f"{ev.snippet[:120]} (Source: {ev.domain})" for ev in top]
        confidence = min(sum(ev.score for ev in top) / max(len(top),1) * 0.8, 0.75)
        uncertainty = [f"Conflicts between {len(conflicts)} source pairs"] if conflicts else ["Information may not reflect latest developments"]
        return (summary, key_findings, confidence, uncertainty)


class NovaResearchAgent:
    """Production-grade Research/Knowledge Agent for Nova."""

    def __init__(self):
        self._planner   = ResearchQueryPlanner()
        self._searcher  = MultiStrategySearcher()
        self._extractor = PageContentExtractor()
        self._scorer    = EvidenceScorer()
        self._detector  = ConflictDetector()
        self._synth     = LLMSynthesizer()
        logger.info("[RESEARCH] NovaResearchAgent initialized")

    def execute(self, packet: "AgentAssignmentPacket") -> Dict[str, Any]:
        t0        = time.time()
        objective = (packet.subgoal or packet.goal or "").strip()
        logger.info(f"[RESEARCH] Starting: '{objective[:80]}'")
        try:
            pkt     = self._run_research(packet.task_id, packet.goal_id, objective, packet.context or {}, packet.constraints or [], float(packet.timeout or 300))
            elapsed = time.time() - t0
            pkt.synthesis_time = elapsed
            logger.info(f"[RESEARCH] Complete in {elapsed:.1f}s — conf={pkt.confidence:.2f}, sources={len(pkt.sources)}")
            return {"success":True, "task_id":packet.task_id, "status":"COMPLETED", "progress":1.0, "confidence":pkt.confidence, "final_result":pkt.summary, "nova_report":pkt.to_nova_report(), "research_packet":pkt.to_dict(), "key_findings":pkt.key_findings, "sources":pkt.sources, "conflicts_detected":len(pkt.conflicts)>0, "conflicts":pkt.conflicts, "uncertainty":pkt.uncertainty, "search_queries":pkt.search_queries, "evidence_count":len(pkt.raw_evidence), "synthesis_time_s":elapsed, "error":None}
        except Exception as exc:
            elapsed = time.time() - t0
            logger.error(f"[RESEARCH] Fatal error: {exc}", exc_info=True)
            return {"success":False, "task_id":packet.task_id, "status":"FAILED", "progress":0.0, "confidence":0.0, "final_result":"", "nova_report":f"Research failed: {exc}", "research_packet":{}, "key_findings":[], "sources":[], "conflicts_detected":False, "conflicts":[], "uncertainty":[str(exc)], "search_queries":[], "evidence_count":0, "synthesis_time_s":elapsed, "error":str(exc)}

    def _run_research(self, task_id: str, goal_id: str, objective: str, context: Dict[str, Any], constraints: List[str], timeout: float) -> VerifiedResearchPacket:
        deadline = time.time() + min(timeout, 120)

        # Step 1: Query Planning
        queries = self._planner.plan_queries(objective, context)
        logger.info(f"[RESEARCH] Planned {len(queries)} queries")

        # Step 2: Parallel Search
        evidence: List[EvidenceItem] = []
        seen_urls: set = set()
        lock = threading.Lock()
        results_store: Dict[str, List[EvidenceItem]] = {}

        def _search_query(q: str) -> None:
            items: List[EvidenceItem] = []
            for r in self._searcher.search(q, max_results=MAX_RESULTS):
                url = r.get("url", "").strip()
                if not url:
                    continue
                with lock:
                    if url in seen_urls:
                        continue
                    seen_urls.add(url)
                domain = urlparse(url).netloc.replace("www.", "")
                items.append(EvidenceItem(
                    evidence_id = hashlib.md5(url.encode()).hexdigest()[:8],
                    query=q, title=r.get("title","")[:200], snippet=r.get("body","")[:500],
                    url=url, domain=domain,
                ))
            results_store[q] = items

        threads = []
        for q in queries:
            if time.time() > deadline:
                break
            t = threading.Thread(target=_search_query, args=(q,))
            t.start()
            threads.append(t)
        for t in threads:
            t.join(timeout=max(1.0, deadline - time.time()))
        for q in queries:
            evidence.extend(results_store.get(q, []))

        # Step 3: Score & Rank
        scored = sorted([self._scorer.score(ev, objective) for ev in evidence], key=lambda e: e.score, reverse=True)[:MAX_EVIDENCE]

        # Step 4: Deep Page Extraction (top 3)
        if time.time() < deadline:
            def _extract(ev: EvidenceItem) -> None:
                if time.time() < deadline:
                    ev.page_content = self._extractor.extract(ev.url)
            ext_threads = [threading.Thread(target=_extract, args=(ev,)) for ev in scored[:3] if ev.score >= 0.5]
            for t in ext_threads:
                t.start()
            for t in ext_threads:
                t.join(timeout=max(1.0, deadline - time.time()))
            for ev in scored[:3]:
                if ev.page_content:
                    self._scorer.score(ev, objective)
            scored.sort(key=lambda e: e.score, reverse=True)

        # Step 5: Conflict Detection
        conflicts = self._detector.detect(scored, objective)

        # Step 6: Synthesis
        summary, key_findings, confidence, uncertainty = self._synth.synthesize(objective, scored, conflicts, context)

        return VerifiedResearchPacket(
            task_id=task_id, goal_id=goal_id, objective=objective, summary=summary,
            key_findings=key_findings[:8], sources=[{"url":ev.url,"title":ev.title,"domain":ev.domain,"credibility":round(ev.credibility,2),"relevance":round(ev.relevance,2),"score":round(ev.score,2),"query":ev.query} for ev in scored[:10]],
            conflicts=[c.to_dict() for c in conflicts], confidence=round(confidence,3),
            uncertainty=uncertainty, raw_evidence=[ev.to_dict() for ev in scored],
            search_queries=queries, status="COMPLETED",
            metadata={"queries_planned":len(queries),"evidence_collected":len(scored),"page_extractions":sum(1 for ev in scored if ev.page_content),"llm_used":bool(os.environ.get("GROQ_API_KEY"))},
        )


_instance: Optional[NovaResearchAgent] = None
_lock = threading.Lock()


def get_research_agent() -> NovaResearchAgent:
    global _instance
    if _instance is None:
        with _lock:
            if _instance is None:
                _instance = NovaResearchAgent()
    return _instance


def research_agent_adapter(packet: "AgentAssignmentPacket") -> Dict[str, Any]:
    """Adapter function registered in AgentRegistry."""
    return get_research_agent().execute(packet)
