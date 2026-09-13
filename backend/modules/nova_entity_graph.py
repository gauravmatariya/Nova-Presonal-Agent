"""
NOVA Entity Memory Graph Subsystem — Cognitive Intelligence 2.0
===============================================================
Spec Section 5: Structured multi-relational entity memory.
Stores concrete computational and semantic entities rather than flat text chunks.
Allows natural referent resolution across entity relationships:
  USER -> owns -> PROJECT
  PROJECT -> contains -> FOLDER
  FOLDER -> contains -> FILE
  PROJECT -> opened_in -> APPLICATION (e.g. VS Code)
  PROJECT -> created_by -> AGENT (e.g. Developer Agent)
  TASK -> targets -> PROJECT
  TASK -> produced -> ARTIFACT
  TASK -> failed_because -> ERROR
  TASK -> verified_by -> QA_AGENT
"""

from __future__ import annotations

import time
import uuid
import logging
import threading
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Set, Tuple

logger = logging.getLogger("nova.entity_graph")


# ══════════════════════════════════════════════════════════════════
# Entity Types & Relation Types (Spec Section 5)
# ══════════════════════════════════════════════════════════════════

class EntityType:
    PERSON        = "PERSON"
    APPLICATION   = "APPLICATION"
    WEBSITE       = "WEBSITE"
    PROJECT       = "PROJECT"
    FOLDER        = "FOLDER"
    FILE          = "FILE"
    DOCUMENT      = "DOCUMENT"
    CODE_FILE     = "CODE_FILE"
    DATABASE      = "DATABASE"
    DEVICE        = "DEVICE"
    TASK          = "TASK"
    GOAL          = "GOAL"
    AGENT         = "AGENT"
    WINDOW        = "WINDOW"
    BROWSER       = "BROWSER"
    TAB           = "TAB"
    URL           = "URL"
    COMPANY       = "COMPANY"
    PRODUCT       = "PRODUCT"
    TOPIC         = "TOPIC"
    RESEARCH_ITEM = "RESEARCH_ITEM"
    MESSAGE       = "MESSAGE"
    CONTACT       = "CONTACT"
    WORKSPACE     = "WORKSPACE"
    ARTIFACT      = "ARTIFACT"


class RelationType:
    OWNS            = "owns"
    CONTAINS        = "contains"
    OPENED_IN       = "opened_in"
    CREATED_BY      = "created_by"
    TARGETS         = "targets"
    PRODUCED        = "produced"
    FAILED_BECAUSE  = "failed_because"
    VERIFIED_BY     = "verified_by"
    DEPENDS_ON      = "depends_on"
    ASSOCIATED_WITH = "associated_with"


# ══════════════════════════════════════════════════════════════════
# Graph Node & Relation Dataclasses
# ══════════════════════════════════════════════════════════════════

@dataclass
class EntityNode:
    entity_id: str = field(default_factory=lambda: f"ent_{uuid.uuid4().hex[:8]}")
    entity_type: str = EntityType.TOPIC
    name: str = ""
    attributes: Dict[str, Any] = field(default_factory=dict)
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "entity_id": self.entity_id,
            "entity_type": self.entity_type,
            "name": self.name,
            "attributes": dict(self.attributes),
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "EntityNode":
        return cls(
            entity_id=data.get("entity_id", f"ent_{uuid.uuid4().hex[:8]}"),
            entity_type=data.get("entity_type", EntityType.TOPIC),
            name=data.get("name", ""),
            attributes=data.get("attributes", {}),
            created_at=data.get("created_at", time.time()),
            updated_at=data.get("updated_at", time.time()),
        )


@dataclass
class EntityRelation:
    source_id: str
    relation_type: str
    target_id: str
    confidence: float = 1.0
    metadata: Dict[str, Any] = field(default_factory=dict)
    created_at: float = field(default_factory=time.time)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "source_id": self.source_id,
            "relation_type": self.relation_type,
            "target_id": self.target_id,
            "confidence": self.confidence,
            "metadata": dict(self.metadata),
            "created_at": self.created_at,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "EntityRelation":
        return cls(
            source_id=data["source_id"],
            relation_type=data["relation_type"],
            target_id=data["target_id"],
            confidence=data.get("confidence", 1.0),
            metadata=data.get("metadata", {}),
            created_at=data.get("created_at", time.time()),
        )


# ══════════════════════════════════════════════════════════════════
# Entity Memory Graph Implementation
# ══════════════════════════════════════════════════════════════════

class EntityGraph:
    """
    In-memory graph with persistent indexing and edge traversal.
    Supports candidate queries, relationship navigation, and provenance tracking.
    """
    def __init__(self):
        self._nodes: Dict[str, EntityNode] = {}
        self._relations: List[EntityRelation] = []
        self._out_edges: Dict[str, List[EntityRelation]] = {}
        self._in_edges: Dict[str, List[EntityRelation]] = {}
        self._type_index: Dict[str, Set[str]] = {}
        self._name_index: Dict[str, Set[str]] = {}
        self._lock = threading.RLock()
        logger.info("[ENTITY_GRAPH] EntityGraph initialized.")

    def add_entity(
        self,
        entity_id: Optional[str] = None,
        entity_type: str = EntityType.TOPIC,
        name: str = "",
        attributes: Optional[Dict[str, Any]] = None,
    ) -> EntityNode:
        """Adds or updates an entity node in the graph."""
        with self._lock:
            eid = entity_id or f"ent_{uuid.uuid4().hex[:8]}"
            attrs = dict(attributes or {})

            if eid in self._nodes:
                node = self._nodes[eid]
                node.name = name or node.name
                node.entity_type = entity_type or node.entity_type
                node.attributes.update(attrs)
                node.updated_at = time.time()
            else:
                node = EntityNode(
                    entity_id=eid,
                    entity_type=entity_type,
                    name=name,
                    attributes=attrs,
                )
                self._nodes[eid] = node

            # Update indices
            t_set = self._type_index.setdefault(node.entity_type.upper(), set())
            t_set.add(eid)

            if node.name:
                name_key = node.name.lower().strip()
                self._name_index.setdefault(name_key, set()).add(eid)
                # Substring tokens
                for token in name_key.split():
                    if len(token) > 2:
                        self._name_index.setdefault(token, set()).add(eid)

            return node

    def get_entity(self, entity_id: str) -> Optional[EntityNode]:
        with self._lock:
            return self._nodes.get(entity_id)

    def find_by_name(self, name: str, entity_type: Optional[str] = None) -> List[EntityNode]:
        """Finds entities matching exact or tokenized name."""
        with self._lock:
            results = []
            q = name.lower().strip()
            ids = set(self._name_index.get(q, []))

            # Partial containment fallback
            if not ids:
                for k, id_set in self._name_index.items():
                    if q in k or k in q:
                        ids.update(id_set)

            for eid in ids:
                node = self._nodes.get(eid)
                if node:
                    if entity_type is None or node.entity_type.upper() == entity_type.upper():
                        results.append(node)
            return results

    def add_relation(
        self,
        source_id: str,
        relation_type: str,
        target_id: str,
        confidence: float = 1.0,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> EntityRelation:
        """Creates a directed relation between source and target entities."""
        with self._lock:
            # Deduplicate existing relation
            for rel in self._out_edges.get(source_id, []):
                if rel.relation_type == relation_type and rel.target_id == target_id:
                    rel.confidence = max(rel.confidence, confidence)
                    if metadata:
                        rel.metadata.update(metadata)
                    return rel

            rel = EntityRelation(
                source_id=source_id,
                relation_type=relation_type,
                target_id=target_id,
                confidence=confidence,
                metadata=metadata or {},
            )
            self._relations.append(rel)
            self._out_edges.setdefault(source_id, []).append(rel)
            self._in_edges.setdefault(target_id, []).append(rel)
            return rel

    def get_out_relations(self, source_id: str, relation_type: Optional[str] = None) -> List[EntityRelation]:
        with self._lock:
            rels = self._out_edges.get(source_id, [])
            if relation_type:
                return [r for r in rels if r.relation_type.lower() == relation_type.lower()]
            return list(rels)

    def get_in_relations(self, target_id: str, relation_type: Optional[str] = None) -> List[EntityRelation]:
        with self._lock:
            rels = self._in_edges.get(target_id, [])
            if relation_type:
                return [r for r in rels if r.relation_type.lower() == relation_type.lower()]
            return list(rels)

    def find_connected(
        self,
        entity_id: str,
        relation_type: Optional[str] = None,
        target_type: Optional[str] = None,
        direction: str = "out",
    ) -> List[EntityNode]:
        """Traverses graph to find connected entities in given direction."""
        with self._lock:
            results = []
            rels = []
            if direction in ("out", "both"):
                rels.extend(self.get_out_relations(entity_id, relation_type))
            if direction in ("in", "both"):
                rels.extend(self.get_in_relations(entity_id, relation_type))

            for r in rels:
                other_id = r.target_id if r.source_id == entity_id else r.source_id
                node = self._nodes.get(other_id)
                if node:
                    if target_type is None or node.entity_type.upper() == target_type.upper():
                        if node not in results:
                            results.append(node)
            return results

    def query_candidates(
        self,
        hint: str,
        entity_types: Optional[List[str]] = None,
        limit: int = 5,
    ) -> List[Tuple[EntityNode, float]]:
        """
        Scores candidate entity nodes against hint text, graph recency, and relation count.
        Returns sorted list of (EntityNode, score).
        """
        with self._lock:
            scores: Dict[str, float] = {}
            h_lower = hint.lower().strip()
            h_tokens = [t for t in h_lower.split() if len(t) > 2]
            allowed_types = {t.upper() for t in entity_types} if entity_types else None

            for eid, node in self._nodes.items():
                if allowed_types and node.entity_type.upper() not in allowed_types:
                    continue

                score = 0.0
                n_lower = node.name.lower()
                n_type = node.entity_type.lower()

                # Exact match
                if h_lower == n_lower:
                    score += 1.0
                elif h_lower in n_lower or n_lower in h_lower:
                    score += 0.7

                # Token matches
                token_hits = sum(1 for t in h_tokens if t in n_lower or t in n_type)
                score += 0.25 * token_hits

                # Attribute matches (e.g. file path, app name)
                for attr_val in node.attributes.values():
                    if isinstance(attr_val, str) and h_lower in attr_val.lower():
                        score += 0.4
                        break

                # Graph connectivity boost
                edge_count = len(self._out_edges.get(eid, [])) + len(self._in_edges.get(eid, []))
                score += min(0.2, edge_count * 0.05)

                # Recency boost (within last hour gets small bonus)
                age_hours = (time.time() - node.updated_at) / 3600.0
                if age_hours < 1.0:
                    score += 0.15
                elif age_hours < 24.0:
                    score += 0.05

                if score > 0.1:
                    scores[eid] = score

            sorted_eids = sorted(scores.keys(), key=lambda x: scores[x], reverse=True)[:limit]
            return [(self._nodes[eid], round(scores[eid], 3)) for eid in sorted_eids]

    def to_dict(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "nodes": [n.to_dict() for n in self._nodes.values()],
                "relations": [r.to_dict() for r in self._relations],
            }

    def from_dict(self, data: Dict[str, Any]) -> None:
        with self._lock:
            self.clear()
            for n_dict in data.get("nodes", []):
                node = EntityNode.from_dict(n_dict)
                self._nodes[node.entity_id] = node
                self._type_index.setdefault(node.entity_type.upper(), set()).add(node.entity_id)
                if node.name:
                    self._name_index.setdefault(node.name.lower().strip(), set()).add(node.entity_id)

            for r_dict in data.get("relations", []):
                rel = EntityRelation.from_dict(r_dict)
                self._relations.append(rel)
                self._out_edges.setdefault(rel.source_id, []).append(rel)
                self._in_edges.setdefault(rel.target_id, []).append(rel)

    def clear(self) -> None:
        with self._lock:
            self._nodes.clear()
            self._relations.clear()
            self._out_edges.clear()
            self._in_edges.clear()
            self._type_index.clear()
            self._name_index.clear()


# ── Global Singleton ──────────────────────────────────────────────

_entity_graph: Optional[EntityGraph] = None
_eg_lock = threading.Lock()


def get_entity_graph() -> EntityGraph:
    """Returns the canonical singleton EntityGraph."""
    global _entity_graph
    if _entity_graph is None:
        with _eg_lock:
            if _entity_graph is None:
                _entity_graph = EntityGraph()
    return _entity_graph
