"""Süreç içindeki son işlem fiyatı, türev katmanı ve WebSocket bağlantı sağlığı."""
import time
import math

last_price = {}
stream_health = {}
# (venue, coin) -> price / oi_usd / funding_8h and the epoch each field was observed.
live_deriv = {}


def touch(stream: str):
    h = stream_health.setdefault(stream, {"last_msg": 0, "connected": False, "reconnects": 0, "msgs": 0})
    h["last_msg"] = time.time(); h["msgs"] += 1; h["connected"] = True


def note_deriv(venue, coin, *, price=None, oi_usd=None, funding_8h=None, transport="websocket", extra=None, now=None):
    """Alan bazında yazar. Eksik alan, daha önce gelen değeri silmez."""
    now = time.time() if now is None else now
    for field,value in (("price",price),("oi_usd",oi_usd),("funding_8h",funding_8h)):
        if value is not None and (not math.isfinite(float(value)) or (field == "price" and float(value) <= 0) or (field == "oi_usd" and float(value) < 0)):
            raise ValueError("invalid derivative field")
    row = live_deriv.setdefault((venue, coin), {})
    if price is not None:
        row["price"] = float(price)
        row["price_ts"] = now
        row["price_transport"] = transport
    if oi_usd is not None:
        row["oi_usd"] = float(oi_usd)
        row["oi_ts"] = now
        row["oi_transport"] = transport
    if funding_8h is not None:
        row["funding_8h"] = float(funding_8h)
        row["funding_ts"] = now
        row["funding_transport"] = transport
    if extra:
        row.setdefault("extra", {}).update(extra)
    return row
