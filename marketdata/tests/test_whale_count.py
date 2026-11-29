import pytest
from md import whales


@pytest.mark.asyncio
async def test_total_observations_are_not_limited_by_trade_list(monkeypatch):
    class Connection:
        async def fetch(self, query, *args):
            if 'observed_minutes' in query:
                return []
            if 'AS buy_count' in query:
                return [dict(venue='binance', market='perp', buy_usd=100, sell_usd=50,
                             buy_count=31, sell_count=12)]
            assert args[5] == 20
            return []

    class Acquire:
        async def __aenter__(self):
            return Connection()
        async def __aexit__(self, *args):
            pass

    class Pool:
        def acquire(self):
            return Acquire()

    monkeypatch.setattr(whales.db, 'pool', Pool())
    report = await whales.report('BTC', '15m', limit=20)
    assert report['total_count'] == 43
    assert report['trades'] == []
