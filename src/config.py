"""
Configuration module for Helix-GEX.
Loads environment variables and provides centralized settings.
"""

import os
from dataclasses import dataclass
from typing import Optional

# Load .env file if python-dotenv is available
try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass  # python-dotenv not installed, rely on system env vars


@dataclass(frozen=True)
class TradierConfig:
    """Tradier API configuration."""
    api_key: Optional[str]
    environment: str  # "sandbox" or "production"
    base_url: str
    
    @property
    def is_configured(self) -> bool:
        """Check if Tradier credentials are properly configured."""
        return bool(self.api_key and self.api_key != "your_api_key_here")
    
    @property
    def headers(self) -> dict:
        """Return headers for Tradier API requests."""
        return {
            "Authorization": f"Bearer {self.api_key}",
            "Accept": "application/json"
        }


def load_tradier_config() -> TradierConfig:
    """Load Tradier configuration from environment variables."""
    api_key = os.getenv("TRADIER_API_KEY")
    environment = os.getenv("TRADIER_ENV", "sandbox").lower()
    
    # Set base URL based on environment
    if environment == "production":
        base_url = "https://api.tradier.com/v1"
    else:
        base_url = "https://sandbox.tradier.com/v1"
    
    return TradierConfig(
        api_key=api_key,
        environment=environment,
        base_url=base_url
    )


# Global config instance
TRADIER = load_tradier_config()


def validate_tradier_config() -> tuple[bool, str]:
    """
    Validate Tradier configuration.
    Returns (is_valid, message).
    """
    if not TRADIER.api_key:
        return False, "TRADIER_API_KEY not set. Copy .env.example to .env and add your key."
    
    if TRADIER.api_key == "your_api_key_here":
        return False, "TRADIER_API_KEY contains placeholder value. Update .env with your actual key."
    
    return True, f"Tradier configured for {TRADIER.environment} environment."
