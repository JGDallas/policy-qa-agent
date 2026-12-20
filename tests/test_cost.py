from policyqa.evals.cost import dollars


def test_dollars_uses_the_price_per_million_tokens():
    assert dollars("claude-opus-5-5", 1_000_000, 1_000_000) == 24.0


def test_dollars_scales_input_and_output_separately():
    assert dollars("claude-sonnet-5-5", 500_000, 100_000) == 2.0


def test_an_unknown_model_has_no_price():
    assert dollars("no-such-model", 10, 10) is None
