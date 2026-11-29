"""Price table (prices.json) and the cost of a Usage."""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, Optional, Tuple

from .metrics.model import Usage


@dataclass
class PriceTable:
    updated: Optional[str] = None
    models: Dict[str, dict] = field(default_factory=dict)


def load(path: Path) -> PriceTable:
    """A missing or broken file gives an empty table (every model: «sin precio»)."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return PriceTable()
    models = data.get("models") if isinstance(data, dict) else None
    if not isinstance(models, dict):
        return PriceTable()
    return PriceTable(updated=data.get("updated"),
                      models={k: v for k, v in models.items() if isinstance(v, dict)})


def _rates(price: dict, prompt: int) -> Optional[dict]:
    """Rates for a message with `prompt` input tokens, or None when no tier covers it."""
    limit = price.get("base_up_to_prompt_tokens")
    if not isinstance(limit, (int, float)) or prompt <= limit:
        return price
    chosen = None
    for tier in price.get("tiers") or []:
        over = tier.get("over_prompt_tokens") if isinstance(tier, dict) else None
        if isinstance(over, (int, float)) and prompt > over:
            if chosen is None or over > chosen["over_prompt_tokens"]:
                chosen = tier
    if chosen is None:
        return None
    merged = dict(price)
    merged.update(chosen)
    return merged


def cost(usage: Usage, model: Optional[str], table: PriceTable,
         reasoning_disjoint: bool = False) -> Tuple[Optional[float], str]:
    """Cost of ONE message: (amount, "reported" | "calculated" | "no_price"); reported wins.

    The prompt size of the message (input + cache read + cache write) picks the price
    tier. cache_write_1h is the 1 hour part of cache_write, billed at its own rate.
    reasoning_disjoint: reasoning is a separate count (OpenCode) and is billed as
    output; otherwise it is never added (already inside output, or not verified)."""
    if usage.cost_usd is not None:
        return usage.cost_usd, "reported"
    price = table.models.get(model) if model else None
    if not price:
        return None, "no_price"
    prompt = (usage.input or 0) + (usage.cache_read or 0) + (usage.cache_write or 0)
    rates = _rates(price, prompt)
    if rates is None:
        return None, "no_price"
    per = rates.get("per") or 1000000
    write_1h = min(usage.cache_write_1h or 0, usage.cache_write or 0)
    parts = [(usage.input, "input"), (usage.output, "output"), (usage.cache_read, "cache_read"),
             ((usage.cache_write or 0) - write_1h, "cache_write"), (write_1h, "cache_write_1h")]
    if reasoning_disjoint:
        parts.append((usage.reasoning, "output"))
    total = 0.0
    for count, key in parts:
        if not count:
            continue
        rate = rates.get(key)
        if not isinstance(rate, (int, float)):
            return None, "no_price"
        total += count * rate / per
    return total, "calculated"
