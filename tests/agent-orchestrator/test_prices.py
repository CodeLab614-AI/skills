"""Cost: reported wins, else calculated from the table, else «sin precio»."""
from __future__ import annotations

import json

import ao_helpers  # noqa: F401
from agent_orchestrator_lib import prices
from agent_orchestrator_lib.metrics.model import Usage

TABLE = prices.PriceTable(updated="2026-11-28", models={
    "m1": {"input": 2.0, "output": 10.0, "cache_read": 0.1, "cache_write": 2.5, "per": 1000000}})


def test_reported_cost_wins():
    u = Usage(input=1000000, output=1000000, cost_usd=0.5)
    assert prices.cost(u, "m1", TABLE) == (0.5, "reported")
    assert prices.cost(u, "unknown", TABLE) == (0.5, "reported")


def test_calculated_cost():
    u = Usage(input=1000000, output=500000, cache_read=1000000, cache_write=1000000, reasoning=500000)
    amount, kind = prices.cost(u, "m1", TABLE)
    assert kind == "calculated"
    assert abs(amount - (2.0 + 5.0 + 0.1 + 2.5)) < 1e-9  # reasoning is not added


def test_disjoint_reasoning_is_billed_as_output():
    u = Usage(output=1000000, reasoning=1000000)
    assert abs(prices.cost(u, "m1", TABLE, reasoning_disjoint=True)[0] - 20.0) < 1e-9


def test_unknown_model_no_price():
    assert prices.cost(Usage(input=10), "nope", TABLE) == (None, "no_price")
    assert prices.cost(Usage(input=10), None, TABLE) == (None, "no_price")


def test_missing_rate_for_used_tokens_is_no_price():
    table = prices.PriceTable(models={"m": {"input": 1.0, "output": 1.0, "cache_write": None}})
    assert prices.cost(Usage(input=5, cache_write=3), "m", table)[1] == "no_price"
    assert prices.cost(Usage(input=5), "m", table)[1] == "calculated"


def test_load_missing_or_broken_file_is_empty(tmp_path):
    assert prices.load(tmp_path / "x.json").models == {}
    (tmp_path / "b.json").write_text("{", encoding="utf-8")
    assert prices.load(tmp_path / "b.json").models == {}


def test_shipped_prices_have_a_source_each():
    table = prices.load(ao_helpers.SCRIPTS / "prices.json")
    assert table.updated
    for model, entry in table.models.items():
        assert entry["source"].startswith("https://"), model
        assert entry["per"] == 1000000 and entry["currency"] == "USD"


HAIKU = {"input": 0.1, "output": 0.5, "cache_read": 0.01, "cache_write": 0.125, "cache_write_1h": 0.2,
         "per": 1000000, "base_up_to_prompt_tokens": 100000,
         "tiers": [{"over_prompt_tokens": 100000, "input": 0.5, "output": 2.5, "cache_read": 0.05,
                    "cache_write": 0.625, "cache_write_1h": 1.0}]}
TIERED = prices.PriceTable(models={"haiku": HAIKU, "notier": {
    "input": 1.0, "output": 1.0, "per": 1000000, "base_up_to_prompt_tokens": 100000}})


def test_prompt_150k_uses_high_tier():
    u = Usage(input=50000, cache_read=60000, cache_write=40000, output=1000000)
    amount, kind = prices.cost(u, "haiku", TIERED)
    assert kind == "calculated"
    assert abs(amount - (50000 * 0.5 + 60000 * 0.05 + 40000 * 0.625 + 1000000 * 2.5) / 1e6) < 1e-9


def test_prompt_under_threshold_uses_base_tier():
    u = Usage(input=50000, cache_read=50000, output=1000000)  # exactly 100K is not "over"
    amount, _ = prices.cost(u, "haiku", TIERED)
    assert abs(amount - (50000 * 0.1 + 50000 * 0.01 + 1000000 * 0.5) / 1e6) < 1e-9


def test_prompt_over_threshold_without_tier_is_no_price():
    assert prices.cost(Usage(input=150000), "notier", TIERED) == (None, "no_price")
    assert prices.cost(Usage(input=1000), "notier", TIERED)[1] == "calculated"


def test_cache_write_5m_1h_breakdown_each_at_its_rate():
    u = Usage(cache_write=80000, cache_write_1h=30000)
    amount, kind = prices.cost(u, "haiku", TIERED)
    assert kind == "calculated"
    assert abs(amount - (50000 * 0.125 + 30000 * 0.2) / 1e6) < 1e-9


def test_1h_without_rate_is_no_price():
    table = prices.PriceTable(models={"m": {"input": 1.0, "cache_write": 1.25, "per": 1000000}})
    assert prices.cost(Usage(cache_write=10, cache_write_1h=5), "m", table)[1] == "no_price"


def test_shipped_haiku_and_openai_tiers():
    t = prices.load(ao_helpers.SCRIPTS / "prices.json").models
    h = t["claude-haiku-5-5"]
    assert h["base_up_to_prompt_tokens"] == 100000
    assert h["cache_write_1h"] == 0.2
    assert h["tiers"][0] == {"over_prompt_tokens": 100000, "input": 0.5, "output": 2.5,
                             "cache_read": 0.05, "cache_write": 0.625, "cache_write_1h": 1.0}
    assert t["gpt-6.2-sol"]["tiers"][0]["over_prompt_tokens"] == 272000
    assert t["gpt-6.2-astra"]["tiers"][0]["output"] == 60.0
    assert t["claude-opus-5-5"]["cache_write_1h"] == 8.0
