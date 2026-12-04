"""Entity/relationship extraction for the project graph (FR-17).

Relationships come from a spaCy dependency parse of the record text: the verb
between two noun chunks becomes the relation and the sentence becomes the
description, so arbitrary phrasings work and explanations are source-grounded
by construction. spaCy is a local linguistic model, not an LLM: extraction
stays deterministic, offline and free. Records with no parseable assertion fall
back to lexical co-occurrence edges so the graph never empties.
"""

from __future__ import annotations

import re
import sqlite3
import threading
from itertools import combinations
from typing import TYPE_CHECKING, TypedDict

from thinkshelf.core.db import transaction

if TYPE_CHECKING:
    from spacy.language import Language
    from spacy.tokens import Span, Token

MAX_ENTITIES = 64
MAX_TRIPLETS = 12
MAX_NAME_CHARS = 120
MAX_CHUNK_WORDS = 5
MAX_CONTEXT_ENTITIES = 30
MAX_CONTEXT_RELATIONSHIPS = 20
MAX_CONTEXT_DESCRIPTION = 300

# A capitalized word or a run of them, e.g. "Transformer", "Sparse Attention", "BM25F".
_TERM = re.compile(r"\b[A-Z][A-Za-z0-9-]+(?:\s+[A-Z][A-Za-z0-9-]+)*")

RELATION = "co-occurs with"

# Verb heads whose subject/object pairs make an assertable triple; relative and
# subordinate clauses included, so "…a mechanism that weighs tokens" parses too.
_VERB_DEPS = frozenset(
    {"ROOT", "conj", "relcl", "advcl", "acl", "ccomp", "xcomp", "parataxis"}
)
_SUBJECT_DEPS = frozenset({"nsubj", "nsubjpass"})
_OBJECT_DEPS = frozenset({"dobj", "attr"})

# Chunks that reduce to these carry no usable concept.
_PRONOUNS = frozenset(
    {
        "i", "we", "you", "he", "she", "it", "they", "me", "us", "him", "her",
        "them", "this", "that", "these", "those", "one", "ones", "both",
        "each", "all", "some", "any", "such", "here", "there",
    }
)


class EntityContext(TypedDict):
    name: str
    entity_type: str
    description: str
    record_id: int


class RelationshipContext(TypedDict):
    source: str
    relation: str
    target: str
    description: str
    record_id: int


class GraphContext(TypedDict):
    entities: list[EntityContext]
    relationships: list[RelationshipContext]


_NLP_LOCK = threading.Lock()
_NLP: Language | None = None


def _nlp() -> Language:
    """The spaCy model, loaded once per process; the lock guards the first load."""
    global _NLP
    with _NLP_LOCK:
        if _NLP is None:
            import spacy

            _NLP = spacy.load("en_core_web_sm")
        return _NLP


def _display(name: str) -> str:
    return " ".join(name.split()).strip()


def _key(name: str) -> str:
    return _display(name).casefold().strip(".,;:")


def _operand(chunk: Span) -> str | None:
    """A noun chunk cleaned into an entity name, or None when it is junk."""
    words = [word for word in chunk if word.pos_ not in ("DET", "PRON", "PDT")]
    if not words or len(words) > MAX_CHUNK_WORDS:
        return None
    name = _display(" ".join(word.text for word in words))
    return None if _key(name) in _PRONOUNS else name


def _label(verb: Token, prep: str | None) -> str:
    """The relation label: the verb as third person singular, plus its preposition."""
    if verb.pos_ == "AUX" or verb.lemma_ == "be":
        word = "is"
    elif any(
        child.dep_ == "auxpass" for child in verb.children
    ):
        # Passive: keep the participle ("is based on"), not the lemma.
        word = f"is {verb.text.lower()}"
    else:
        lemma = verb.lemma_
        if lemma.endswith("y") and len(lemma) > 1 and lemma[-2] not in "aeiou":
            word = f"{lemma[:-1]}ies"
        elif lemma.endswith(("s", "x", "z", "ch", "sh")):
            word = f"{lemma}es"
        else:
            word = f"{lemma}s"
    return f"{word} {prep}" if prep is not None else word


def _negated(verb: Token) -> bool:
    # "does not remove": the negation sits on the auxiliary, not the verb.
    return any(
        child.dep_ == "neg"
        or (
            child.dep_.startswith("aux")
            and any(grandchild.dep_ == "neg" for grandchild in child.children)
        )
        for child in verb.children
    )


def _triple(
    verb: Token, chunk_of: dict[int, Span], sentence: str
) -> tuple[str, str, str, str] | None:
    """(source, relation, target, sentence) from one verb, or None."""
    subject = next(
        (chunk_of[child.i] for child in verb.children
         if child.dep_ in _SUBJECT_DEPS and child.i in chunk_of),
        None,
    )
    if subject is None:
        return None
    obj = next(
        (chunk_of[child.i] for child in verb.children
         if child.dep_ in _OBJECT_DEPS and child.i in chunk_of),
        None,
    )
    prep: str | None = None
    if obj is None:
        # Prepositional and passive-agent objects: "based on X", "reduced by Y".
        for child in verb.children:
            if child.dep_ not in ("prep", "agent"):
                continue
            obj = next(
                (chunk_of[grandchild.i] for grandchild in child.children
                 if grandchild.dep_ == "pobj" and grandchild.i in chunk_of),
                None,
            )
            if obj is not None:
                prep = child.text
                break
    if obj is None or _negated(verb):
        return None
    source, target = _operand(subject), _operand(obj)
    if source is None or target is None or _key(source) == _key(target):
        return None
    return source, _label(verb, prep), target, sentence


def _triples(text: str) -> list[tuple[str, str, str, str]]:
    """Typed assertions in one record, deduped, capped at MAX_TRIPLETS."""
    document = _nlp()(text)
    chunk_of: dict[int, Span] = {
        token.i: chunk for chunk in document.noun_chunks for token in chunk
    }
    triples: list[tuple[str, str, str, str]] = []
    seen: set[tuple[str, str, str]] = set()
    for sentence in document.sents:
        for verb in sentence:
            if verb.pos_ not in ("VERB", "AUX") or verb.dep_ not in _VERB_DEPS:
                continue
            triple = _triple(verb, chunk_of, sentence.text.strip())
            if triple is None:
                continue
            source, relation, target = triple[:3]
            key = (_key(source), relation, _key(target))
            if key in seen:
                continue
            seen.add(key)
            triples.append(triple)
            if len(triples) >= MAX_TRIPLETS:
                return triples
    return triples


def _entities(title: str, text: str, operands: list[str]) -> list[str]:
    """Deduped display names: typed-relation operands first, then capitalized terms."""
    found: dict[str, str] = {}
    for name in operands:
        key = _key(name)
        if key and key not in found:
            found[key] = _display(name)[:MAX_NAME_CHARS]
    for name in (*_TERM.findall(title), *_TERM.findall(text)):
        if len(found) >= MAX_ENTITIES:
            break
        key = _key(name)
        if key and key not in found:
            found[key] = _display(name)[:MAX_NAME_CHARS]
    return list(found.values())


def _store(
    conn: sqlite3.Connection,
    record_id: int,
    names: list[str],
    triples: list[tuple[str, str, str, str]],
    fallback_description: str,
) -> None:
    with transaction(conn):
        entity_ids: dict[str, int] = {}
        for name in names:
            key = _key(name)
            conn.execute(
                "INSERT INTO entity (name, name_key, entity_type, description) "
                "VALUES (?, ?, '', '') ON CONFLICT (name_key) DO NOTHING",
                (name, key),
            )
            row = conn.execute(
                "SELECT id FROM entity WHERE name_key = ?", (key,)
            ).fetchone()
            assert row is not None, "entity vanished right after upsert"
            entity_ids[key] = int(row["id"])
            conn.execute(
                "INSERT OR IGNORE INTO record_entity (record_id, entity_id) VALUES (?, ?)",
                (record_id, entity_ids[key]),
            )
        if triples:
            for source, relation, target, sentence in triples[:MAX_TRIPLETS]:
                conn.execute(
                    "INSERT OR IGNORE INTO relationship "
                    "(record_id, source_entity_id, target_entity_id, relation, description, "
                    "model, prompt_version) VALUES (?, ?, ?, ?, ?, '', '')",
                    (
                        record_id,
                        entity_ids[_key(source)],
                        entity_ids[_key(target)],
                        relation,
                        sentence,
                    ),
                )
        else:
            for source, target in list(combinations(names, 2))[:MAX_TRIPLETS]:
                conn.execute(
                    "INSERT OR IGNORE INTO relationship "
                    "(record_id, source_entity_id, target_entity_id, relation, description, "
                    "model, prompt_version) VALUES (?, ?, ?, ?, ?, '', '')",
                    (
                        record_id,
                        entity_ids[_key(source)],
                        entity_ids[_key(target)],
                        RELATION,
                        fallback_description,
                    ),
                )
        conn.execute(
            "INSERT INTO record_graph (record_id, status) VALUES (?, 'ok') "
            "ON CONFLICT (record_id) DO UPDATE SET status = 'ok', error = NULL",
            (record_id,),
        )


def extract_source(conn: sqlite3.Connection, source_id: str) -> None:
    """Build each record's graph slice: typed assertions, else co-occurrence."""
    rows = conn.execute(
        "SELECT r.id, r.text, sec.title FROM record r "
        "JOIN section sec ON sec.id = r.section_id "
        "WHERE r.source_id = ? ORDER BY r.ordinal",
        (source_id,),
    ).fetchall()
    for row in rows:
        record_id = int(row["id"])
        title = str(row["title"]).strip()
        text = str(row["text"])
        triples = _triples(text)
        operands = [name for triple in triples for name in (triple[0], triple[2])]
        names = _entities(title, text, operands)
        description = (
            f"Appear together in “{title}”."
            if title
            else "Appear together in this section."
        )
        _store(conn, record_id, names, triples, description)


def context(
    conn: sqlite3.Connection,
    record_ids: list[int],
    *,
    max_entities: int = MAX_CONTEXT_ENTITIES,
    max_relationships: int = MAX_CONTEXT_RELATIONSHIPS,
) -> GraphContext:
    """Entities and relations found in the evidence records, with provenance."""
    if not record_ids:
        return {"entities": [], "relationships": []}
    marks = ",".join("?" * len(record_ids))
    entities: list[EntityContext] = []
    for row in conn.execute(
        f"""
        SELECT e.name, e.entity_type, e.description, min(re.record_id) AS record_id
          FROM entity e
          JOIN record_entity re ON re.entity_id = e.id
         WHERE re.record_id IN ({marks})
          GROUP BY e.id
         ORDER BY e.name
         LIMIT ?
        """,
        (*record_ids, max_entities),
    ):
        entities.append(
            EntityContext(
                name=str(row["name"]),
                entity_type=str(row["entity_type"]),
                description=str(row["description"])[:MAX_CONTEXT_DESCRIPTION],
                record_id=int(row["record_id"]),
            )
        )
    relationships: list[RelationshipContext] = []
    for row in conn.execute(
        f"""
        SELECT r.record_id, s.name AS source, r.relation, t.name AS target, r.description
          FROM relationship r
          JOIN entity s ON s.id = r.source_entity_id
          JOIN entity t ON t.id = r.target_entity_id
         WHERE r.record_id IN ({marks})
         ORDER BY r.id
         LIMIT ?
        """,
        (*record_ids, max_relationships),
    ):
        relationships.append(
            RelationshipContext(
                source=str(row["source"]),
                relation=str(row["relation"]),
                target=str(row["target"]),
                description=str(row["description"])[:MAX_CONTEXT_DESCRIPTION],
                record_id=int(row["record_id"]),
            )
        )
    return {"entities": entities, "relationships": relationships}
