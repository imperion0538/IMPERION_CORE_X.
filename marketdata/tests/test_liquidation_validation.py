import pytest
from md import heatmap, http, liquidation_map


@pytest.mark.asyncio
async def test_failed_realized_feed_is_unknown_not_zero(monkeypatch):
    async def fail(*args):
        raise RuntimeError('database unavailable')
    async def model(*args):
        return {'price': 100, 'clusters': [], 'venues_used': {'binance': 2}}
    async def uncached(key, ttl, build):
        return await build()
    monkeypatch.setattr(heatmap, 'realized', fail)
    monkeypatch.setattr(heatmap, 'model', model)
    monkeypatch.setattr(http, 'cached', uncached)
    report = await liquidation_map.report('BTC')
    observed = report['realized']
    assert observed['status'] == 'unavailable'
    assert observed['count'] is None
    assert observed['total_long'] is None and observed['total_short'] is None
    assert observed['error'] == 'RuntimeError'
    assert report['model']['status'] == 'available'


def test_realized_summary_never_adds_model_and_preserves_totals():
    source = {'coin':'BTC', 'window':'4h', 'count':2, 'total_long':30, 'total_short':70,
              'bins':[{'lo':90,'hi':91,'long_usd':30,'short_usd':0},
                      {'lo':110,'hi':111,'long_usd':0,'short_usd':70}]}
    out = liquidation_map.summarize(source, 100)
    assert out['total_long'] == 30 and out['total_short'] == 70
    assert out['model_included'] is False
    assert out['concentration']['share'] == .7
    assert [x['side'] for x in out['places']] == ['long','short']


@pytest.mark.asyncio
@pytest.mark.parametrize('missing,stale,expected', [(True,False,'insufficient_data'), (False,True,'stale'), (False,False,'available')])
async def test_model_requires_observed_oi_and_fresh_closed_prices(monkeypatch, missing, stale, expected):
    async def prices(*args):
        return {0:(100,100,100),300000:(100,100,100)}
    async def oi(*args):
        return {} if missing else {0:1000,300000:2000}
    async def uncached(key, ttl, build):
        return await build()
    monkeypatch.setattr(heatmap, '_klines', prices)
    for name in ('_oi_binance','_oi_bybit','_oi_okx'):
        monkeypatch.setattr(heatmap, name, oi)
    monkeypatch.setattr(http, 'cached', uncached)
    monkeypatch.setattr(heatmap.time, 'time', lambda: 2000 if stale else 601)
    report = await heatmap.model('BTC','4h')
    assert report['status'] == expected
    if missing or stale:
        assert report['bins'] == [] and report['clusters'] == [] and report['venues_used'] == {}
    else:
        assert report['bins'] and report['clusters'] and len(report['venues_used']) == 3


@pytest.mark.asyncio
async def test_okx_net_liquidation_uses_order_direction(monkeypatch):
    from md import config, ws
    seen = []
    monkeypatch.setattr(config, 'COINS', ['BTC'])
    monkeypatch.setitem(config.OKX_CTVAL, 'BTC', .01)
    async def save(venue, coin, side, price, qty, ts):
        seen.append((side, qty))
    async def stream(name, url, on_open, on_msg, *args):
        await on_msg(None, {'arg':{'channel':'liquidation-orders'},'data':[
            {'instId':'BTC-USDT-SWAP', 'details':[
                {'posSide':'net','side':'sell','bkPx':'100','sz':'2','ts':'1000'},
                {'posSide':'net','side':'buy','bkPx':'100','sz':'3','ts':'1000'},
                {'posSide':'long','side':'sell','bkPx':'100','sz':'4','ts':'1000'}]}]})
    monkeypatch.setattr(ws, 'save_liq', save)
    monkeypatch.setattr(ws, 'run_stream', stream)
    await ws.okx()
    assert seen == [('long', .02), ('short', .03), ('long', .04)]
