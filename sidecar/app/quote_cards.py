"""
Quote cards generator.
Transforms AnythingLLM citations into audit-grade provenance cards.
"""
from dataclasses import dataclass, asdict
from typing import Optional

from config import settings
from merkle import hash_text


@dataclass
class QuoteCard:
    """
    A single quote card showing provenance for a citation.
    These are what judges/auditors will review.
    """
    source_doc: str       # "Q3_Report.pdf"
    location: str         # "Page 7, Paragraph 3"
    verbatim_quote: str   # Exact excerpt (max 500 chars)
    relevance: str        # Why this quote matters (1 line)
    verification: str     # "✅ Verified" | "⚠️ Unverified" | "❌ Tampered"
    chunk_hash: str       # For audit trail (truncated)
    
    def to_dict(self) -> dict:
        return asdict(self)


def _truncate_quote(text: str, max_length: int = None) -> str:
    """Truncate quote to max length with ellipsis."""
    max_len = max_length or settings.max_quote_length
    if len(text) <= max_len:
        return text
    return text[:max_len - 3] + "..."


def _format_location(metadata: dict) -> str:
    """Format location from metadata."""
    parts = []
    
    if metadata.get("page") or metadata.get("pageNumber"):
        page = metadata.get("page") or metadata.get("pageNumber")
        parts.append(f"Page {page}")
    
    if metadata.get("paragraph"):
        parts.append(f"Paragraph {metadata['paragraph']}")
    
    if metadata.get("loc"):
        loc = metadata["loc"]
        if isinstance(loc, dict):
            if "lines" in loc:
                parts.append(f"Lines {loc['lines']['from']}-{loc['lines']['to']}")
        elif isinstance(loc, str):
            parts.append(loc)
    
    if metadata.get("row"):
        parts.append(f"Row {metadata['row']}")
    
    if metadata.get("section"):
        parts.append(f"Section: {metadata['section']}")
    
    return ", ".join(parts) if parts else "Unknown location"


def _get_verification_badge(status: dict) -> str:
    """Get verification badge from status object."""
    return status.get("badge", "⚠️")


def _generate_relevance(text: str, query: str = None) -> str:
    """
    Generate a brief relevance explanation.
    For now, just describe the content type. A more sophisticated version
    could use the LLM to explain relevance.
    """
    text_lower = text.lower()
    
    # Detect content type
    if any(word in text_lower for word in ["revenue", "profit", "earnings", "financial"]):
        return "Contains financial data relevant to the query"
    elif any(word in text_lower for word in ["policy", "procedure", "guideline", "rule"]):
        return "Provides policy/procedural guidance"
    elif any(word in text_lower for word in ["date", "timeline", "schedule", "when"]):
        return "Provides temporal/scheduling information"
    elif any(word in text_lower for word in ["who", "person", "team", "responsible"]):
        return "Identifies responsible parties"
    elif any(word in text_lower for word in ["how", "process", "step", "method"]):
        return "Explains process or methodology"
    elif any(word in text_lower for word in ["because", "reason", "cause", "why"]):
        return "Provides reasoning or justification"
    else:
        return "Supports the response with relevant context"


def generate_quote_cards(
    response: dict,
    sources: list[dict],
    verification: dict
) -> list[dict]:
    """
    Generate quote cards from response sources and verification results.
    
    Args:
        response: The LLM response from AnythingLLM
        sources: Extracted source documents with text and metadata
        verification: Verification results from verify_sources()
    
    Returns:
        List of QuoteCard dictionaries
    """
    cards = []
    source_statuses = verification.get("source_statuses", [])
    
    for i, source in enumerate(sources):
        text = source.get("text", "")
        if not text:
            continue
        
        title = source.get("title", "Unknown Document")
        metadata = source.get("metadata", {})
        
        # Get verification status for this source
        status = source_statuses[i] if i < len(source_statuses) else {"badge": "⚠️"}
        
        card = QuoteCard(
            source_doc=title,
            location=_format_location(metadata),
            verbatim_quote=_truncate_quote(text),
            relevance=_generate_relevance(text),
            verification=f"{status.get('badge', '⚠️')} {status.get('status', 'Unknown').title()}",
            chunk_hash=hash_text(text)[:16] + "..."
        )
        cards.append(card.to_dict())
    
    return cards


def format_quote_cards_markdown(cards: list[dict]) -> str:
    """
    Format quote cards as markdown for display.
    Useful for rendering in UI or reports.
    """
    if not cards:
        return "_No sources cited_"
    
    lines = []
    for i, card in enumerate(cards, 1):
        lines.append(f"### Citation {i}: {card['source_doc']}")
        lines.append(f"📍 **Location**: {card['location']}")
        lines.append(f"")
        lines.append(f"> {card['verbatim_quote']}")
        lines.append(f"")
        lines.append(f"**Relevance**: {card['relevance']}")
        lines.append(f"**Verification**: {card['verification']}")
        lines.append(f"**Hash**: `{card['chunk_hash']}`")
        lines.append(f"")
        lines.append("---")
        lines.append("")
    
    return "\n".join(lines)
