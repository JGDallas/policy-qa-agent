"""The one place an Anthropic client is built.

Usage:
    from policyqa.llm import get_client
    client = get_client()
"""

from functools import lru_cache

import anthropic

from policyqa.config import get_settings

# The SDK waits ten minutes for a reply. Most take ten seconds, the longest of 872 took 19.
CALL_SECONDS = 60
CONNECT_SECONDS = 5

# What the SDK raises, as a TypeError, when a call is made with no API key or other credentials.
# Matching the sentence keeps unrelated TypeErrors (real bugs) from being reported as a key problem.
MISSING_CREDENTIALS_TEXT = "Could not resolve authentication method"


def _class_names(error: type[Exception]) -> set[str]:
    return {error.__name__}.union(*(_class_names(kind) for kind in error.__subclasses__()))


# What the audit log calls a question the model service did not answer (it keeps class names).
MODEL_SERVICE_ERRORS = sorted(
    _class_names(anthropic.APIError) | _class_names(anthropic.CredentialsError)
)


@lru_cache
def get_client() -> anthropic.Anthropic:
    """One client per process. A blank key counts as absent so the SDK can find credentials
    its own way (for example from the ANTHROPIC_API_KEY environment variable).
    """
    key = get_settings().anthropic_api_key
    timeout = call_timeout(CALL_SECONDS)
    if key is not None and key.get_secret_value().strip():
        return anthropic.Anthropic(api_key=key.get_secret_value().strip(), timeout=timeout)
    return anthropic.Anthropic(timeout=timeout)


def call_timeout(seconds: float) -> anthropic.Timeout:
    """This long for the reply, and less to find out that the service cannot be reached at all."""
    return anthropic.Timeout(seconds, connect=CONNECT_SECONDS)
