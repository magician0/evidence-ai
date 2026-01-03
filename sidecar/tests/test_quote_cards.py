"""
Tests for quote cards generator.
"""
import pytest
import sys
import os

# Add app to path
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'app'))

from quote_cards import (
    QuoteCard,
    generate_quote_cards,
    format_quote_cards_markdown,
    _truncate_quote,
    _format_location,
    _generate_relevance,
)


class TestQuoteCardDataclass:
    """Test QuoteCard dataclass."""
    
    def test_create_quote_card(self):
        card = QuoteCard(
            source_doc="Report.pdf",
            location="Page 5",
            verbatim_quote="Sample text",
            relevance="Contains key data",
            verification="✅ Verified",
            chunk_hash="abc123..."
        )
        assert card.source_doc == "Report.pdf"
    
    def test_to_dict(self):
        card = QuoteCard(
            source_doc="Report.pdf",
            location="Page 5",
            verbatim_quote="Sample text",
            relevance="Contains key data",
            verification="✅ Verified",
            chunk_hash="abc123..."
        )
        d = card.to_dict()
        assert isinstance(d, dict)
        assert d["source_doc"] == "Report.pdf"


class TestTruncation:
    """Test quote truncation."""
    
    def test_short_quote_unchanged(self):
        text = "Short quote"
        assert _truncate_quote(text, 100) == text
    
    def test_long_quote_truncated(self):
        text = "A" * 200
        result = _truncate_quote(text, 50)
        assert len(result) == 50
        assert result.endswith("...")
    
    def test_exact_length(self):
        text = "A" * 50
        result = _truncate_quote(text, 50)
        assert result == text  # No truncation needed


class TestLocationFormatting:
    """Test location metadata formatting."""
    
    def test_page_only(self):
        loc = _format_location({"page": 5})
        assert "Page 5" in loc
    
    def test_page_number_key(self):
        loc = _format_location({"pageNumber": 7})
        assert "Page 7" in loc
    
    def test_page_and_paragraph(self):
        loc = _format_location({"page": 3, "paragraph": 2})
        assert "Page 3" in loc
        assert "Paragraph 2" in loc
    
    def test_row(self):
        loc = _format_location({"row": 10})
        assert "Row 10" in loc
    
    def test_section(self):
        loc = _format_location({"section": "Introduction"})
        assert "Introduction" in loc
    
    def test_empty_metadata(self):
        loc = _format_location({})
        assert "Unknown" in loc


class TestRelevanceGeneration:
    """Test automatic relevance generation."""
    
    def test_financial_content(self):
        rel = _generate_relevance("Revenue increased by 15%")
        assert "financial" in rel.lower()
    
    def test_policy_content(self):
        rel = _generate_relevance("According to company policy...")
        assert "policy" in rel.lower() or "procedural" in rel.lower()
    
    def test_temporal_content(self):
        rel = _generate_relevance("The deadline is March 15th")
        assert "temporal" in rel.lower() or "scheduling" in rel.lower()
    
    def test_generic_content(self):
        rel = _generate_relevance("Some random text here")
        assert len(rel) > 0  # Should return something


class TestQuoteCardGeneration:
    """Test full quote card generation."""
    
    def test_generate_single_card(self):
        sources = [{
            "text": "Sample content from document",
            "title": "Report.pdf",
            "metadata": {"page": 1}
        }]
        verification = {
            "source_statuses": [{"status": "verified", "badge": "✅"}]
        }
        
        cards = generate_quote_cards({}, sources, verification)
        assert len(cards) == 1
        assert cards[0]["source_doc"] == "Report.pdf"
        assert "✅" in cards[0]["verification"]
    
    def test_generate_multiple_cards(self):
        sources = [
            {"text": "First chunk", "title": "Doc1.pdf", "metadata": {}},
            {"text": "Second chunk", "title": "Doc2.pdf", "metadata": {}},
        ]
        verification = {
            "source_statuses": [
                {"status": "verified", "badge": "✅"},
                {"status": "unverified", "badge": "⚠️"},
            ]
        }
        
        cards = generate_quote_cards({}, sources, verification)
        assert len(cards) == 2
    
    def test_skip_empty_sources(self):
        sources = [
            {"text": "", "title": "Empty.pdf", "metadata": {}},
            {"text": "Has content", "title": "Full.pdf", "metadata": {}},
        ]
        verification = {"source_statuses": [{}, {}]}
        
        cards = generate_quote_cards({}, sources, verification)
        assert len(cards) == 1
        assert cards[0]["source_doc"] == "Full.pdf"


class TestMarkdownFormatting:
    """Test markdown output formatting."""
    
    def test_empty_cards(self):
        result = format_quote_cards_markdown([])
        assert "No sources" in result
    
    def test_single_card_markdown(self):
        cards = [{
            "source_doc": "Report.pdf",
            "location": "Page 5",
            "verbatim_quote": "Important text",
            "relevance": "Key information",
            "verification": "✅ Verified",
            "chunk_hash": "abc..."
        }]
        result = format_quote_cards_markdown(cards)
        assert "Report.pdf" in result
        assert "Page 5" in result
        assert "Important text" in result
        assert "✅" in result


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
