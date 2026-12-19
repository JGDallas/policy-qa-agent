"""The one place an Anthropic client is built.

Usage:
    from policyqa.llm import get_client
    client = get_client()
"""

from functools import lru_cache

import anthropic

from policyqa.config import get_settings


@lru_cache
def get_client() -> anthropic.Anthropic:
    """One client per process. A blank key counts as absent so the SDK can find credentials
    its own way (for example from the ANTHROPIC_API_KEY environment variable).
    """
    key = get_settings().anthropic_api_key
    if key is not None and key.get_secret_value().strip():
        return anthropic.Anthropic(api_key=key.get_secret_value().strip())
    return anthropic.Anthropic()
