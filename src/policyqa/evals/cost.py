"""What a model call costs, from the token counts the API reports.

Usage:
    from policyqa.evals.cost import dollars
    dollars(settings.answer_model, input_tokens=1200, output_tokens=300)
"""

from policyqa.config import get_settings


def dollars(model: str, input_tokens: int, output_tokens: int) -> float | None:
    """Dollars for the tokens at Settings.model_prices, or None when the model has no price.

    None is better than a guess: a missing price should show up as a gap in the report.
    """
    price = get_settings().model_prices.get(model)
    if price is None:
        return None
    per_input, per_output = price
    return (input_tokens * per_input + output_tokens * per_output) / 1_000_000
