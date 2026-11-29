import json
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock
import pytest
from md import onchain

@pytest.mark.parametrize('value', [float('nan'), float('inf'), -1, True, 10**1000])
def test_invalid_network_numbers(value):
    assert onchain._num(value) is None

@pytest.mark.parametrize('value', ['0x-1', '0x+1', '0x', '0x 1'])
def test_invalid_hex(value):
    assert onchain._hex_int(value) is None

def test_empty_bitcoin_feed_is_not_available():
    with pytest.raises(ValueError):
        onchain.parse_btc({}, {}, [])

def test_missing_bitcoin_sample_is_partial():
    result = onchain.parse_btc({'fastestFee': 1}, {'count': 0, 'vsize': 0}, None)
    assert result['status'] == 'partial'
    assert result['unconfirmed_count'] == 0
    assert result['recent_value_btc'] is None

@pytest.mark.parametrize('used,limit', [(101,100),(0,0)])
def test_invalid_ethereum_gas(used, limit):
    with pytest.raises(ValueError):
        onchain.parse_eth({'number':'0x1','baseFeePerGas':'0x1', 'gasUsed':hex(used),'gasLimit':hex(limit)})

@pytest.mark.asyncio
async def test_bitcoin_optional_failure_keeps_network_metrics(monkeypatch):
    monkeypatch.setattr(onchain, 'asyncio_gather', AsyncMock(return_value=[{'fastestFee':1},{'count':2,'vsize':3},RuntimeError()]))
    result = await onchain._btc()
    assert result['status'] == 'partial'
    assert result['unconfirmed_count'] == 2

class Context:
    def __init__(self, conn): self.conn=conn
    async def __aenter__(self): return self.conn
    async def __aexit__(self,*args): pass

@pytest.mark.asyncio
@pytest.mark.parametrize('age,spacing,status,expected', [(240,60,'available','stale'),(-60,60,'available','stale'),(20,60,'partial','partial'),(20,600,'available','available')])
async def test_snapshot_freshness_and_comparison(monkeypatch,age,spacing,status,expected):
    now=datetime.now(timezone.utc)
    current={'status':status,'unconfirmed_count':5}
    rows=[{'ts':now-timedelta(seconds=age),'data':json.dumps(current)}, {'ts':now-timedelta(seconds=age+spacing),'data':json.dumps({**current,'unconfirmed_count':2})}]
    class Pool:
        def acquire(self): return Context(AsyncMock(fetch=AsyncMock(return_value=rows)))
    monkeypatch.setattr(onchain.db,'pool',Pool())
    result=await onchain.latest('BTC')
    assert result['status']==expected
    if expected=='stale': assert result['headline'] is None
    if expected=='stale' or spacing>120: assert result['change']=={}
