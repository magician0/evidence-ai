"""
Chat proxy with Merkle verification and quote cards.
Intercepts chat requests, verifies retrieved chunks, and generates quote cards.
"""
import json
import hashlib
import httpx
from datetime import datetime
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from config import settings
from database import get_db, Run
from merkle import hash_text, normalize_text
from scanner import scan_and_sanitize, get_guardrail_prefix, RiskLevel
from quote_cards import generate_quote_cards

router = APIRouter(tags=["chat"])


def hash_query(query: str) -> str:
    """Hash a query for audit logging."""
    return hashlib.sha256(query.encode("utf-8")).hexdigest()


async def forward_chat(path: str, payload: dict, headers: dict = None) -> dict:
    """Forward chat request to AnythingLLM."""
    url = f"{settings.anythingllm_base}{path}"
    
    # Forward specific headers like Authorization, Cookie for UI session
    fwd_headers = {}
    if headers:
        for k, v in headers.items():
            if k.lower() in ["authorization", "cookie", "user-agent", "accept"]:
                fwd_headers[k] = v
            
    async with httpx.AsyncClient(timeout=300.0) as client:
        response = await client.post(url, json=payload, headers=fwd_headers)
        
        if response.headers.get("content-type", "").startswith("application/json"):
            return response.json()
        return {"raw": response.text}


def extract_context_from_payload(payload: dict) -> str:
    """Extract context/documents from chat payload for scanning."""
    context_parts = []
    
    # Check various possible context locations
    if "context" in payload:
        context_parts.append(str(payload["context"]))
    if "documents" in payload:
        context_parts.append(str(payload["documents"]))
    if "sources" in payload:
        context_parts.append(str(payload["sources"]))
    if "message" in payload:
        context_parts.append(str(payload["message"]))
    if "prompt" in payload:
        context_parts.append(str(payload["prompt"]))
    
    return "\n".join(context_parts)


def extract_sources_from_response(response: dict) -> list[dict]:
    """
    Extract source/citation information from AnythingLLM response.
    Returns list of source objects with text and metadata.
    """
    sources = []
    
    # AnythingLLM may return sources in different formats
    if "sources" in response:
        for source in response["sources"]:
            if isinstance(source, dict):
                sources.append({
                    "text": source.get("text", source.get("content", source.get("pageContent", ""))),
                    "title": source.get("title", source.get("name", "Unknown")),
                    "metadata": source.get("metadata", {})
                })
            elif isinstance(source, str):
                sources.append({"text": source, "title": "Unknown", "metadata": {}})
    
    if "context" in response and isinstance(response["context"], list):
        for ctx in response["context"]:
            if isinstance(ctx, dict):
                sources.append({
                    "text": ctx.get("text", ctx.get("content", "")),
                    "title": ctx.get("title", "Unknown"),
                    "metadata": ctx.get("metadata", {})
                })
    
    return sources


def verify_sources(sources: list[dict]) -> dict:
    """
    Verify sources against our stored chunk hashes.
    Returns verification status for each source.
    """
    db = get_db()
    verified_count = 0
    unverified_count = 0
    tampered_count = 0
    
    source_statuses = []
    
    for source in sources:
        text = source.get("text", "")
        if not text:
            source_statuses.append({"status": "empty", "badge": "⚠️"})
            unverified_count += 1
            continue
        
        # Compute hash of source text
        source_hash = hash_text(text)
        
        # Check if we have this chunk in our database
        chunk = db.get_chunk_by_hash(source_hash)
        
        if chunk:
            source_statuses.append({
                "status": "verified",
                "badge": "✅",
                "doc_id": chunk.doc_id,
                "chunk_index": chunk.chunk_index
            })
            verified_count += 1
        else:
            # Fallback: Containment Verification (Substring Check) for differently chunked docs
            # This handles the case where AnythingLLM chunks differently than we do
            is_contained = False
            title = source.get("title", "")
            if title:
                doc = db.get_document_by_filename(title)
                if doc and doc.full_text:
                    norm_source = normalize_text(text)
                    norm_doc = normalize_text(doc.full_text)
                    if norm_source in norm_doc:
                        source_statuses.append({
                             "status": "verified (containment)",
                             "badge": "✅",
                             "doc_id": doc.doc_id,
                             "chunk_index": -1  # Validated via containment
                        })
                        verified_count += 1
                        is_contained = True
            
            if not is_contained:
                # Chunk not found - could be unindexed or tampered
                source_statuses.append({
                    "status": "unverified",
                    "badge": "⚠️",
                    "computed_hash": source_hash[:16] + "..."
                })
                unverified_count += 1
    
    return {
        "verified": verified_count,
        "unverified": unverified_count,
        "tampered": tampered_count,
        "total": len(sources),
        "all_verified": unverified_count == 0 and tampered_count == 0,
        "source_statuses": source_statuses
    }


from quote_cards import generate_quote_cards, format_quote_cards_markdown

@router.post("/api/workspace/{slug}/stream-chat")
async def stream_chat_proxy(request: Request, slug: str):
    """
    Handle streaming chat requests from AnythingLLM.
    
    Since streaming responses can't be easily modified, we:
    1. Scan the incoming query for injection
    2. Log the request
    3. Pass through to AnythingLLM (streaming response goes directly to client)
    """
    from fastapi.responses import StreamingResponse
    
    payload = await request.json()
    
    # Extract query
    query = payload.get("message", payload.get("prompt", payload.get("query", "")))
    
    # Scan query for injection attempts
    query_scan = scan_and_sanitize(query)
    
    # Block if risk is too high
    if query_scan.blocked:
        return JSONResponse(content={
            "type": "textResponse",
            "textResponse": "Request blocked due to detected prompt injection patterns.",
            "sources": [],
            "close": True,
            "_innovation": {
                "prompt_injection_risk": query_scan.to_dict(),
                "blocked": True
            }
        }, status_code=200)
    
    # Log the request
    # Capture Merkle state
    db = get_db()
    active_docs = db.list_documents()
    merkle_snapshot = {doc.filename: doc.merkle_root for doc in active_docs}
    
    run = Run(
        run_id=None,
        query_hash=hash_query(query),
        query_preview=query[:200],
        retrieved_chunks_json=json.dumps([]),
        scan_score=query_scan.risk.value,
        verified=False,  # Can't verify streaming responses easily
        merkle_root_snapshot=json.dumps(merkle_snapshot),
        created_at=datetime.utcnow().isoformat()
    )
    run_id = db.insert_run(run)
    run.run_id = run_id
    
    # Add guardrail if needed
    guardrail = get_guardrail_prefix(query_scan)
    if guardrail:
        if "systemPrompt" not in payload:
            payload["systemPrompt"] = guardrail
        else:
            payload["systemPrompt"] = guardrail + "\n\n" + payload.get("systemPrompt", "")
    
    # Forward to AnythingLLM and stream the response
    url = f"{settings.anythingllm_base}/api/workspace/{slug}/stream-chat"
    
    # 1. Verify sources immediately (they are in the request payload)
    context_text = extract_context_from_payload(payload)
    
    potential_sources = []
    # Try to find structured sources
    if "sources" in payload and isinstance(payload["sources"], list):
        potential_sources.extend(extract_sources_from_response(payload)) # Reuse this helper
    
    # Verify the sources
    verification_result = verify_sources(potential_sources)
    
    # Generate Quote Card Markdown
    quote_card_md = ""
    if verification_result["total"] > 0:
        # Generate card objects
        cards = generate_quote_cards(
            response={}, 
            sources=potential_sources, 
            verification=verification_result
        )
        
        # Format as markdown
        formatted_md = format_quote_cards_markdown(cards)
        
        if formatted_md:
            quote_card_md = "\n\n**Grounded by Evidence AI**\n\n" + formatted_md
            
            # Log the verification
            run.verified = verification_result["all_verified"]
            run.retrieved_chunks_json = json.dumps(verification_result["source_statuses"])
            db.update_run(run)

    async def stream_response():
        chunk_buffer = b""
        async with httpx.AsyncClient(timeout=300.0) as client:
            async with client.stream("POST", url, json=payload, headers=request.headers) as response:
                async for chunk in response.aiter_bytes():
                    # scan chunk for [DONE]
                    if b"[DONE]" in chunk:
                        # Split, yield pre-[DONE], keep [DONE] for end
                        parts = chunk.split(b"data: [DONE]")
                        if parts[0]:
                            yield parts[0]
                        # Discard/Hold result? We just won't yield [DONE] yet
                        continue
                    yield chunk
        
        # Append Quote Cards as a final event if we have them
        if quote_card_md:
            # We assume AnythingLLM accepts {"type": "textResponse", "textResponse": "..."} events
            # format: data: JSON\n\n
            event_data = {
                "type": "textResponse", 
                "textResponse": quote_card_md,
                "sources": [] # Keep sources empty to avoids duplicates if UI renders them
            }
            yield f"data: {json.dumps(event_data)}\n\n".encode("utf-8")
            
        # Finally yield [DONE]
        yield b"data: [DONE]\n\n"
    
    return StreamingResponse(
        stream_response(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Evidence-Run-Id": str(run_id),
            "X-Evidence-Scan-Score": query_scan.risk.value,
        }
    )


@router.post("/api/chat")
@router.post("/api/v1/chat")
@router.post("/api/v1/workspace/{slug}/chat")
@router.post("/api/workspace/{slug}/chat")
async def chat_proxy(request: Request, slug: str = None):
    """
    Intercept chat requests, scan for injection, verify sources, generate quote cards.
    
    Flow:
    1. Parse incoming request
    2. Scan query and context for prompt injection
    3. Add security guardrail if needed
    4. Forward to AnythingLLM
    5. Verify retrieved sources against Merkle-indexed chunks
    6. Generate quote cards with verification badges
    7. Return enhanced response
    """
    payload = await request.json()
    
    # Extract query
    query = payload.get("message", payload.get("prompt", payload.get("query", "")))
    
    # 1. Scan query for injection attempts
    query_scan = scan_and_sanitize(query)
    
    # 2. If context is provided, scan it too
    context = extract_context_from_payload(payload)
    context_scan = scan_and_sanitize(context) if context else None
    
    # Combine risk levels
    max_risk = query_scan.risk
    if context_scan and context_scan.risk > max_risk:
        max_risk = context_scan.risk
    
    # 3. Block if risk is too high
    if query_scan.blocked or (context_scan and context_scan.blocked):
        return JSONResponse(content={
            "response": "Request blocked due to detected prompt injection patterns.",
            "sources": [],
            "_innovation": {
                "prompt_injection_risk": {
                    "risk": max_risk.value,
                    "blocked": True,
                    "query_hits": [h.category for h in query_scan.hits],
                    "context_hits": [h.category for h in context_scan.hits] if context_scan else []
                },
                "quote_cards": [],
                "tamper_evidence": {"status": "blocked"}
            }
        }, status_code=200)
    
    # 4. Add guardrail if medium risk
    guardrail = get_guardrail_prefix(query_scan)
    if guardrail and "system" not in payload:
        payload["system"] = guardrail
    elif guardrail:
        payload["system"] = guardrail + "\n\n" + payload.get("system", "")
    
    # 5. Forward to AnythingLLM
    path = request.url.path
    response = await forward_chat(path, payload, headers=request.headers)
    
    # 6. Extract and verify sources
    sources = extract_sources_from_response(response)
    verification = verify_sources(sources)
    
    # 7. Generate quote cards
    quote_cards = generate_quote_cards(
        response=response,
        sources=sources,
        verification=verification
    )
    
    # 8. Create audit log entry
    db = get_db()
    # Capture Merkle state
    active_docs = db.list_documents()
    merkle_snapshot = {doc.filename: doc.merkle_root for doc in active_docs}

    run = Run(
        run_id=None,
        query_hash=hash_query(query),
        query_preview=query[:200],
        retrieved_chunks_json=json.dumps(verification["source_statuses"]),
        scan_score=max_risk.value,
        verified=verification["all_verified"],
        merkle_root_snapshot=json.dumps(merkle_snapshot),
        created_at=datetime.utcnow().isoformat()
    )
    run_id = db.insert_run(run)
    
    # 9. Enhance response with innovation layer
    response["_innovation"] = {
        "run_id": run_id,
        "prompt_injection_risk": {
            "risk": max_risk.value,
            "blocked": False,
            "warnings": query_scan.warnings + (context_scan.warnings if context_scan else [])
        },
        "tamper_evidence": {
            "verified": verification["verified"],
            "unverified": verification["unverified"],
            "all_verified": verification["all_verified"],
            "status": "✅ All sources verified" if verification["all_verified"] else "⚠️ Some sources unverified"
        },
        "quote_cards": quote_cards
    }
    
    return JSONResponse(content=response)


@router.get("/evidence/runs")
async def list_runs(limit: int = 100):
    """List recent chat runs for audit."""
    db = get_db()
    runs = db.list_runs(limit=limit)
    
    return {
        "runs": [run.to_dict() for run in runs],
        "count": len(runs)
    }


@router.get("/evidence/runs/{run_id}")
async def get_run(run_id: int):
    """Get detailed run information including quote cards."""
    db = get_db()
    run = db.get_run(run_id)
    
    if not run:
        return JSONResponse(content={"error": "Run not found"}, status_code=404)
    
    return {
        "run": run.to_dict()
    }


from pydantic import BaseModel

class VerifyTextRequest(BaseModel):
    text: str
    title: str


@router.post("/evidence/verify-text")
async def verify_text(request: VerifyTextRequest):
    """
    Verify if a text snippet is a verbatim match from a tamper-evident indexed document.
    Used by the 'evidence-verifier' AnythingLLM agent skill.
    """
    db = get_db()
    
    text = request.text
    title = request.title
    
    if not text or not title:
        return JSONResponse(content={
            "verified": False,
            "message": "Both 'text' and 'title' are required."
        }, status_code=400)
    
    # 1. Find the document by title
    doc = db.get_document_by_filename(title)
    
    if not doc:
        return {
            "verified": False,
            "message": f"Document '{title}' not found in the Merkle index."
        }
    
    if not doc.full_text:
        return {
            "verified": False,
            "message": f"Document '{title}' was indexed but has no stored full_text for containment check."
        }
    
    # 2. Normalize and check containment
    norm_text = normalize_text(text)
    norm_doc = normalize_text(doc.full_text)
    
    if norm_text in norm_doc:
        return {
            "verified": True,
            "message": f"The text is a verified verbatim match from '{title}'.",
            "doc_id": doc.doc_id,
            "merkle_root": doc.merkle_root
        }
    else:
        return {
            "verified": False,
            "message": f"The text was NOT found as a verbatim substring in '{title}'. It may have been altered or is not from this document."
        }

