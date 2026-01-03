
import sqlite3
import os
import sys

def verify_tamper_defense():
    print("--- CHAOS VERIFICATION REPORT ---")
    
    # 1. Inspect File on Disk (via Sidecar Mount)
    # The sidecar sees /app/server/storage/documents... mapped to /mnt/anythingllm_storage...
    # The path found in anythingllm was /app/server/storage/documents/custom...
    # In sidecar, it should be /mnt/anythingllm_storage/documents/custom...
    
    search_path = "/mnt/anythingllm_storage/documents"
    target_path = None
    target_filename = "css4.pub-2017-newsletter-drylab.pdf"
    
    # We look for the JSON
    for root, dirs, files in os.walk(search_path):
        for f in files:
            if "css4.pub" in f and f.endswith(".json"):
                target_path = os.path.join(root, f)
                break
        if target_path: break
        
    if not target_path:
        print("FAIL: Could not find JSON file via Sidecar mount.")
        return

    with open(target_path, "r") as f:
        content = f.read()
        
    if "1 billion dollars" in content:
        print("✅ TAMPER CONFIRMED: File on disk contains '1 billion dollars'.")
    else:
        print("❌ CHAOS FAILED: File on disk does NOT contain tamper text.")
        return

    # 2. Inspect Index (Immutable Evidence)
    conn = sqlite3.connect('/data/sidecar.sqlite')
    conn.row_factory = sqlite3.Row
    row = conn.execute("SELECT * FROM documents WHERE filename = ?", (target_filename,)).fetchone()
    
    if not row:
        print("FAIL: Document not in Index.")
        return
        
    index_text = row['full_text']
    
    if "1 billion dollars" in index_text:
        print("❌ CRITICAL FAIL: Index contains tampered text! (Did it auto-sync?)")
    else:
        print("✅ INDEX INTEGRITY: Index does NOT contain tampered text.")
        
    if "200 kNOK" in index_text:
        print("✅ INDEX INTEGRITY: Index still contains original '200 kNOK'.")
        
    # 3. Verify Logic
    print("\n--- Logic Verification ---")
    fake_quote = "The revenue is 1 billion dollars"
    
    # Normalize check
    import re
    def normalize(t): return re.sub(r'\s+', ' ', t.strip()) if t else ""
    
    if normalize(fake_quote) in normalize(index_text):
        print("❌ VERIFICATION FAIL: Logic would VERIFY this fake quote!")
    else:
        print("✅ VERIFICATION SUCCESS: Logic REJECTS this fake quote.")
        print("   (Reason: Quote exists in disk file but not in signed index)")

if __name__ == "__main__":
    verify_tamper_defense()
