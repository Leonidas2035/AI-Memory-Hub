from __future__ import annotations

import json
import sqlite3
from datetime import date
from pathlib import Path
from typing import Iterable

from ai_memory_hub.models.records import SearchResult
from ai_memory_hub.models.records import MemoryRecord
from ai_memory_hub.storage.markdown import MarkdownStore


def normalize_fts_literal_query(query: str) -> str:
    """Encode ordinary user text as one literal FTS5 phrase.

    The public search API is not an FTS query-language endpoint. Quoting the
    normalized text prevents punctuation such as ``-``, ``:``, quotes, and
    parentheses from being interpreted as FTS5 syntax.
    """
    literal = " ".join(query.split())
    return '"' + literal.replace('"', '""') + '"' if literal else ""


class SQLiteIndex:
    """Rebuildable lexical index; Markdown remains authoritative."""
    def __init__(self, path: Path):
        self.path = path

    def connection(self) -> sqlite3.Connection:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(self.path)
        connection.row_factory = sqlite3.Row
        return connection

    @staticmethod
    def _create_schema(con: sqlite3.Connection) -> None:
        con.executescript("""
        CREATE TABLE IF NOT EXISTS records (
          id TEXT PRIMARY KEY, path TEXT NOT NULL, title TEXT NOT NULL, type TEXT NOT NULL,
          project TEXT, tags TEXT NOT NULL, updated TEXT NOT NULL, metadata TEXT NOT NULL, body TEXT NOT NULL
        );
        CREATE VIRTUAL TABLE IF NOT EXISTS records_fts USING fts5(id, title, body, metadata_text);
        """)

    @staticmethod
    def _metadata_text(record: MemoryRecord) -> str:
        metadata = record.metadata
        return " ".join(str(value) for value in (
            metadata.get("project", ""), metadata.get("status", ""),
            " ".join(map(str, metadata.get("tags", []))),
        ) if value)

    @staticmethod
    def _insert_record(con: sqlite3.Connection, record: MemoryRecord) -> None:
        metadata = record.metadata
        con.execute("INSERT INTO records VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", (
            record.id, record.path, record.title, record.type, metadata.get("project"),
            json.dumps(metadata.get("tags", []), ensure_ascii=False, default=str), str(metadata.get("updated", "")),
            json.dumps(metadata, ensure_ascii=False, default=str), record.body,
        ))
        con.execute("INSERT INTO records_fts VALUES (?, ?, ?, ?)",
                    (record.id, record.title, record.body, SQLiteIndex._metadata_text(record)))

    def upsert(self, record: MemoryRecord, store: MarkdownStore) -> None:
        """Synchronize one durable write into the rebuildable lexical index."""
        if self.path.exists():
            with self.connection() as con:
                columns = [row[1] for row in con.execute("PRAGMA table_info(records_fts)")]
            if columns != ["id", "title", "body", "metadata_text"]:
                self.rebuild(store)
        with self.connection() as con:
            self._create_schema(con)
            con.execute("DELETE FROM records_fts WHERE id = ?", (record.id,))
            con.execute("DELETE FROM records WHERE id = ?", (record.id,))
            self._insert_record(con, record)

    def rebuild(self, store: MarkdownStore) -> int:
        with self.connection() as con:
            con.executescript("""
            DROP TABLE IF EXISTS records;
            DROP TABLE IF EXISTS records_fts;
            """)
            self._create_schema(con)
            count = 0
            for file_path in store.iter_markdown_files():
                try:
                    record = store.parse(file_path.relative_to(store.vault))
                except Exception:
                    continue
                self._insert_record(con, record)
                count += 1
        return count

    def search(self, query: str, project: str | None = None, memory_types: Iterable[str] | None = None,
               tags: Iterable[str] | None = None, limit: int = 10, weights: dict | None = None) -> list[SearchResult]:
        if not self.path.exists():
            return []
        clauses, values = [], []
        if project:
            clauses.append("r.project = ?"); values.append(project)
        if memory_types:
            types = list(memory_types); clauses.append("r.type IN (%s)" % ",".join("?" * len(types))); values.extend(types)
        terms = normalize_fts_literal_query(query)
        if not terms:
            return []
        where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
        sql = """SELECT r.*, bm25(records_fts) AS rank, snippet(records_fts, 2, '', '', '…', 20) AS snippet
                 FROM records_fts JOIN records r ON r.id = records_fts.id
                 WHERE records_fts MATCH ?""" + (" AND " + " AND ".join(clauses) if clauses else "") + " ORDER BY rank LIMIT ?"
        with self.connection() as con:
            rows = con.execute(sql, [terms, *values, max(limit * 4, limit)]).fetchall()
        wanted_tags = set(tags or [])
        results = []
        for row in rows:
            row_tags = set(json.loads(row["tags"]))
            if wanted_tags and not wanted_tags.issubset(row_tags):
                continue
            # FTS ranks are lower-is-better. Supplementary values are configurable,
            # documented and intentionally small so lexical relevance remains primary.
            weights = weights or {}
            lexical = 1.0 / (1.0 + abs(float(row["rank"])))
            try: age_days = max(0, (date.today() - date.fromisoformat(str(row["updated"]))).days)
            except ValueError: age_days = 3650
            recency = 1.0 / (1.0 + age_days / 30.0)
            score = round(lexical * weights.get("lexical", 1.0) + recency * weights.get("recency", .10)
                + (weights.get("project", .20) if project and row["project"] == project else 0.0)
                + weights.get("type", {}).get(row["type"], 0.0), 6)
            metadata = json.loads(row["metadata"])
            results.append(SearchResult(row["id"], row["path"], row["title"], row["type"], score,
                row["snippet"] or row["body"][:240], row["updated"],
                {key: metadata.get(key) for key in ("source_type", "source_agent", "source_reference", "confidence", "verification_status")}))
            if len(results) >= limit:
                break
        return sorted(results, key=lambda item: (-item.score, item.id))


class EmbeddingProvider:
    """Optional future interface; MVP does not require embeddings."""
    def embed(self, texts: list[str]) -> list[list[float]]: raise NotImplementedError


class VectorIndex:
    def search(self, vector: list[float], limit: int) -> list[tuple[str, float]]: raise NotImplementedError


class HybridRetriever:
    def __init__(self, lexical: SQLiteIndex, embeddings: EmbeddingProvider | None = None, vectors: VectorIndex | None = None):
        self.lexical, self.embeddings, self.vectors = lexical, embeddings, vectors
