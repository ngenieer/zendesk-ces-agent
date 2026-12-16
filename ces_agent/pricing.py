"""USD per million tokens, Anthropic first-party list prices (cached 2026-11).

(input, output, cache_read). Cache writes (5-minute TTL) cost 1.25x input.
Haiku 5.5 cache-read price is not in our price sheet; 10% of input is assumed.
"""

PRICES = {
    "claude-opus-5-5": (4.00, 20.00, 0.20),
    "claude-sonnet-5-5": (2.00, 10.00, 0.10),
    "claude-haiku-5-5": (0.10, 0.50, 0.01),
}


def cost_usd(model: str, input_tokens: int, output_tokens: int,
             cache_read_tokens: int = 0, cache_write_tokens: int = 0) -> float:
    pin, pout, pcache = PRICES.get(model, (0.0, 0.0, 0.0))
    return (input_tokens * pin + output_tokens * pout + cache_read_tokens * pcache
            + cache_write_tokens * pin * 1.25) / 1_000_000
