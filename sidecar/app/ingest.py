"""
Document ingestion proxy.
Intercepts uploads to compute Merkle roots before forwarding to AnythingLLM.
"""
import json
import httpx
from datetime import datetime
from fastapi import APIRouter, Request, UploadFile, File, Form, HTTPException
from fastapi.responses import JSONResponse
from typing import Optional

from config import settings
from database import get_db, Document, Chunk
from merkle import hash_text, build_merkle_root, hash_bytes
from scanner import scan_text

router = APIRouter(tags=["ingest"])


async def forward_to_anythingllm(path: str, request: Request, files: dict = None, data: dict = None) -> httpx.Response:
    """Forward a request to AnythingLLM."""
    url = f"{settings.anythingllm_base}{path}"
    
    async with httpx.AsyncClient(timeout=300.0) as client:
        if files:
            # Multipart file upload
            return await client.post(url, files=files, data=data)
        else:
            # JSON request
            body = await request.json()
            return await client.post(url, json=body)


def extract_chunks_from_response(response_data: dict, filename: str) -> list[dict]:
    """
    Extract chunk information from AnythingLLM's response.
    This is a best-effort extraction as the format may vary.
    """
    chunks = []
    
    # AnythingLLM may return chunks in different formats
    if "documents" in response_data:
        for doc in response_data["documents"]:
            if "pageContent" in doc:
                chunks.append({
                    "text": doc["pageContent"],
                    "metadata": doc.get("metadata", {})
                })
    elif "chunks" in response_data:
        for chunk in response_data["chunks"]:
            chunks.append({
                "text": chunk.get("content", chunk.get("text", "")),
                "metadata": chunk.get("metadata", {})
            })
    
    return chunks


import threading

def _split_into_chunks(text: str, chunk_size: int = 1000) -> list[str]:
    """Split text into chunks at sentence boundaries."""
    if len(text) <= chunk_size:
        return [text]
    
    chunks = []
    current_chunk = ""
    sentences = text.replace('\n', ' ').split('. ')
    
    for sentence in sentences:
        sentence = sentence.strip()
        if not sentence:
            continue
        if len(current_chunk) + len(sentence) + 2 <= chunk_size:
            current_chunk += sentence + ". "
        else:
            if current_chunk:
                chunks.append(current_chunk.strip())
            current_chunk = sentence + ". "
    
    if current_chunk:
        chunks.append(current_chunk.strip())
    
    return chunks if chunks else [text]


def _sync_documents_internal() -> dict:
    """Sync documents from AnythingLLM storage into Merkle index."""
    import os
    import glob
    
    storage_path = settings.storage_mount
    docs_path = os.path.join(storage_path, "documents")
    
    if not os.path.exists(docs_path):
        return {"indexed": 0, "error": f"Storage not found: {docs_path}"}
    
    db = get_db()
    indexed_count = 0
    skipped_count = 0
    errors = []
    
    json_files = glob.glob(os.path.join(docs_path, "**/*.json"), recursive=True)
    
    for json_path in json_files:
        try:
            with open(json_path, 'r', encoding='utf-8') as f:
                doc_data = json.load(f)
            
            title = doc_data.get("title", os.path.basename(json_path))
            page_content = doc_data.get("pageContent", "")
            
            if not page_content:
                continue
            
            existing = db.get_document_by_filename(title)
            if existing:
                skipped_count += 1
                continue
            
            chunk_texts = _split_into_chunks(page_content, chunk_size=1000)
            merkle_root = build_merkle_root(chunk_texts)
            
            doc = Document(
                doc_id=None,
                filename=title,
                workspace="synced",
                sha256=hash_text(page_content),
                merkle_root=merkle_root,
                chunk_count=len(chunk_texts),
                created_at=datetime.utcnow().isoformat(),
                full_text=page_content
            )
            doc_id = db.insert_document(doc)
            
            db_chunks = []
            for i, chunk_text in enumerate(chunk_texts):
                scan_result = scan_text(chunk_text)
                chunk = Chunk(
                    chunk_id=None,
                    doc_id=doc_id,
                    chunk_index=i,
                    sha256=hash_text(chunk_text),
                    text_preview=chunk_text[:200],
                    locator_json=json.dumps({
                        "page": doc_data.get("pageNumber"),
                        "injection_risk": scan_result.risk.value
                    })
                )
                db_chunks.append(chunk)
            
            db.insert_chunks(db_chunks)
            indexed_count += 1
            
        except Exception as e:
            errors.append({"file": json_path, "error": str(e)})
    
    return {"indexed": indexed_count, "skipped": skipped_count, "errors": errors}


def _trigger_background_sync(delay_seconds: float = 5.0):
    """Trigger background sync after a delay."""
    def delayed_sync():
        import time
        time.sleep(delay_seconds)
        try:
            result = _sync_documents_internal()
            print(f"[Auto-Sync] Completed: {result}")
        except Exception as e:
            print(f"[Auto-Sync] Error: {e}")
    
    thread = threading.Thread(target=delayed_sync, daemon=True)
    thread.start()


@router.post("/api/v1/document/upload/{slug}")
@router.post("/api/v1/workspace/{slug}/upload")
@router.post("/api/v1/workspace/{slug}/upload-file")
@router.post("/api/document/upload/{slug}")
@router.post("/api/workspace/{slug}/upload")
@router.post("/api/workspace/{slug}/upload-file")
async def proxy_upload(
    slug: str,
    request: Request,
    file: UploadFile = File(...)
):
    """
    Intercept document upload, forward to AnythingLLM.
    Triggers auto-sync after 5 seconds to index the new document.
    """
    # Read file content
    content = await file.read()
    file_hash = hash_bytes(content)
    
    # Forward to AnythingLLM
    url = f"{settings.anythingllm_base}{request.url.path}"
    
    try:
        async with httpx.AsyncClient(timeout=300.0) as client:
            files = {"file": (file.filename, content, file.content_type)}
            response = await client.post(url, files=files)
            response_data = response.json() if response.headers.get("content-type", "").startswith("application/json") else {}
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Failed to forward to AnythingLLM: {str(e)}")
    
    # Trigger background sync after 5 seconds (gives AnythingLLM time to process)
    _trigger_background_sync(delay_seconds=5.0)
    
    response_data["_evidence"] = {
        "file_hash": file_hash,
        "auto_sync": True,
        "message": "Document will be auto-indexed in ~5 seconds"
    }
    
    return JSONResponse(content=response_data, status_code=response.status_code)


@router.post("/api/v1/workspace/{slug}/upload-link")
@router.post("/api/workspace/{slug}/upload-link")
async def proxy_upload_link(slug: str, request: Request):
    """
    Intercept link/URL uploads, forward to AnythingLLM for processing.
    Triggers auto-sync after 5 seconds to index the new document.
    """
    try:
        body = await request.json()
    except:
        body = {}
    
    # Forward to AnythingLLM
    url = f"{settings.anythingllm_base}{request.url.path}"
    
    try:
        async with httpx.AsyncClient(timeout=300.0) as client:
            response = await client.post(url, json=body)
            response_data = response.json() if response.headers.get("content-type", "").startswith("application/json") else {"raw": response.text}
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Failed to forward to AnythingLLM: {str(e)}")
    
    # Trigger background sync after 5 seconds (gives AnythingLLM time to process)
    _trigger_background_sync(delay_seconds=5.0)
    
    response_data["_evidence"] = {
        "auto_sync": True,
        "message": "Document will be auto-indexed in ~5 seconds"
    }
    
    return JSONResponse(content=response_data, status_code=response.status_code)


@router.post("/api/v1/document/create-folder/{slug}")
@router.post("/api/v1/workspace/{slug}/update-embeddings")
async def proxy_passthrough(slug: str, request: Request):
    """
    Pass through requests that don't need Merkle indexing.
    """
    try:
        body = await request.json()
    except:
        body = {}
    
    url = f"{settings.anythingllm_base}{request.url.path}"
    
    async with httpx.AsyncClient(timeout=300.0) as client:
        response = await client.post(url, json=body)
        
        if response.headers.get("content-type", "").startswith("application/json"):
            return JSONResponse(content=response.json(), status_code=response.status_code)
        return JSONResponse(content={"raw": response.text}, status_code=response.status_code)


@router.get("/evidence/documents")
async def list_documents(workspace: Optional[str] = None, limit: int = 100):
    """List all indexed documents with their Merkle roots."""
    db = get_db()
    
    if workspace:
        docs = db.get_documents_by_workspace(workspace)
    else:
        docs = db.list_documents(limit=limit)
    
    docs_list = [doc.to_dict() for doc in docs]
    for d in docs_list:
        if "full_text" in d:
             del d["full_text"]

    return {
        "documents": docs_list,
        "count": len(docs)
    }


@router.get("/evidence/documents/{doc_id}")
async def get_document(doc_id: int):
    """Get document details including all chunk hashes."""
    db = get_db()
    
    doc = db.get_document(doc_id)
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found")
    
    chunks = db.get_chunks_by_document(doc_id)
    
    return {
        "document": doc.to_dict(),
        "chunks": [
            {
                "index": c.chunk_index,
                "sha256": c.sha256,
                "preview": c.text_preview,
                "locator": c.locator
            }
            for c in chunks
        ]
    }


@router.post("/evidence/sync")
async def sync_documents():
    """
    Sync documents from AnythingLLM storage into our Merkle index.
    Calls the internal sync function.
    """
    result = _sync_documents_internal()
    if "error" in result:
        raise HTTPException(status_code=500, detail=result["error"])
    
    result["message"] = f"Synced {result['indexed']} new documents from AnythingLLM storage"
    return result
