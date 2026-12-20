"""The one place an Anthropic client is built.

Usage:
    from policyqa.llm import get_client
    client = get_client()
"""

from functools import lru_cache

import anthropic

from policyqa.config import get_settings

# What the SDK raises, as a TypeError, when a call is made with no API key or other credentials.
# Matching the sentence keeps unrelated TypeErrors (real bugs) from being reported as a key problem.
MISSING_CREDENTIALS_TEXT = "Could not resolve authentication method"


@lru_cache
def get_client() -> anthropic.Anthropic:
    """One client per process. A blank key counts as absent so the SDK can find credentials
    its own way (for example from the ANTHROPIC_API_KEY environment variable).
    """
    key = get_settings().anthropic_api_key
    if key is not None and key.get_secret_value().strip():
        return anthropic.Anthropic(api_key=key.get_secret_value().strip())
    return anthropic.Anthropic()
