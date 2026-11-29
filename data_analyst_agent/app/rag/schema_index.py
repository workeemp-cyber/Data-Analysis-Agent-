"""
ChromaDB Schema Intelligence, Business Glossary, and Verified SQL RAG Module.

Design goals:
- Indexes table names, column names/types, PK/FK constraints, table & column
  descriptions, and sample records into a per-source ChromaDB collection.
- Indexes business glossary definitions from `config/glossary.yaml` and verified
  question-to-SQL pairs from `config/verified_sql.yaml`.
- Uses an offline-safe, deterministic 384-d L2-normalized multi-scale text
  embedding function (splitting camelCase/snake_case tokens, word unigrams/bigrams,
  and char trigrams) PLUS lexical re-ranking so vector retrieval works reliably
  in <15 ms without external model downloads, while scaling cleanly to 50+ tables.
"""

from __future__ import annotations

import hashlib
import math
import re
from typing import Any

import chromadb
from chromadb.api.types import Documents, EmbeddingFunction, Embeddings

from app.models.schemas import DatabaseSchema, RetrievedContext, TableSchema
from app.utils.config import (
    Settings,
    get_settings,
    load_glossary,
    load_verified_examples,
)
from app.utils.logging import get_logger

logger = get_logger(__name__)

_TOKEN_RE = re.compile(r"[a-zA-Z0-9]+")


def _tokenize_for_embedding(text: str) -> list[str]:
    """Split camelCase, snake_case, and words into normalized semantic tokens."""
    expanded = re.sub(r"([a-z])([A-Z])", r"\1 \2", text)
    expanded = expanded.replace("_", " ").replace("-", " ").replace(".", " ")
    words = [w.lower() for w in _TOKEN_RE.findall(expanded)]
    tokens: list[str] = []
    tokens.extend(words)
    # Word bigrams help match phrases like "active customer" or "order value"
    for i in range(len(words) - 1):
        tokens.append(f"{words[i]}_{words[i + 1]}")
    # Char trigrams handle morphological variations ("cancelled" vs "cancel")
    for w in words:
        if len(w) >= 4:
            for j in range(len(w) - 2):
                tokens.append(f"~{w[j:j + 3]}")
    return tokens


class LocalSemanticEmbeddingFunction(EmbeddingFunction[Documents]):
    """Deterministic, zero-network 384-dimensional feature-hashed embedding function."""

    def __init__(self, dim: int = 384) -> None:
        self.dim = dim

    @staticmethod
    def name() -> str:
        return "local_semantic_384"

    def get_config(self) -> dict[str, Any]:
        return {"dim": self.dim}

    @staticmethod
    def build_from_config(config: dict[str, Any]) -> "LocalSemanticEmbeddingFunction":
        return LocalSemanticEmbeddingFunction(dim=int(config.get("dim", 384)))

    def __call__(self, input: Documents) -> Embeddings:
        vectors: Embeddings = []
        for doc in input:
            vec = [0.0] * self.dim
            tokens = _tokenize_for_embedding(doc or "")
            if not tokens:
                vec[0] = 1.0
                vectors.append(vec)
                continue
            for tok in tokens:
                digest = hashlib.blake2b(tok.encode("utf-8"), digest_size=8).digest()
                h = int.from_bytes(digest, "little")
                idx = h % self.dim
                sign = 1.0 if ((h >> 17) & 1) == 0 else -1.0
                weight = 1.6 if "_" in tok else (0.5 if tok.startswith("~") else 1.2)
                vec[idx] += sign * weight
            norm = math.sqrt(sum(v * v for v in vec)) or 1.0
            vectors.append([v / norm for v in vec])
        return vectors


def _lexical_overlap_score(query: str, text: str) -> float:
    """Lightweight keyword overlap score for hybrid re-ranking."""
    q_words = set(_TOKEN_RE.findall(query.lower().replace("_", " ")))
    t_words = set(_TOKEN_RE.findall(text.lower().replace("_", " ")))
    if not q_words or not t_words:
        return 0.0
    return len(q_words & t_words) / len(q_words)


def format_table_document(table: TableSchema) -> str:
    """Serialize a TableSchema into a compact, informative chunk for vector indexing."""
    col_lines: list[str] = []
    for col in table.columns:
        flags: list[str] = []
        if col.primary_key:
            flags.append("PK")
        if col.foreign_keys:
            flags.append(f"FK->{','.join(col.foreign_keys)}")
        flag_str = f" [{' '.join(flags)}]" if flags else ""
        desc_str = f" - {col.description}" if col.description else ""
        col_lines.append(f"  - {col.name} ({col.data_type}){flag_str}{desc_str}")

    sample_lines: list[str] = []
    for row in table.sample_rows[:2]:
        compact = {k: (str(v)[:40] if v is not None else None) for k, v in list(row.items())[:8]}
        sample_lines.append(f"  {compact}")

    header = f"Table: {table.table_name}"
    if table.row_count is not None:
        header += f" (rows: {table.row_count})"
    if table.description:
        header += f"\nDescription: {table.description}"

    return "\n".join(
        [
            header,
            "Columns:",
            *col_lines,
            *(["Sample rows:", *sample_lines] if sample_lines else []),
        ]
    )


class SchemaRAGIndex:
    """ChromaDB-backed retrieval layer for schemas, business glossary, and verified SQL."""

    def __init__(
        self,
        settings: Settings | None = None,
        in_memory: bool = False,
    ) -> None:
        self.settings = settings or get_settings()
        self._embed_fn = LocalSemanticEmbeddingFunction()
        if in_memory:
            self._client = chromadb.EphemeralClient()
        else:
            persist_dir = self.settings.resolve_path(self.settings.rag.persist_directory)
            persist_dir.mkdir(parents=True, exist_ok=True)
            self._client = chromadb.PersistentClient(path=str(persist_dir))
        self._prefix = self.settings.rag.collection_prefix
        self._indexed_sources: dict[str, str] = {}
        self.index_glossary()
        self.index_verified_examples()

    def _get_or_replace_collection(self, name: str):
        """Recreate a ChromaDB collection cleanly whenever schemas or glossary entries refresh."""
        safe_name = re.sub(r"[^a-zA-Z0-9_-]", "_", name)[:60]
        try:
            self._client.delete_collection(safe_name)
        except Exception:
            pass
        return self._client.get_or_create_collection(
            name=safe_name,
            embedding_function=self._embed_fn,
            metadata={"hnsw:space": "cosine"},
        )

    def index_schema(self, schema: DatabaseSchema, force: bool = False) -> int:
        """Index all tables of a data source into its dedicated ChromaDB collection."""
        col_name = f"{self._prefix}_schema_{schema.source_id}"
        if not force and self._indexed_sources.get(schema.source_id) == schema.refreshed_at:
            return len(schema.tables)

        collection = self._get_or_replace_collection(col_name)
        if not schema.tables:
            self._indexed_sources[schema.source_id] = schema.refreshed_at
            return 0

        ids: list[str] = []
        docs: list[str] = []
        metadatas: list[dict[str, Any]] = []
        for table in schema.tables:
            ids.append(f"{schema.source_id}__{table.table_name}")
            docs.append(format_table_document(table))
            metadatas.append(
                {
                    "source_id": schema.source_id,
                    "table_name": table.table_name,
                    "row_count": int(table.row_count or 0),
                    "column_names": ", ".join(c.name for c in table.columns),
                }
            )

        collection.add(ids=ids, documents=docs, metadatas=metadatas)
        self._indexed_sources[schema.source_id] = schema.refreshed_at
        logger.info("Indexed %d tables for source '%s' into ChromaDB", len(ids), schema.source_id)
        return len(ids)

    def index_glossary(self) -> int:
        """Index business glossary entries from config/glossary.yaml."""
        terms = load_glossary()
        collection = self._get_or_replace_collection(f"{self._prefix}_glossary")
        if not terms:
            return 0

        ids: list[str] = []
        docs: list[str] = []
        metadatas: list[dict[str, Any]] = []
        for idx, item in enumerate(terms):
            term = str(item.get("term", f"term_{idx}"))
            definition = str(item.get("definition", ""))
            sql_rule = str(item.get("sql_rule", ""))
            synonyms = ", ".join(item.get("synonyms", []))
            related = ", ".join(item.get("related_tables", []))
            doc = (
                f"Term: {term}\n"
                f"Synonyms: {synonyms}\n"
                f"Definition: {definition}\n"
                f"SQL Rule: {sql_rule}\n"
                f"Related Tables: {related}"
            )
            ids.append(f"glossary_{idx}_{re.sub(r'[^a-zA-Z0-9_]', '_', term.lower())}")
            docs.append(doc)
            metadatas.append(
                {
                    "term": term,
                    "definition": definition,
                    "sql_rule": sql_rule,
                    "related_tables": related,
                    "synonyms": synonyms,
                }
            )
        collection.add(ids=ids, documents=docs, metadatas=metadatas)
        return len(ids)

    def index_verified_examples(self) -> int:
        """Index verified question-to-SQL pairs from config/verified_sql.yaml."""
        examples = load_verified_examples()
        collection = self._get_or_replace_collection(f"{self._prefix}_examples")
        if not examples:
            return 0

        ids: list[str] = []
        docs: list[str] = []
        metadatas: list[dict[str, Any]] = []
        for idx, item in enumerate(examples):
            ex_id = str(item.get("id", f"ex_{idx}"))
            question = str(item.get("question", ""))
            sql = str(item.get("sql", "")).strip()
            tables = [str(t) for t in item.get("tables", [])]
            notes = str(item.get("notes", ""))
            doc = f"Question: {question}\nTables: {', '.join(tables)}\nNotes: {notes}\nSQL: {sql}"
            ids.append(ex_id)
            docs.append(doc)
            metadatas.append(
                {
                    "question": question,
                    "sql": sql,
                    "tables": ",".join(tables),
                    "notes": notes,
                }
            )
        collection.add(ids=ids, documents=docs, metadatas=metadatas)
        return len(ids)

    def _retrieve_tables(self, query: str, schema: DatabaseSchema, k_tables: int) -> list[dict[str, Any]]:
        """Rank schema tables via vector + lexical score, then append direct FK neighbors."""
        if not schema.tables:
            return []

        col_name = re.sub(r"[^a-zA-Z0-9_-]", "_", f"{self._prefix}_schema_{schema.source_id}")[:60]
        tbl_col = self._client.get_collection(name=col_name, embedding_function=self._embed_fn)
        n_fetch = min(max(k_tables * 2, k_tables), len(schema.tables))
        res = tbl_col.query(query_texts=[query], n_results=n_fetch)

        docs = (res.get("documents") or [[]])[0]
        metas = (res.get("metadatas") or [[]])[0]
        dists = (res.get("distances") or [[]])[0]
        scored = []
        for doc, meta, dist in zip(docs, metas, dists):
            score = 0.65 * max(0.0, 1.0 - float(dist)) + 0.35 * _lexical_overlap_score(query, doc)
            scored.append(
                (
                    score,
                    {
                        "table_name": meta.get("table_name", ""),
                        "row_count": meta.get("row_count", 0),
                        "score": round(score, 4),
                        "document": doc,
                    },
                )
            )
        scored.sort(key=lambda item: item[0], reverse=True)
        selected = [item[1] for item in scored[:k_tables]]

        # Include directly referenced FK partner tables when budget allows so joins stay valid
        selected_names = {t["table_name"] for t in selected}
        table_map = {t.table_name: t for t in schema.tables}
        for entry in list(selected):
            table_obj = table_map.get(entry["table_name"])
            if not table_obj:
                continue
            for col in table_obj.columns:
                for fk in col.foreign_keys:
                    ref_tbl = fk.split(".")[0]
                    if ref_tbl in table_map and ref_tbl not in selected_names and len(selected) < k_tables + 2:
                        selected_names.add(ref_tbl)
                        selected.append(
                            {
                                "table_name": ref_tbl,
                                "row_count": int(table_map[ref_tbl].row_count or 0),
                                "score": 0.5,
                                "document": format_table_document(table_map[ref_tbl]),
                            }
                        )
        return selected

    def _retrieve_glossary(self, query: str, k_glossary: int) -> list[dict[str, Any]]:
        """Retrieve relevant business metric definitions with exact term/synonym boost."""
        try:
            g_col = self._client.get_collection(name=f"{self._prefix}_glossary", embedding_function=self._embed_fn)
            g_count = g_col.count()
            if g_count == 0:
                return []

            res = g_col.query(query_texts=[query], n_results=min(k_glossary * 2, g_count))
            docs = (res.get("documents") or [[]])[0]
            metas = (res.get("metadatas") or [[]])[0]
            dists = (res.get("distances") or [[]])[0]
            q_lower = query.lower()
            scored = []
            for doc, meta, dist in zip(docs, metas, dists):
                vec_sim = max(0.0, 1.0 - float(dist))
                lex = _lexical_overlap_score(query, doc)
                term_name = str(meta.get("term", "")).lower()
                syns = [s.strip().lower() for s in str(meta.get("synonyms", "")).split(",") if s.strip()]
                exact_boost = 0.35 if (term_name and term_name in q_lower) else (0.25 if any(s in q_lower for s in syns) else 0.0)
                score = 0.50 * vec_sim + 0.35 * lex + exact_boost
                if score >= 0.12 or len(scored) < 2:
                    scored.append(
                        (
                            score,
                            {
                                "term": meta.get("term", ""),
                                "definition": meta.get("definition", ""),
                                "sql_rule": meta.get("sql_rule", ""),
                                "related_tables": meta.get("related_tables", ""),
                                "score": round(score, 4),
                            },
                        )
                    )
            scored.sort(key=lambda item: item[0], reverse=True)
            return [item[1] for item in scored[:k_glossary]]
        except Exception as exc:
            logger.debug("Glossary retrieval skipped: %s", exc)
            return []

    def _retrieve_examples(
        self,
        query: str,
        available_table_names: set[str],
        k_examples: int,
    ) -> list[dict[str, Any]]:
        """Retrieve verified SQL examples whose tables exist in the active data source."""
        try:
            e_col = self._client.get_collection(name=f"{self._prefix}_examples", embedding_function=self._embed_fn)
            e_count = e_col.count()
            if e_count == 0:
                return []

            res = e_col.query(query_texts=[query], n_results=min(e_count, 8))
            metas = (res.get("metadatas") or [[]])[0]
            dists = (res.get("distances") or [[]])[0]
            scored = []
            for meta, dist in zip(metas, dists):
                ex_tables = {t.strip().lower() for t in str(meta.get("tables", "")).split(",") if t.strip()}
                if ex_tables and not ex_tables.issubset(available_table_names):
                    continue
                score = 0.55 * max(0.0, 1.0 - float(dist)) + 0.45 * _lexical_overlap_score(query, str(meta.get("question", "")))
                scored.append(
                    (
                        score,
                        {
                            "question": meta.get("question", ""),
                            "sql": meta.get("sql", ""),
                            "notes": meta.get("notes", ""),
                            "score": round(score, 4),
                        },
                    )
                )
            scored.sort(key=lambda item: item[0], reverse=True)
            return [item[1] for item in scored[:k_examples]]
        except Exception as exc:
            logger.debug("Example SQL retrieval skipped: %s", exc)
            return []

    def retrieve(
        self,
        query: str,
        schema: DatabaseSchema,
        top_k_tables: int | None = None,
        top_k_glossary: int | None = None,
        top_k_examples: int | None = None,
    ) -> RetrievedContext:
        """Retrieve relevant tables, glossary rules, and compatible verified SQL examples."""
        self.index_schema(schema, force=False)
        k_tables = top_k_tables or self.settings.rag.top_k_tables
        k_glossary = top_k_glossary or self.settings.rag.top_k_glossary
        k_examples = top_k_examples or self.settings.rag.top_k_examples
        available_tables = {t.table_name.lower() for t in schema.tables}

        return RetrievedContext(
            tables=self._retrieve_tables(query, schema, k_tables),
            glossary_terms=self._retrieve_glossary(query, k_glossary),
            sql_examples=self._retrieve_examples(query, available_tables, k_examples),
        )


_rag_index: SchemaRAGIndex | None = None


def get_schema_rag_index() -> SchemaRAGIndex:
    """Return the singleton ChromaDB SchemaRAGIndex instance."""
    global _rag_index
    if _rag_index is None:
        _rag_index = SchemaRAGIndex()
    return _rag_index
