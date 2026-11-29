import pytest
from md import rest


def test_dvol_requires_timestamped_history_not_array_position():
    now = 100_000_000
    r = rest.volatility_snapshot([[now,0,0,0,50]], now)
    assert r['dvol'] == 50 and r['dvol_24h_ago'] is None
    r = rest.volatility_snapshot([[now,0,0,0,50],[now-86400000,0,0,0,40]],now)
    assert r['dvol_24h_ago'] == 40
    assert rest.volatility_snapshot([[now-7200001,0,0,0,50]],now)['dvol_status'] == 'stale'
    assert rest.volatility_snapshot([[now+1,0,0,0,50],[now,0,0,0,float('nan')]],now)['dvol'] is None


@pytest.mark.asyncio
async def test_dvol_outage_preserves_chain_and_max_pain(monkeypatch):
    async def get(url, params):
        if url.endswith('get_index_price'):
            return {'result':{'index_price':100}}
        if url.endswith('get_book_summary_by_currency'):
            return {'result':[{'instrument_name':'BTC-30DEC30-100-C','open_interest':5,
                               'mark_iv':50,'underlying_price':100,'interest_rate':0}]}
        if url.endswith('ticker'):
            return {'result':{'timestamp':1000,'greeks':{'delta':.5}}}
        raise RuntimeError('DVOL unavailable')
    async def no_sleep(*args):
        pass
    monkeypatch.setattr(rest.http,'get',get)
    monkeypatch.setattr(rest.asyncio,'sleep',no_sleep)
    out = await rest.options_summary('BTC')
    assert out['oi_usd'] == 500 and out['expiries'][0]['max_pain'] == 100
    assert out['dvol'] is None and out['dvol_status'] == 'unavailable'
    assert out['put_call'] == 0
