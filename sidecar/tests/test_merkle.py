"""
Tests for Merkle tree implementation.
"""
import pytest
import sys
import os

# Add app to path
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'app'))

from merkle import (
    normalize_text,
    hash_text,
    combine_hashes,
    build_merkle_tree,
    build_merkle_root,
    verify_chunks,
    verify_document,
    MerkleTree,
)


class TestNormalization:
    """Test text normalization for stable hashing."""
    
    def test_normalize_strips_whitespace(self):
        assert normalize_text("  hello  ") == "hello"
    
    def test_normalize_collapses_spaces(self):
        assert normalize_text("hello   world") == "hello world"
    
    def test_normalize_collapses_newlines(self):
        assert normalize_text("hello\n\nworld") == "hello world"
    
    def test_normalize_mixed_whitespace(self):
        assert normalize_text("  hello \n\t world  ") == "hello world"
    
    def test_normalize_empty(self):
        assert normalize_text("") == ""
    
    def test_normalize_preserves_content(self):
        assert normalize_text("hello world") == "hello world"


class TestHashing:
    """Test SHA256 hashing functions."""
    
    def test_hash_text_deterministic(self):
        h1 = hash_text("hello world")
        h2 = hash_text("hello world")
        assert h1 == h2
    
    def test_hash_text_different_inputs(self):
        h1 = hash_text("hello")
        h2 = hash_text("world")
        assert h1 != h2
    
    def test_hash_text_normalized(self):
        # These should produce the same hash due to normalization
        h1 = hash_text("hello  world")
        h2 = hash_text("hello world")
        assert h1 == h2
    
    def test_combine_hashes_deterministic(self):
        h1 = combine_hashes("abc", "def")
        h2 = combine_hashes("abc", "def")
        assert h1 == h2
    
    def test_combine_hashes_order_matters(self):
        h1 = combine_hashes("abc", "def")
        h2 = combine_hashes("def", "abc")
        assert h1 != h2


class TestMerkleTree:
    """Test Merkle tree construction."""
    
    def test_empty_tree(self):
        tree = build_merkle_tree([])
        assert tree.root is not None
        assert tree.leaf_hashes == []
    
    def test_single_chunk(self):
        tree = build_merkle_tree(["hello"])
        assert tree.root == hash_text("hello")
        assert len(tree.leaf_hashes) == 1
    
    def test_two_chunks(self):
        tree = build_merkle_tree(["hello", "world"])
        h1 = hash_text("hello")
        h2 = hash_text("world")
        expected_root = combine_hashes(h1, h2)
        assert tree.root == expected_root
        assert len(tree.leaf_hashes) == 2
    
    def test_three_chunks_odd(self):
        # With odd number, last leaf is duplicated
        tree = build_merkle_tree(["a", "b", "c"])
        assert len(tree.leaf_hashes) == 3
        assert tree.root is not None
        
        # Manual calculation
        ha = hash_text("a")
        hb = hash_text("b")
        hc = hash_text("c")
        h_ab = combine_hashes(ha, hb)
        h_cc = combine_hashes(hc, hc)  # Duplicated
        expected = combine_hashes(h_ab, h_cc)
        assert tree.root == expected
    
    def test_four_chunks(self):
        tree = build_merkle_tree(["a", "b", "c", "d"])
        assert len(tree.leaf_hashes) == 4
        
        # Should have 3 levels: leaves, intermediate, root
        assert len(tree.levels) == 3
    
    def test_merkle_root_convenience(self):
        root = build_merkle_root(["a", "b"])
        tree = build_merkle_tree(["a", "b"])
        assert root == tree.root


class TestMerkleProof:
    """Test Merkle proof generation and verification."""
    
    def test_proof_single_chunk(self):
        tree = build_merkle_tree(["hello"])
        proof = tree.get_proof(0)
        assert proof is not None
        assert proof.chunk_hash == hash_text("hello")
    
    def test_proof_two_chunks(self):
        tree = build_merkle_tree(["hello", "world"])
        
        # Proof for first chunk
        proof0 = tree.get_proof(0)
        assert proof0 is not None
        assert tree.verify_proof(proof0)
        
        # Proof for second chunk
        proof1 = tree.get_proof(1)
        assert proof1 is not None
        assert tree.verify_proof(proof1)
    
    def test_proof_four_chunks(self):
        tree = build_merkle_tree(["a", "b", "c", "d"])
        
        for i in range(4):
            proof = tree.get_proof(i)
            assert proof is not None
            assert tree.verify_proof(proof), f"Proof failed for chunk {i}"
    
    def test_invalid_proof_index(self):
        tree = build_merkle_tree(["a", "b"])
        assert tree.get_proof(-1) is None
        assert tree.get_proof(2) is None


class TestVerification:
    """Test chunk and document verification."""
    
    def test_verify_chunks_success(self):
        chunks = ["hello", "world"]
        hashes = [hash_text(c) for c in chunks]
        
        result = verify_chunks(chunks, hashes)
        assert result.verified
        assert result.verified_chunks == 2
        assert result.mismatched_chunks == []
    
    def test_verify_chunks_mismatch(self):
        chunks = ["hello", "world"]
        hashes = [hash_text("hello"), hash_text("wrong")]
        
        result = verify_chunks(chunks, hashes)
        assert not result.verified
        assert result.verified_chunks == 1
        assert 1 in result.mismatched_chunks
    
    def test_verify_chunks_length_mismatch(self):
        result = verify_chunks(["a", "b"], ["hash1"])
        assert not result.verified
    
    def test_verify_document_success(self):
        chunks = ["a", "b", "c"]
        root = build_merkle_root(chunks)
        
        result = verify_document(chunks, root)
        assert result.verified
    
    def test_verify_document_tampered(self):
        chunks = ["a", "b", "c"]
        root = build_merkle_root(chunks)
        
        # Tamper with a chunk
        tampered = ["a", "MODIFIED", "c"]
        result = verify_document(tampered, root)
        assert not result.verified
        assert "tampered" in result.message.lower()


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
