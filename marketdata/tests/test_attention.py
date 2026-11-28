"""Likidasyon haritası, zincir akışı ve bakılacak yer listesi. Emir ve skor yoktur."""
from md import intelligence, liquidation_map, onchain


def test_realized_places_are_not_mixed_with_the_model():
    bins = [
        {"lo": 90, "hi": 92, "long_usd": 50, "short_usd": 0},
        {"lo": 110, "hi": 112, "long_usd": 0, "short_usd": 80},
        {"lo": 94, "hi": 96, "long_usd": 10, "short_usd": 0},
    ]
    found = liquidation_map.places(bins, 100)
    assert [row["side"] for row in found] == ["long", "short"]
    assert found[0]["usd"] == 50 and found[0]["kind"] == "observed_liquidation_prints"
    notes = liquidation_map.compare(found, [{"side": "long", "price": 70, "usd": 999}, {"side": "short", "price": 130, "usd": 5}])
    assert notes[0]["realized_usd"] == 50 and notes[0]["model_usd"] == 999
    assert notes[0]["realized_usd"] + notes[0]["model_usd"] != notes[0]["realized_usd"]
    empty = liquidation_map.compare([], [{"side": "long", "price": 70, "usd": 1}])
    assert empty[0]["realized_price"] is None
    summary = liquidation_map.summarize({"bins": bins, "total_long": 60, "total_short": 80, "window": "4h"}, 100)
    assert summary["model_included"] is False and summary["concentration"]["share"] < 1


def test_chain_parsers_drop_missing_values_and_reject_wallet_flow():
    btc = onchain.parse_btc({"fastestFee": 3}, {"count": 10, "vsize": 20}, [{"value": 100_000_000}, {"value": 50_000_000}, {}])
    assert btc["recent_value_btc"] == 1.5 and btc["unconfirmed_count"] == 10 and btc["not_exchange_flow"] is True
    assert onchain.parse_btc({"fastestFee": 1}, {"count": 0, "vsize": 0}, [])["recent_value_btc"] is None
    eth = onchain.parse_eth({"baseFeePerGas": hex(12 * 10**9), "gasUsed": hex(40), "gasLimit": hex(100), "number": hex(5)})
    assert eth["base_fee_gwei"] == 12 and eth["gas_used_ratio"] == 0.4 and eth["not_exchange_flow"] is True
    assert onchain.change(btc, {**btc, "unconfirmed_count": 4})["unconfirmed_count"] == 6
    assert "fastest_fee" not in onchain.change({"fastest_fee": None}, {"fastest_fee": 1})
    assert onchain.headline("SOL", {"status": "available"}, {}) is None


def test_attention_hides_when_data_is_blocked_and_puts_stale_funding_last():
    frames = {"1h": {"prior_20_high": 110, "prior_20_low": 90}}
    books = {"sources": [{"venue": "binance", "market": "perp", "status": "live",
                          "slippage": {"10000": {"buy": {"slippage_bps": 3.5}}}}]}
    derivatives = {"venues": {"binance": {"funding_8h": 0.01, "oi_usd": 5, "age_seconds": 400}}}
    rows = intelligence.build_attention("BTC", frames, books, derivatives, {"windows": {"15m": {"usd_basis_bps": 8}}}, {"places": []}, None)
    assert rows[-1]["stale"] is True and rows[-1]["place"] == "Funding yaşı"
    assert all("score" not in row for row in rows)
    assert len(rows) <= 6
    dossier = intelligence.build_dossier("BTC", {}, {}, {}, {"sources": []},
                                         {"state": "VERİ YETERSİZ", "counter_evidence": [], "blockers": ["yok"]}, None, None)
    assert dossier["ilgi"] == [] and dossier["signal"] is None and dossier["liquidation_map"]["model_included"] is False
