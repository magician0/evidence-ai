
import sys
import os
import sqlite3
import re
from dataclasses import dataclass

# Mock normalized for standalone test consistency
def normalize_text(text: str) -> str:
    if not text:
        return ""
    return re.sub(r'\s+', ' ', text.strip())

# Direct verify function mimicking chat.py logic
def test_containment():
    print("--- TESTING VERIFICATION LOGIC ---")
    
    # 1. Connect to DB
    conn = sqlite3.connect('/data/sidecar.sqlite')
    conn.row_factory = sqlite3.Row
    
    # 2. Get the dummy document
    target_file = "css4.pub-2017-newsletter-drylab.pdf"
    row = conn.execute("SELECT * FROM documents WHERE filename = ?", (target_file,)).fetchone()
    if not row:
        print(f"FAIL: {target_file} not found in DB")
        print("Existing Documents:")
        cursor = conn.execute("SELECT filename FROM documents")
        for r in cursor:
            print(f" - {r['filename']}")
        return
    
    full_text = row['full_text']
    print(f"Index Status: Found '{target_file}'. Length: {len(full_text)}")
    print(f"Full Text Preview: {full_text[:100]}...")
    
    # 3. Positive Test
    real_quote = "Revenue for the first four months is 200 kNOK"
    print(f"\nPositive Case: Checking '{real_quote}'")
    
    if normalize_text(real_quote) in normalize_text(full_text):
        print("RESULT: ✅ VERIFIED (Containment)")
    else:
        print("RESULT: ❌ FAILED (Should be verified)")
        print(f"Debug Norm Source: {normalize_text(real_quote)}")
        
    # 4. Negative Test
    fake_quote = "The revenue was 1 billion dollars in 2017."
    print(f"\nNegative Case: Checking '{fake_quote}'")
    
    if normalize_text(fake_quote) in normalize_text(full_text):
        print("RESULT: ❌ FAILED (Should be unverified)")
    else:
        print("RESULT: ✅ UNVERIFIED (Correctly rejected)")

if __name__ == "__main__":
    test_containment()
