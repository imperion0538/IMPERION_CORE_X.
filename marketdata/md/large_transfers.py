"""Subscription-free native transfers. Sample coverage is explicit; no wallet identity inferred."""
import asyncio
import json
import logging
import math
import time
from datetime import datetime, timezone
from . import db, http, onchain, state

UTC = timezone.utc
log = logging.getLogger('large_transfers')
THRESHOLDS = {'BTC': 10.0, 'ETH': 100.0}
LIMITATIONS = ('Büyük transfer alım/satım değildir; adres sahibinin kimliği bilinmez. '
                'BTC çıktı toplamı para üstü ve kendi cüzdanına transfer içerebilir. '
                'ETH yalnız başarılı yerel ETH transferlerini kapsar; token ve iç çağrılar dahil değildir. '
                'Örneklem tüm ağın veya borsaların net akışı değildir; bloklar yeniden düzenlenebilir.')


def _hash(value, size=64, prefix=False):
    if not isinstance(value, str): return False
    raw = value[2:] if prefix and value.startswith('0x') else value
    return len(raw) == size and all(c in '0123456789abcdefABCDEF' for c in raw)


def price(coin):
    now = time.time()
    quotes = [p for (_, market, c), (p, ts) in state.last_price.items()
              if c == coin and market == 'spot' and 0 <= now-ts <= 60 and math.isfinite(p) and p > 0]
    return sorted(quotes)[len(quotes)//2] if quotes else None


def bitcoin_events(rows, block):
    events = []
    for tx in rows:
        if not isinstance(tx, dict) or not _hash(tx.get('txid')): continue
        vin, vout = tx.get('vin'), tx.get('vout')
        if not isinstance(vin, list) or not vin or any(x.get('is_coinbase') for x in vin): continue
        if not isinstance(vout, list) or not vout: continue
        values = [onchain._num(x.get('value')) for x in vout if isinstance(x, dict)]
        if len(values) != len(vout) or any(v is None for v in values): continue
        amount = sum(values)/1e8
        if not math.isfinite(amount) or amount < THRESHOLDS['BTC']: continue
        senders = sorted({x.get('prevout', {}).get('scriptpubkey_address') for x in vin
                          if isinstance(x.get('prevout'), dict) and x['prevout'].get('scriptpubkey_address')})
        receivers = sorted({x.get('scriptpubkey_address') for x in vout if x.get('scriptpubkey_address')})
        events.append({'txid':tx['txid'], 'amount':amount, 'from':senders[:3], 'to':receivers[:3],
                       'block':block['height'], 'timestamp':block['timestamp'],
                       'measurement':'output_total_including_possible_change', 'direction':'unknown',
                       'explorer_url':'https://mempool.space/tx/'+tx['txid']})
    return events


async def bitcoin():
    blocks = await http.get('https://mempool.space/api/blocks')
    if not isinstance(blocks, list) or not blocks: raise ValueError('btc blocks missing')
    block = blocks[0]
    if not _hash(block.get('id')) or not isinstance(block.get('tx_count'), int): raise ValueError('btc block invalid')
    async def sample():
        pages = await asyncio.gather(*(http.get(f"https://mempool.space/api/block/{block['id']}/txs/{i}")
                                      for i in range(0, min(block['tx_count'], 200), 25)), return_exceptions=True)
        return [tx for page in pages if isinstance(page, list) for tx in page], sum(isinstance(p, list) for p in pages)
    rows, pages = await http.cached('native-btc:'+block['id'], 300, sample)
    if not rows: raise ValueError('btc transactions unavailable')
    return {'coin':'BTC', 'source':'mempool.space public REST', 'status':'sampled',
            'blocks_scanned':1, 'transactions_scanned':len(rows), 'block_transactions':block['tx_count'],
            'block':block['height'], 'block_utc':datetime.fromtimestamp(block['timestamp'],UTC).isoformat(),
            'scope':'Son Bitcoin bloğunun ilk en fazla 200 işlemi; tüm ağ taraması değildir.',
            'events':bitcoin_events(rows, block)}


async def ethereum():
    async def read(url):
        async def rpc(method, params):
            payload = await asyncio.wait_for(http.post(url, {'jsonrpc':'2.0','id':1,'method':method,'params':params}), 8)
            if not isinstance(payload, dict) or 'result' not in payload: raise ValueError('rpc response')
            return payload['result']
        latest = await rpc('eth_getBlockByNumber', ['latest', True])
        number = onchain._hex_int(latest.get('number'))
        stamp = onchain._hex_int(latest.get('timestamp'))
        if number is None or stamp is None or not 0 <= time.time()-stamp <= 180: raise ValueError('eth stale')
        blocks = [latest]
        # A bounded recent sample is deliberately used on shared public RPCs.
        blocks += await asyncio.gather(*(rpc('eth_getBlockByNumber',[hex(n),True]) for n in range(max(0,number-2),number)))
        events = []; scanned = 0; skipped = 0
        for block in blocks:
            txs = block.get('transactions')
            if not isinstance(txs,list): raise ValueError('eth transaction list')
            scanned += len(txs)
            candidates = []
            for tx in txs:
                if not isinstance(tx,dict): raise ValueError('eth full transactions required')
                value = onchain._hex_int(tx.get('value'))
                if value is not None and value >= int(THRESHOLDS['ETH']*1e18) and _hash(tx.get('hash'),prefix=True):
                    candidates.append(tx)
            skipped += max(0,len(candidates)-20)
            receipts = await asyncio.gather(*(rpc('eth_getTransactionReceipt',[tx['hash']]) for tx in candidates[:20]),return_exceptions=True)
            for tx, receipt in zip(candidates[:20], receipts):
                if isinstance(receipt,Exception) or not isinstance(receipt,dict): skipped += 1; continue
                if receipt.get('blockHash') != block.get('hash') or receipt.get('transactionHash') != tx['hash']: skipped += 1; continue
                if onchain._hex_int(receipt.get('status')) != 1: continue
                events.append({'txid':tx['hash'], 'amount':onchain._hex_int(tx['value'])/1e18,
                               'from':[tx.get('from') or 'unknown'], 'to':[tx.get('to') or 'contract creation'],
                               'block':onchain._hex_int(block.get('number')), 'timestamp':onchain._hex_int(block.get('timestamp')),
                               'measurement':'successful_native_value', 'direction':'unknown',
                               'explorer_url':'https://etherscan.io/tx/'+tx['hash']})
        return {'coin':'ETH','source':'public Ethereum JSON-RPC','status':'sampled','blocks_scanned':len(blocks),
                'transactions_scanned':scanned,'unverified_candidates':skipped,'block':number,
                'block_utc':datetime.fromtimestamp(stamp,UTC).isoformat(),
                'scope':'Son 3 blok; blok başına en fazla 20 büyük işlemin başarı makbuzu doğrulanır. Sürekli tam ağ taraması değildir.',
                'events':events}
    for url in onchain.ETH_RPCS:
        try: return await read(url)
        except Exception: continue
    raise ValueError('public Ethereum sources unavailable')


async def collect(coin, fetch):
    try:
        data = await asyncio.wait_for(fetch(), 45)
        data['generated_utc'] = datetime.now(UTC).isoformat()
        async with db.pool.acquire() as conn:
            await conn.execute('INSERT INTO native_transfer_snap (ts,coin,data) VALUES ($1,$2,$3::jsonb)',
                               datetime.now(UTC),coin,json.dumps(data,allow_nan=False))
    except Exception as exc:
        log.warning('native transfers %s: %s',coin,type(exc).__name__)


async def poll():
    while True:
        await asyncio.gather(collect('BTC',bitcoin),collect('ETH',ethereum))
        await asyncio.sleep(60)


async def report(coin):
    result = {'coin':coin, 'status':'unavailable', 'events':[], 'threshold_native':THRESHOLDS.get(coin),
              'subscription_required':False, 'exchange_netflow':None, 'limitations':LIMITATIONS}
    if coin not in THRESHOLDS: return {**result,'status':'unsupported'}
    if db.pool is None: return result
    async with db.pool.acquire() as conn:
        row = await conn.fetchrow('SELECT ts,data FROM native_transfer_snap WHERE coin=$1 ORDER BY ts DESC LIMIT 1',coin)
    if not row: return result
    data = json.loads(row['data']) if isinstance(row['data'],str) else row['data']
    age = (datetime.now(UTC)-row['ts']).total_seconds()
    quote = price(coin)
    events = [{**e,'usd_estimate':e['amount']*quote if quote else None} for e in data['events']]
    return {**result, **data, 'events':sorted(events,key=lambda x:x['amount'],reverse=True)[:30],
            'age_seconds':age,'status':data['status'] if 0 <= age <= 180 else 'stale',
            'usd_method':'Fresh spot median at display time; not transaction-time valuation.' if quote else None}
