"""Gerçekleşen likidasyon haritası ve tahmini model, ayrı durur.

İki tarafın USD tutarları toplanmaz. Skor ve emir üretilmez.
Model, varsayılan kaldıraç dağılımıdır. Gerçekleşen taraf borsanın yayınladığı tasfiye kayıtlarıdır.
"""
import asyncio

from . import heatmap, http


def _mid(row):
    if row.get("mid") is not None:
        return row["mid"]
    return (row["lo"] + row["hi"]) / 2


def places(bins, price):
    """Fiyatın altındaki en büyük long ve üstündeki en büyük short kovası."""
    if price is None or price <= 0:
        return []
    usable = []
    for row in bins or []:
        if row.get("lo") is None or row.get("hi") is None:
            continue
        usable.append({**row, "mid": _mid(row)})
    found = []
    below = [row for row in usable if row["mid"] < price and row.get("long_usd", 0) > 0]
    above = [row for row in usable if row["mid"] > price and row.get("short_usd", 0) > 0]
    if below:
        row = max(below, key=lambda item: item["long_usd"])
        found.append({"name": "Gerçekleşen long tasfiye", "side": "long", "price": row["mid"],
                      "usd": row["long_usd"], "dist_pct": (row["mid"] / price - 1) * 100,
                      "kind": "observed_liquidation_prints"})
    if above:
        row = max(above, key=lambda item: item["short_usd"])
        found.append({"name": "Gerçekleşen short tasfiye", "side": "short", "price": row["mid"],
                      "usd": row["short_usd"], "dist_pct": (row["mid"] / price - 1) * 100,
                      "kind": "observed_liquidation_prints"})
    return found


def concentration(bins):
    total = sum((row.get("long_usd") or 0) + (row.get("short_usd") or 0) for row in bins or [])
    if total <= 0:
        return None
    top = max(bins, key=lambda row: (row.get("long_usd") or 0) + (row.get("short_usd") or 0))
    size = (top.get("long_usd") or 0) + (top.get("short_usd") or 0)
    return {"price": _mid(top), "share": size / total, "usd": size, "kind": "observed_liquidation_prints"}


def compare(realized_places, model_clusters):
    """Model kümesini aynı yöndeki gerçekleşen kovaya yaklaştırır. Tutarları birleştirmez."""
    notes = []
    for cluster in model_clusters or []:
        price = cluster.get("price")
        same = [row for row in realized_places or [] if row.get("side") == cluster.get("side") and row.get("price")]
        if not price or not same:
            notes.append({"side": cluster.get("side"), "model_price": price, "model_usd": cluster.get("usd"),
                          "realized_price": None, "distance_pct": None,
                          "note": "Bu yönde gerçekleşen baskı yok. Model tek başına duruyor."})
            continue
        nearest = min(same, key=lambda row: abs(row["price"] - price))
        notes.append({"side": cluster.get("side"), "model_price": price, "model_usd": cluster.get("usd"),
                      "realized_price": nearest["price"], "realized_usd": nearest.get("usd"),
                      "distance_pct": (nearest["price"] / price - 1) * 100,
                      "note": "Mesafe, model fiyatı ile gerçekleşen kovanın farkıdır. Toplam risk değildir."})
    return notes


def summarize(realized, price):
    bins = []
    for row in realized.get("bins") or []:
        if row.get("lo") is None or row.get("hi") is None:
            continue
        bins.append({**row, "mid": _mid(row)})
    return {"coin": realized.get("coin"), "window": realized.get("window"),
            "kind": "observed_liquidation_prints", "model_included": False,
            "status": realized.get("status", "available"), "error": realized.get("error"),
            "count": None if realized.get("status") == "unavailable" else realized.get("count", 0),
            "total_long": realized.get("total_long", 0),
            "total_short": realized.get("total_short", 0), "by_venue": realized.get("by_venue") or {},
            "places": places(bins, price), "concentration": concentration(bins),
            "reference_price": price,
            "method": "Exchange-printed liquidations only. The leverage heatmap is not added to these totals."}


async def report(coin, window="4h"):
    if window not in heatmap.WINDOWS:
        raise ValueError(window)

    async def build():
        realized_task = asyncio.create_task(heatmap.realized(coin, window))
        model_task = asyncio.create_task(heatmap.model(coin, window))
        realized, model = await asyncio.gather(realized_task, model_task, return_exceptions=True)
        if isinstance(realized, Exception):
            realized_doc = {"status": "unavailable", "error": type(realized).__name__, "bins": [],
                            "kind": "observed_liquidation_prints", "total_long": None, "total_short": None}
        else:
            realized_doc = realized
        if isinstance(model, Exception):
            model_doc = {"status": "unavailable", "error": type(model).__name__, "kind": "assumed_leverage_model",
                         "clusters": [], "not_exchange_liquidations": True}
            price = None
        else:
            model_doc = model
            price = model.get("price")
        summary = summarize(realized_doc if not isinstance(realized, Exception) else realized_doc, price)
        model_view = {"kind": "assumed_leverage_model", "not_exchange_liquidations": True,
                      "status": model_doc.get("status", "available"), "error": model_doc.get("error"),
                      "price": model_doc.get("price"), "venues_used": model_doc.get("venues_used"),
                      "missing_sources": model_doc.get("missing_sources", []),
                      "last_closed_ms": model_doc.get("last_closed_ms"),
                      "clusters": model_doc.get("clusters") or [],
                      "generated_utc": model_doc.get("generated_utc")}
        return {"coin": coin, "window": window, "realized": summary, "model": model_view,
                "comparison": compare(summary["places"], model_view["clusters"]),
                "signal": None, "automatic_execution": False,
                "limitations": [
                    "Gerçekleşen kovalar borsanın yayınladığı tasfiye kayıtlarıdır. Borsalar olayları eksik bırakabilir.",
                    "Model, açık pozisyon artışına varsayılan kaldıraç dağıtır. Gerçek tasfiye seviyesi değildir.",
                    "İki haritanın USD tutarı toplanmaz.",
                    "Hyperliquid public tasfiye akışı olmadığı için bu haritaya yazılmaz.",
                ]}

    return await http.cached(f"liqmap:{coin}:{window}", 90, build)
