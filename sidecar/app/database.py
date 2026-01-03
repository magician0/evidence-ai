"""
SQLite database layer for Evidence Sidecar.
Stores document Merkle roots, chunk hashes, and query audit logs.
"""
import sqlite3
import json
import asyncio
from datetime import datetime
from pathlib import Path
from typing import Optional
from dataclasses import dataclass, asdict

from config import settings


# Schema version for migrations
SCHEMA_VERSION = 1


@dataclass
class Document:
    """Represents an indexed document with Merkle root."""
    doc_id: Optional[int]
    filename: str
    workspace: str
    sha256: str  # Hash of entire document content
    merkle_root: str  # Root of chunk Merkle tree
    chunk_count: int
    created_at: str
    full_text: Optional[str] = None  # Full normalized text for containment verification
    
    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class Chunk:
    """Represents a document chunk with hash and location."""
    chunk_id: Optional[int]
    doc_id: int
    chunk_index: int
    sha256: str  # Hash of normalized chunk text
    text_preview: str  # First 200 chars for debugging
    locator_json: str  # JSON: {"page": 3, "paragraph": 2}
    
    def to_dict(self) -> dict:
        return asdict(self)
    
    @property
    def locator(self) -> dict:
        return json.loads(self.locator_json) if self.locator_json else {}


@dataclass
class Run:
    """Represents a chat query run for audit trail."""
    run_id: Optional[int]
    query_hash: str  # Hash of the user query
    query_preview: str  # First 200 chars of query
    retrieved_chunks_json: str  # JSON list of chunk IDs
    scan_score: str  # LOW, MED, HIGH, CRITICAL
    verified: bool  # All chunks verified against Merkle tree
    merkle_root_snapshot: str  # JSON of doc_id -> merkle_root at query time
    created_at: str
    
    def to_dict(self) -> dict:
        return asdict(self)


class Database:
    """SQLite database wrapper with async-compatible interface."""
    
    def __init__(self, db_path: str = None):
        self.db_path = db_path or settings.sidecar_db
        self._ensure_directory()
        self._init_schema()
        self._migrate_schema()
    
    def _ensure_directory(self):
        """Create parent directory if it doesn't exist."""
        Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
    
    def _get_connection(self) -> sqlite3.Connection:
        """Get a new database connection."""
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn
    
    def _init_schema(self):
        """Initialize database schema."""
        with self._get_connection() as conn:
            conn.executescript("""
                -- Documents table: stores Merkle roots per document
                CREATE TABLE IF NOT EXISTS documents (
                    doc_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    filename TEXT NOT NULL,
                    workspace TEXT NOT NULL,
                    sha256 TEXT NOT NULL,
                    merkle_root TEXT NOT NULL,
                    chunk_count INTEGER NOT NULL,
                    created_at TEXT NOT NULL,
                    full_text TEXT,
                    UNIQUE(workspace, filename, sha256)
                );
                
                -- Chunks table: stores individual chunk hashes
                CREATE TABLE IF NOT EXISTS chunks (
                    chunk_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    doc_id INTEGER NOT NULL,
                    chunk_index INTEGER NOT NULL,
                    sha256 TEXT NOT NULL,
                    text_preview TEXT,
                    locator_json TEXT,
                    FOREIGN KEY (doc_id) REFERENCES documents(doc_id) ON DELETE CASCADE,
                    UNIQUE(doc_id, chunk_index)
                );
                
                -- Runs table: audit log of chat queries
                CREATE TABLE IF NOT EXISTS runs (
                    run_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    query_hash TEXT NOT NULL,
                    query_preview TEXT,
                    retrieved_chunks_json TEXT,
                    scan_score TEXT NOT NULL,
                    verified INTEGER NOT NULL DEFAULT 0,
                    merkle_root_snapshot TEXT,
                    created_at TEXT NOT NULL
                );
                
                -- Indexes for fast lookups
                CREATE INDEX IF NOT EXISTS idx_documents_workspace ON documents(workspace);
                CREATE INDEX IF NOT EXISTS idx_documents_sha256 ON documents(sha256);
                CREATE INDEX IF NOT EXISTS idx_chunks_doc_id ON chunks(doc_id);
                CREATE INDEX IF NOT EXISTS idx_chunks_sha256 ON chunks(sha256);
                CREATE INDEX IF NOT EXISTS idx_runs_created_at ON runs(created_at);
                
                -- Schema version tracking
                CREATE TABLE IF NOT EXISTS schema_version (
                    version INTEGER PRIMARY KEY
                );
                
                INSERT OR IGNORE INTO schema_version (version) VALUES (1);
            """)
            conn.commit()
            
    def _migrate_schema(self):
        """Perform schema migrations."""
        with self._get_connection() as conn:
            # Check if full_text column exists in documents
            cursor = conn.execute("PRAGMA table_info(documents)")
            columns = [col['name'] for col in cursor.fetchall()]
            
            if 'full_text' not in columns:
                conn.execute("ALTER TABLE documents ADD COLUMN full_text TEXT")
                conn.commit()
    
    # ==================== Document Operations ====================
    
    def insert_document(self, doc: Document) -> int:
        """Insert a new document and return its ID."""
        with self._get_connection() as conn:
            cursor = conn.execute("""
                INSERT INTO documents (filename, workspace, sha256, merkle_root, chunk_count, created_at, full_text)
                VALUES (?, ?, ?, ?, ?, ?, ?)
            """, (doc.filename, doc.workspace, doc.sha256, doc.merkle_root, doc.chunk_count, doc.created_at, doc.full_text))
            conn.commit()
            return cursor.lastrowid
    
    def get_document(self, doc_id: int) -> Optional[Document]:
        """Get a document by ID."""
        with self._get_connection() as conn:
            row = conn.execute("SELECT * FROM documents WHERE doc_id = ?", (doc_id,)).fetchone()
            if row:
                return Document(**dict(row))
            return None
    
    def get_document_by_hash(self, sha256: str) -> Optional[Document]:
        """Get a document by its content hash."""
        with self._get_connection() as conn:
            row = conn.execute("SELECT * FROM documents WHERE sha256 = ?", (sha256,)).fetchone()
            if row:
                return Document(**dict(row))
            return None
    
    def get_documents_by_workspace(self, workspace: str) -> list[Document]:
        """Get all documents in a workspace."""
        with self._get_connection() as conn:
            rows = conn.execute(
                "SELECT * FROM documents WHERE workspace = ? ORDER BY created_at DESC",
                (workspace,)
            ).fetchall()
            return [Document(**dict(row)) for row in rows]
    
    def list_documents(self, limit: int = 100) -> list[Document]:
        """List all documents."""
        with self._get_connection() as conn:
            rows = conn.execute(
                "SELECT * FROM documents ORDER BY created_at DESC LIMIT ?",
                (limit,)
            ).fetchall()
            return [Document(**dict(row)) for row in rows]
    
    def get_document_by_filename(self, filename: str) -> Optional[Document]:
        """Get a document by its filename."""
        with self._get_connection() as conn:
            row = conn.execute("SELECT * FROM documents WHERE filename = ?", (filename,)).fetchone()
            if row:
                return Document(**dict(row))
            return None
    
    # ==================== Chunk Operations ====================
    
    def insert_chunks(self, chunks: list[Chunk]) -> list[int]:
        """Insert multiple chunks and return their IDs."""
        with self._get_connection() as conn:
            ids = []
            for chunk in chunks:
                cursor = conn.execute("""
                    INSERT INTO chunks (doc_id, chunk_index, sha256, text_preview, locator_json)
                    VALUES (?, ?, ?, ?, ?)
                """, (chunk.doc_id, chunk.chunk_index, chunk.sha256, chunk.text_preview, chunk.locator_json))
                ids.append(cursor.lastrowid)
            conn.commit()
            return ids
    
    def get_chunks_by_document(self, doc_id: int) -> list[Chunk]:
        """Get all chunks for a document."""
        with self._get_connection() as conn:
            rows = conn.execute(
                "SELECT * FROM chunks WHERE doc_id = ? ORDER BY chunk_index",
                (doc_id,)
            ).fetchall()
            return [Chunk(**dict(row)) for row in rows]
    
    def get_chunk_by_hash(self, sha256: str) -> Optional[Chunk]:
        """Get a chunk by its content hash."""
        with self._get_connection() as conn:
            row = conn.execute("SELECT * FROM chunks WHERE sha256 = ?", (sha256,)).fetchone()
            if row:
                return Chunk(**dict(row))
            return None
    
    def verify_chunk_exists(self, sha256: str) -> bool:
        """Check if a chunk with given hash exists."""
        with self._get_connection() as conn:
            row = conn.execute("SELECT 1 FROM chunks WHERE sha256 = ?", (sha256,)).fetchone()
            return row is not None
    
    # ==================== Run Operations ====================
    
    def insert_run(self, run: Run) -> int:
        """Insert a run and return its ID."""
        with self._get_connection() as conn:
            cursor = conn.execute("""
                INSERT INTO runs (query_hash, query_preview, retrieved_chunks_json, scan_score, verified, merkle_root_snapshot, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
            """, (run.query_hash, run.query_preview, run.retrieved_chunks_json, run.scan_score, 
                  1 if run.verified else 0, run.merkle_root_snapshot, run.created_at))
            conn.commit()
            return cursor.lastrowid
            
    def update_run(self, run: Run):
        """Update an existing run."""
        if not run.run_id:
            raise ValueError("Run ID is required for update")
            
        with self._get_connection() as conn:
            conn.execute("""
                UPDATE runs
                SET query_hash = ?,
                    query_preview = ?,
                    retrieved_chunks_json = ?,
                    scan_score = ?,
                    verified = ?,
                    merkle_root_snapshot = ?
                WHERE run_id = ?
            """, (run.query_hash, run.query_preview, run.retrieved_chunks_json, 
                  run.scan_score, 1 if run.verified else 0, run.merkle_root_snapshot, run.run_id))
            conn.commit()
    
    def get_run(self, run_id: int) -> Optional[Run]:
        """Get a run by ID."""
        with self._get_connection() as conn:
            row = conn.execute("SELECT * FROM runs WHERE run_id = ?", (run_id,)).fetchone()
            if row:
                data = dict(row)
                data['verified'] = bool(data['verified'])
                return Run(**data)
            return None
    
    def list_runs(self, limit: int = 100) -> list[Run]:
        """List recent runs."""
        with self._get_connection() as conn:
            rows = conn.execute(
                "SELECT * FROM runs ORDER BY created_at DESC LIMIT ?",
                (limit,)
            ).fetchall()
            runs = []
            for row in rows:
                data = dict(row)
                data['verified'] = bool(data['verified'])
                runs.append(Run(**data))
            return runs


# Global database instance (lazy initialization)
_db: Optional[Database] = None


def get_db() -> Database:
    """Get the global database instance."""
    global _db
    if _db is None:
        _db = Database()
    return _db
