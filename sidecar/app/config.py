"""
Configuration management for Evidence Sidecar.
Uses pydantic-settings for environment variable parsing.
"""
import os
from dataclasses import dataclass


@dataclass
class Settings:
    """Application settings loaded from environment variables."""
    
    # AnythingLLM connection
    anythingllm_base: str = "http://anythingllm:3001"
    
    # Database path
    sidecar_db: str = "/data/sidecar.sqlite"
    
    # Mounted AnythingLLM storage (read-only access to chunks)
    storage_mount: str = "/mnt/anythingllm_storage"
    
    # Quote cards settings
    max_quote_length: int = 500
    
    # Injection scanner threshold: LOW, MED, HIGH, CRITICAL
    # At this level and above, context is blocked entirely
    injection_block_threshold: str = "HIGH"
    
    # At this level, warnings are added but context passes through
    injection_warn_threshold: str = "MED"
    
    @classmethod
    def from_env(cls) -> "Settings":
        """Load settings from environment variables."""
        return cls(
            anythingllm_base=os.getenv("ANYTHINGLLM_BASE", cls.anythingllm_base),
            sidecar_db=os.getenv("SIDECAR_DB", cls.sidecar_db),
            storage_mount=os.getenv("STORAGE_MOUNT", cls.storage_mount),
            max_quote_length=int(os.getenv("MAX_QUOTE_LENGTH", str(cls.max_quote_length))),
            injection_block_threshold=os.getenv("INJECTION_BLOCK_THRESHOLD", cls.injection_block_threshold),
            injection_warn_threshold=os.getenv("INJECTION_WARN_THRESHOLD", cls.injection_warn_threshold),
        )


# Global settings instance
settings = Settings.from_env()
