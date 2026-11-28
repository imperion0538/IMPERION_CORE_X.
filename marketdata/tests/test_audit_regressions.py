"""Regressions found by tracing the reference dashboard's data paths."""
import math
from types import SimpleNamespace
import pytest
from md import analysis,derivfeed,state,heatmap,http,option_metrics,scoring


def kline(i,close=None,period=60000):
    c=100+i*.01 if close is None else close
    return [i*period,str(c),str(c+1),str(c-1),str(c),'1',(i+1)*period-1]


def test_closed_returns_exclude_open_bar_and_use_exact_horizons():
    rows=[kline(i) for i in range(242)]
    rows[-1][4]='99999'
    price,changes=analysis.closed_returns(rows,241*60000+100)
    assert price==float(rows[240][4])
    assert changes['1h']==pytest.approx((price/float(rows[180][4])-1)*100)
    assert changes['4h']==pytest.approx((price/float(rows[0][4])-1)*100)
    rows.pop(180)
    assert analysis.closed_returns(rows,241*60000+100)[1]['1h'] is None


def test_correlation_requires_timestamp_alignment_and_closed_history():
    base=[kline(i,period=3600000) for i in range(170)]
    same=analysis.aligned_correlation(base,base)
    assert same['corr']==pytest.approx(1) and same['beta']==pytest.approx(1)
    assert analysis.aligned_correlation(base,base[::2]) is None
    assert analysis.aligned_correlation([],base) is None
    flat=[kline(i,close=100,period=3600000) for i in range(170)]
    assert analysis.aligned_correlation(base,flat)['corr'] is None


def test_fresh_price_cannot_refresh_stale_oi_or_funding():
    venues={'binance':{'price':100,'oi_usd':1000,'funding_8h':.001,'age_seconds':900,'snapshot_utc':'old'}}
    live={('binance','BTC'):{'price':101,'price_ts':999,'price_transport':'websocket'}}
    out=derivfeed.overlay_live(venues,live,'BTC',1000)['binance']
    assert out['price']==101 and out['oi_usd'] is None and out['funding_8h'] is None
    assert out['field_age_seconds']['oi_usd']==900


def test_persisted_field_age_survives_fresh_row_timestamp():
    venues={'x':{'price':10,'oi_usd':100,'funding_8h':.01,'age_seconds':5,
                 '_field_observed_epoch':{'oi_usd':1,'funding_8h':2,'price':999}}}
    out=derivfeed.overlay_live(venues,{},'BTC',1000)['x']
    assert out['oi_usd'] is None and out['funding_8h'] is None and out['price']==10


@pytest.mark.parametrize('field,value',[('price',float('nan')),('oi_usd',-1),('funding_8h',float('inf'))])
def test_derivative_input_rejects_invalid_numbers(field,value):
    with pytest.raises(ValueError):state.note_deriv('fixture','BTC',**{field:value})


def test_missing_data_does_not_produce_neutral_direction_score():
    assert scoring.score_direction({})['score'] is None
    assert scoring.score_direction({'price_change_pct':{'4h':None}})['status']=='insufficient_data'


@pytest.mark.asyncio
async def test_altcoin_base_failure_is_not_an_exception(monkeypatch):
    async def fail(*a,**kw):raise RuntimeError('source offline')
    async def cache(k,t,fn):return await fn()
    monkeypatch.setattr(http,'get',fail);monkeypatch.setattr(http,'cached',cache)
    assert await analysis.alts('BTC')==[]


@pytest.mark.asyncio
async def test_partial_analysis_survives_downstream_failures(monkeypatch):
    async def fail(*a,**kw):raise RuntimeError('unavailable')
    async def cache(k,t,fn):return await fn()
    for name in ('price_changes','deriv','flows','options','price_structure','ticker24h'):
        monkeypatch.setattr(analysis,name,fail)
    monkeypatch.setattr(analysis.heatmap,'model',fail)
    monkeypatch.setattr(analysis.orderbook,'latest',fail)
    monkeypatch.setattr(http,'cached',cache)
    result=await analysis.analysis('BTC')
    assert result['price'] is None
    assert all(v=='error' for v in result['source_status'].values())
    assert result['summary']


@pytest.mark.asyncio
async def test_heat_model_rejects_unclosed_candle(monkeypatch):
    async def rows(*a,**kw):return [kline(0,period=300000),kline(1,close=999,period=300000)]
    monkeypatch.setattr(http,'get',rows)
    monkeypatch.setattr(heatmap.time,'time',lambda:350)
    out=await heatmap._klines('BTC','5m',0)
    assert list(out)==[0]


def test_no_call_oi_has_no_invented_put_call_ratio():
    row={'strike':100,'side':'P','oi':5,'forward':100,'iv':.5,'rate':0}
    out=option_metrics.expiry_metrics([row],100,86400)
    assert out['put_call'] is None


@pytest.mark.asyncio
async def test_ethereum_fallback_uses_fresh_block_and_redacts_configured_rpc(monkeypatch):
    import time
    from md import onchain
    now=int(time.time())
    monkeypatch.setenv('ETH_RPC_URL','https://private.example/secret')
    async def reply(url,body):
        if url!='https://private.example/secret':raise ValueError('offline')
        return {'result':{'number':'0x1','timestamp':hex(now),'baseFeePerGas':'0x3b9aca00','gasUsed':'0x5','gasLimit':'0xa'}}
    monkeypatch.setattr(http,'post',reply)
    result=await onchain._eth()
    assert result['base_fee_gwei']==1
    assert result['gas_used_ratio']==.5
    assert 'secret' not in str(result)


def test_reference_art_and_frame_coordinates_preserved():
    import re,base64,hashlib
    from pathlib import Path
    text=(Path(__file__).parents[1]/'md/static/panel.html').read_text()
    art=re.search(r'data:image/\w+;base64,([A-Za-z0-9+/=]+)',text).group(1)
    assert hashlib.sha256(base64.b64decode(art)).hexdigest()=='cfd3cf3fa21b17c3d1babda55af18abd820c75d4920ccf4c4a4f7e731d131366'
    assert "['candles',852,175,404,171" in text
    assert "['heat',852,366,404,163" in text
    assert "['trades',1092,689,433,139" in text
    assert 'style="position:fixed;z-index:9' not in text



def test_ta_without_pivots_uses_observed_extremes_not_arbitrary_one_percent():
    from md import ta
    cs=[(i,100+i,100.5+i,99.5+i,100+i,10,5) for i in range(100)]
    result=ta.analyze(cs)
    assert result['level_sources']['resistance']=='observed range high'
    assert sum(result['resistance'])/2==max(c[2] for c in cs)
    assert sum(result['support'])/2==min(c[3] for c in cs)
