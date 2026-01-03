"""
Merkle tree implementation for tamper evidence.
Provides document/chunk hashing and verification.
"""
import hashlib
import re
from dataclasses import dataclass
from typing import Optional


def normalize_text(text: str) -> str:
    """
    Normalize text for stable hashing.
    - UTF-8 encoding (Python strings are already Unicode)
    - Strip leading/trailing whitespace
    - Collapse multiple whitespace to single spaces
    """
    if not text:
        return ""
    # Normalize whitespace: collapse multiple spaces/newlines to single space
    normalized = re.sub(r'\s+', ' ', text.strip())
    return normalized


def hash_text(text: str) -> str:
    """
    Compute SHA256 hash of normalized text.
    Returns lowercase hex string.
    """
    normalized = normalize_text(text)
    return hashlib.sha256(normalized.encode('utf-8')).hexdigest()


def hash_bytes(data: bytes) -> str:
    """Compute SHA256 hash of raw bytes."""
    return hashlib.sha256(data).hexdigest()


def combine_hashes(left: str, right: str) -> str:
    """
    Combine two hashes for Merkle tree construction.
    Hash the concatenation of left and right hashes.
    """
    combined = left + right
    return hashlib.sha256(combined.encode('utf-8')).hexdigest()


@dataclass
class MerkleProof:
    """Proof that a chunk belongs to a Merkle tree."""
    chunk_index: int
    chunk_hash: str
    proof_hashes: list[str]  # Sibling hashes from leaf to root
    proof_directions: list[str]  # "left" or "right" for each sibling


@dataclass
class MerkleTree:
    """
    Complete Merkle tree with root and all nodes.
    
    Tree structure:
    - Level 0: leaf hashes (chunk hashes)
    - Higher levels: internal nodes
    - Top level: root
    """
    root: str
    leaf_hashes: list[str]
    levels: list[list[str]]  # All levels from leaves to root
    
    def get_proof(self, chunk_index: int) -> Optional[MerkleProof]:
        """
        Generate a Merkle proof for a specific chunk.
        The proof allows verification without the full tree.
        """
        if chunk_index < 0 or chunk_index >= len(self.leaf_hashes):
            return None
        
        proof_hashes = []
        proof_directions = []
        
        current_index = chunk_index
        
        for level in self.levels[:-1]:  # Exclude root level
            # Determine sibling index
            if current_index % 2 == 0:
                # Current is left, sibling is right
                sibling_index = current_index + 1
                direction = "right"
            else:
                # Current is right, sibling is left
                sibling_index = current_index - 1
                direction = "left"
            
            # Handle case where sibling doesn't exist (odd number of nodes)
            if sibling_index < len(level):
                proof_hashes.append(level[sibling_index])
                proof_directions.append(direction)
            else:
                # Duplicate the current node (as per odd-leaf handling)
                proof_hashes.append(level[current_index])
                proof_directions.append("right")
            
            # Move to parent index
            current_index = current_index // 2
        
        return MerkleProof(
            chunk_index=chunk_index,
            chunk_hash=self.leaf_hashes[chunk_index],
            proof_hashes=proof_hashes,
            proof_directions=proof_directions
        )
    
    def verify_proof(self, proof: MerkleProof) -> bool:
        """Verify that a Merkle proof is valid for this tree."""
        current_hash = proof.chunk_hash
        
        for sibling_hash, direction in zip(proof.proof_hashes, proof.proof_directions):
            if direction == "left":
                current_hash = combine_hashes(sibling_hash, current_hash)
            else:
                current_hash = combine_hashes(current_hash, sibling_hash)
        
        return current_hash == self.root


def build_merkle_tree(chunk_texts: list[str]) -> MerkleTree:
    """
    Build a Merkle tree from a list of chunk texts.
    
    Algorithm:
    1. Hash each chunk to create leaf nodes
    2. If odd number of leaves, duplicate the last one
    3. Pair up nodes and hash pairs to create parent level
    4. Repeat until single root remains
    
    Returns MerkleTree with root, leaf hashes, and all levels.
    """
    if not chunk_texts:
        # Empty document: use hash of empty string as root
        empty_hash = hash_text("")
        return MerkleTree(root=empty_hash, leaf_hashes=[], levels=[[empty_hash]])
    
    # Level 0: leaf hashes
    leaf_hashes = [hash_text(text) for text in chunk_texts]
    levels = [leaf_hashes.copy()]
    
    current_level = leaf_hashes.copy()
    
    while len(current_level) > 1:
        # If odd number of nodes, duplicate the last one
        if len(current_level) % 2 == 1:
            current_level.append(current_level[-1])
        
        # Create parent level by combining pairs
        parent_level = []
        for i in range(0, len(current_level), 2):
            combined = combine_hashes(current_level[i], current_level[i + 1])
            parent_level.append(combined)
        
        levels.append(parent_level)
        current_level = parent_level
    
    return MerkleTree(
        root=current_level[0],
        leaf_hashes=leaf_hashes,
        levels=levels
    )


def build_merkle_root(chunk_texts: list[str]) -> str:
    """
    Convenience function: build tree and return just the root.
    """
    tree = build_merkle_tree(chunk_texts)
    return tree.root


@dataclass
class VerificationResult:
    """Result of verifying chunks against stored hashes."""
    verified: bool
    total_chunks: int
    verified_chunks: int
    mismatched_chunks: list[int]  # Indices of chunks that don't match
    missing_chunks: list[int]  # Indices of chunks not found in DB
    message: str


def verify_chunks(
    chunk_texts: list[str],
    expected_hashes: list[str]
) -> VerificationResult:
    """
    Verify that chunk texts match their expected hashes.
    
    Args:
        chunk_texts: List of chunk text content
        expected_hashes: List of expected SHA256 hashes
    
    Returns:
        VerificationResult with details about any mismatches
    """
    if len(chunk_texts) != len(expected_hashes):
        return VerificationResult(
            verified=False,
            total_chunks=len(chunk_texts),
            verified_chunks=0,
            mismatched_chunks=[],
            missing_chunks=list(range(len(chunk_texts))),
            message=f"Chunk count mismatch: got {len(chunk_texts)}, expected {len(expected_hashes)}"
        )
    
    mismatched = []
    verified_count = 0
    
    for i, (text, expected) in enumerate(zip(chunk_texts, expected_hashes)):
        actual_hash = hash_text(text)
        if actual_hash == expected:
            verified_count += 1
        else:
            mismatched.append(i)
    
    if mismatched:
        return VerificationResult(
            verified=False,
            total_chunks=len(chunk_texts),
            verified_chunks=verified_count,
            mismatched_chunks=mismatched,
            missing_chunks=[],
            message=f"{len(mismatched)} chunk(s) failed verification"
        )
    
    return VerificationResult(
        verified=True,
        total_chunks=len(chunk_texts),
        verified_chunks=verified_count,
        mismatched_chunks=[],
        missing_chunks=[],
        message="All chunks verified successfully"
    )


def verify_document(
    chunk_texts: list[str],
    expected_root: str
) -> VerificationResult:
    """
    Verify that chunk texts produce the expected Merkle root.
    
    This is a document-level verification that checks if the
    entire document is intact.
    """
    tree = build_merkle_tree(chunk_texts)
    
    if tree.root == expected_root:
        return VerificationResult(
            verified=True,
            total_chunks=len(chunk_texts),
            verified_chunks=len(chunk_texts),
            mismatched_chunks=[],
            missing_chunks=[],
            message="Document verified: Merkle root matches"
        )
    
    return VerificationResult(
        verified=False,
        total_chunks=len(chunk_texts),
        verified_chunks=0,
        mismatched_chunks=[],
        missing_chunks=[],
        message=f"Document tampered: expected root {expected_root[:16]}..., got {tree.root[:16]}..."
    )
