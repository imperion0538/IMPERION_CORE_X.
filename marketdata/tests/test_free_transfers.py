import time
from unittest.mock import AsyncMock
import pytest
from md import large_transfers as transfers

TX='a'*64

def btc(value=2_000_000_000):
    return {'txid':TX,'vin':[{'prevout':{'scriptpubkey_address':'sender'}}],
            'vout':[{'value':value,'scriptpubkey_address':'receiver'}]}

def test_btc_output_total_never_claims_buy_or_exchange():
    events=transfers.bitcoin_events([btc()],{'height':1,'timestamp':2})
    assert events[0]['amount']==20
    assert events[0]['direction']=='unknown'
    assert events[0]['measurement']=='output_total_including_possible_change'

def test_btc_coinbase_negative_and_small_excluded():
    reward=btc();reward['vin']=[{'is_coinbase':True}]
    assert transfers.bitcoin_events([reward,btc(-1),btc(1)],{'height':1,'timestamp':2})==[]

@pytest.mark.parametrize('status,hash_matches,expected', [('0x1',True,3),('0x0',True,0),('0x1',False,0)])
@pytest.mark.asyncio
async def test_eth_requires_success_receipt_in_same_block(monkeypatch,status,hash_matches,expected):
    tx={'hash':'0x'+TX,'value':hex(200*10**18),'from':'sender','to':'receiver'}
    async def rpc(url, body):
        if body['method']=='eth_getBlockByNumber':
            return {'result':{'number':'0x3','timestamp':hex(int(time.time())), 'hash':'0x'+'b'*64,'transactions':[tx]}}
        return {'result':{'status':status,'transactionHash':tx['hash'],'blockHash':'0x'+('b' if hash_matches else 'c')*64}}
    monkeypatch.setattr(transfers.http,'post',rpc)
    result=await transfers.ethereum()
    assert len(result['events'])==expected
    assert result['status']=='sampled'


def test_usd_estimate_uses_fresh_spot_only(monkeypatch):
    now=time.time()
    monkeypatch.setattr(transfers.state,'last_price',{('x','spot','ETH'):(100,now-61),('y','perp','ETH'):(200,now)})
    assert transfers.price('ETH') is None
    transfers.state.last_price[('z','spot','ETH')]=(300,now)
    assert transfers.price('ETH')==300
