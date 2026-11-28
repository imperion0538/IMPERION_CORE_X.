"""Public zincir durumu. Borsa cüzdanı, etiket ve net akış üretilmez.

Bitcoin: mempool.space ücret, onaysız işlem ve son görülen işlem değeri.
Ethereum: public yürütme düğümünden son bloğun taban ücreti ve gaz doluluğu.
Diğer coinler için satır açılmaz.
"""
import logging
import asyncio
import os
from datetime import datetime, timezone

from . import db, http

log = logging.getLogger("onchain")
UTC = timezone.utc
ETH_RPCS = ("https://ethereum-rpc.publicnode.com", "https://eth.drpc.org", "https://eth.llamarpc.com")
LIMITATIONS = [
    "Cüzdan etiketi, borsa net akışı ve kimliği bilinen transfer yoktur.",
    "Bitcoin alanı son görülen mempool işlemlerinin değeridir. Borsaya giriş veya çıkış değildir.",
    "Ethereum alanı son bloğun taban ücreti ve gaz doluluğudur. Adres bakiyesi değildir.",
]


def _num(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def _hex_int(value):
    if not isinstance(value, str) or not value.startswith("0x"):
        return None
    try:
        return int(value, 16)
    except ValueError:
        return None


def parse_btc(fees, mempool, recent):
    if not isinstance(fees, dict) or not isinstance(mempool, dict):
        raise ValueError("btc feed shape")
    values = []
    count = 0
    if isinstance(recent, list):
        count = len(recent)
        for row in recent:
            if isinstance(row, dict) and _num(row.get("value")) is not None:
                values.append(row["value"])
    return {"status": "available", "chain": "bitcoin", "source": "mempool.space",
            "url": "https://mempool.space/",
            "unconfirmed_count": _num(mempool.get("count")),
            "unconfirmed_vsize": _num(mempool.get("vsize")),
            "fastest_fee": _num(fees.get("fastestFee")),
            "recent_tx_count": count if isinstance(recent, list) else None,
            "recent_value_btc": sum(values) / 1e8 if values else None,
            "not_exchange_flow": True}


def parse_eth(block):
    if not isinstance(block, dict):
        raise ValueError("eth block shape")
    used, limit = _hex_int(block.get("gasUsed")), _hex_int(block.get("gasLimit"))
    base = _hex_int(block.get("baseFeePerGas"))
    number = _hex_int(block.get("number"))
    if base is None and used is None:
        raise ValueError("eth block empty")
    return {"status": "available", "chain": "ethereum", "source": "execution-rpc",
            "block": number, "base_fee_gwei": base / 1e9 if base is not None else None,
            "gas_used_ratio": used / limit if used is not None and limit else None,
            "not_exchange_flow": True}


def change(current, previous):
    if not current or not previous:
        return {}
    out = {}
    for key in ("unconfirmed_count", "unconfirmed_vsize", "fastest_fee", "recent_value_btc", "base_fee_gwei", "gas_used_ratio"):
        now, before = current.get(key), previous.get(key)
        if now is None or before is None:
            continue
        out[key] = now - before
    return out


def headline(coin, current, delta):
    if not current or current.get("status") != "available":
        return None
    if coin == "BTC" and current.get("unconfirmed_count") is not None:
        recent = current.get("recent_value_btc")
        recent_txt = f" · son görülen {recent:.2f} BTC" if recent is not None else ""
        moved = ""
        if delta and delta.get("unconfirmed_count") is not None:
            moved = f" · değişim {delta['unconfirmed_count']:+.0f}"
        return f"Bitcoin onaysız {current['unconfirmed_count']:.0f}{moved}{recent_txt}. Borsa akışı değildir."
    if coin == "ETH" and current.get("base_fee_gwei") is not None:
        ratio = current.get("gas_used_ratio")
        fill = f" · gaz doluluk %{ratio * 100:.0f}" if ratio is not None else ""
        return f"Ethereum taban ücret {current['base_fee_gwei']:.2f} gwei{fill}. Adres bakiyesi değildir."
    return None


async def _btc():
    fees, mempool, recent = await asyncio_gather()
    return parse_btc(fees, mempool, recent)


async def asyncio_gather():
    import asyncio
    return await asyncio.gather(
        http.get("https://mempool.space/api/v1/fees/recommended"),
        http.get("https://mempool.space/api/mempool"),
        http.get("https://mempool.space/api/mempool/recent"))


async def _eth():
    body = {"jsonrpc": "2.0", "id": 1, "method": "eth_getBlockByNumber", "params": ["latest", False]}
    configured = os.environ.get("ETH_RPC_URL")
    urls = ([configured] if configured else []) + list(ETH_RPCS)
    async def read(url):
        payload = await asyncio.wait_for(http.post(url, body), 7)
        block = payload.get("result")
        result = parse_eth(block)
        stamp = _hex_int(block.get("timestamp"))
        if stamp is None or not 0 <= datetime.now(UTC).timestamp()-stamp <= 180:
            raise ValueError("stale eth block")
        # Configured URLs can contain credentials; never return them in public data.
        return {**result, "block_utc": datetime.fromtimestamp(stamp, UTC).isoformat(),
                "url": "configured Ethereum RPC" if url == configured else url}
    tasks = [asyncio.create_task(read(url)) for url in urls]
    try:
        for task in asyncio.as_completed(tasks):
            try:
                return await task
            except Exception:
                continue
        raise ValueError("all Ethereum RPC sources unavailable")
    finally:
        for task in tasks:
            if not task.done(): task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)



async def _store(coin, data):
    ts = datetime.now(UTC).replace(second=0, microsecond=0)
    import json
    async with db.pool.acquire() as conn:
        await conn.execute(
            """INSERT INTO onchain_snap (ts, coin, chain, data) VALUES ($1,$2,$3,$4::jsonb)
               ON CONFLICT (coin, ts) DO UPDATE SET chain=EXCLUDED.chain, data=EXCLUDED.data""",
            ts, coin, data["chain"], json.dumps(data))


async def poll():
    import asyncio
    while True:
        for coin, fetch in (("BTC", _btc), ("ETH", _eth)):
            try:
                await _store(coin, await fetch())
            except Exception as exc:
                log.warning("onchain %s: %s", coin, type(exc).__name__)
        await asyncio.sleep(60)


async def latest(coin):
    if coin not in ("BTC", "ETH"):
        return {"coin": coin, "status": "unsupported", "headline": None,
                "reason": "Public zincir akışı yalnız BTC ve ETH içindir. Cüzdan etiketi üretilmez.",
                "limitations": LIMITATIONS, "signal": None, "automatic_execution": False}
    if db.pool is None:
        return {"coin": coin, "status": "unavailable", "headline": None, "limitations": LIMITATIONS,
                "signal": None, "automatic_execution": False}
    async with db.pool.acquire() as conn:
        rows = await conn.fetch("SELECT ts, data FROM onchain_snap WHERE coin=$1 ORDER BY ts DESC LIMIT 2", coin)
    if not rows:
        return {"coin": coin, "status": "unavailable", "headline": None, "limitations": LIMITATIONS,
                "signal": None, "automatic_execution": False}
    import json
    current = json.loads(rows[0]["data"])
    previous = json.loads(rows[1]["data"]) if len(rows) > 1 else None
    delta = change(current, previous)
    age = max(0, (datetime.now(UTC) - rows[0]["ts"]).total_seconds())
    return {"coin": coin, "status": "available" if age <= 180 else "stale", "age_seconds": age,
            "snapshot_utc": rows[0]["ts"].isoformat(), "current": current, "change": delta,
            "headline": headline(coin, current, delta), "limitations": LIMITATIONS,
            "signal": None, "automatic_execution": False}
