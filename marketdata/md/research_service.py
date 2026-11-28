"""One evidence-linked dossier shared by HTTP, dashboard and Telegram."""
import asyncio
import json
import os
import time
from datetime import datetime, timezone
from . import candles, config, http, intelligence, livebook
from . import research_engine as engine, research_providers as providers, research_store

_books = {}


async def generate(coin):
    async def build():
        report = await intelligence.generate(coin)
        # Existing generated report carries raw closed bars; reuse rather than refetch.
        frame = report.get('timeframes', {}).get('15m') or {}
        rows = frame.get('candles') or []
        # Reuse the full cached candle frame, not the display's last-100-bar excerpt.
        # This supplies a complete previous UTC session even late in the current day.
        try:
            full = await asyncio.wait_for(candles.load(coin, '15m', 300), 12)
            rows = full['rows']
            frame = {**frame, 'source': full['source'], 'gaps': full['gaps'],
                     'closed_utc': datetime.fromtimestamp(rows[-1]['close_ts'], timezone.utc).isoformat()}
        except Exception:
            pass
        jobs = {c: candles.load(c, '1h', 180) for c in set(config.COINS) | {'BTC', 'ETH'}}
        values = await asyncio.gather(*(asyncio.wait_for(j, 12) for j in jobs.values()), return_exceptions=True)
        aligned = {c: v for c, v in zip(jobs, values) if isinstance(v, dict)}
        try:
            sectors = json.loads(os.environ.get('RESEARCH_SECTORS_JSON', '{}'))
            if not isinstance(sectors, dict) or any(not isinstance(k, str) or not isinstance(v, str) for k, v in sectors.items()): raise ValueError()
            sector_status = 'configured' if sectors else 'not_configured'
        except (ValueError, TypeError): sectors = {}; sector_status = 'invalid_configuration'
        now = time.time()
        options = report.get('options') or {}
        layers = {
            'regime': engine.regime(rows), 'structure': engine.structure(rows),
            'flow': {'status': 'available' if report.get('flows') else 'unavailable', 'windows': report.get('flows'),
                     'method': 'Observed closed-minute spot/perp flow with coverage gates; absorption candidates require confirmation.'},
            'liquidity': engine.liquidity_change(_books.setdefault(coin, {}), livebook.snapshot(coin), now),
            'positioning': engine.positioning(report),
            'options': {'status': 'stale' if options.get('stale') else 'available' if options.get('volatility_surface') else 'unavailable',
                        'snapshot_utc': options.get('snapshot_utc'), 'surface': options.get('volatility_surface'),
                        'exchange_greeks': options.get('exchange_greeks'), 'method': options.get('greeks_model', 'Deribit option observations')},
            'relative_strength': {**engine.relative_strength(aligned, sectors), 'sector_configuration': sector_status},
            'events': providers.events(os.environ.get('RESEARCH_EVENTS_JSON'), now),
            'entity_flows': providers.entity_observations(os.environ.get('RESEARCH_ENTITY_OBSERVATIONS_JSON'), coin, now),
            'context': {'status': 'partial', 'sources': report.get('external_context'), 'method': 'Independently bounded public feeds; source availability is reported separately.'},
        }
        counters = list(report['assessment']['counter_evidence'])
        blockers = list(report['assessment']['blockers'])
        if layers['regime']['status'] != 'available': blockers.append('Rejim için kesintisiz kapanmış mum geçmişi yetersiz.')
        if frame.get('gaps') or not rows or now-rows[-1]['close_ts'] > 1020:
            blockers.append('Fiyat yapısının mumları eksik veya eski.')
        ev = []
        for key, value in layers.items():
            stamp = frame.get('closed_utc') if key in ('regime', 'structure') else value.get('snapshot_utc')
            source = frame.get('source') if key in ('regime', 'structure') else {
                'options': 'Deribit', 'flow': 'closed-minute exchange trades', 'liquidity': 'live L2 feeds',
                'positioning': 'public derivative snapshots', 'relative_strength': 'timestamp-aligned exchange candles',
                'events': 'operator-sourced events', 'entity_flows': 'operator-supplied provider observations',
                'context': 'individually labeled public sources'}.get(key)
            ev.append({'id': key, 'source': source, 'observed_utc': stamp,
                       'assembled_utc': report['generated_utc'], 'status': value['status'], 'method_version': engine.VERSION,
                       'method': value.get('method', 'See structured observation fields; timestamp may differ by source.'),
                       'coverage': {'candles': len(rows), 'gaps': frame.get('gaps')} if key in ('regime', 'structure') else
                                   {'source_metadata': 'layers.'+key, 'simultaneous_snapshot': False},
                       'finding_hash': engine.digest(value)})
        decision = 'VERİ YETERSİZ' if blockers else report['assessment']['state']
        doc = {'version': engine.VERSION, 'coin': coin, 'generated_utc': report['generated_utc'],
               'layers': layers, 'evidence': ev, 'counter_evidence': counters, 'blockers': blockers,
               'decision': decision, 'hypothesis': {'text': layers['positioning'].get('hypothesis'), 'evidence_ids': ['positioning', 'flow', 'regime']},
               'scenarios': engine.scenarios({**report, 'assessment': {**report['assessment'], 'blockers': blockers}}, now),
               'cost_assumptions': {k: v for k, v in research_store.settings().items() if k != 'retention_days'},
               'observed_costs': report.get('dossier', {}).get('cost', []),
               'event_risk': [r for r in layers['events'].get('events', []) if r['coin'] in (coin, 'ALL') and -60 <= r['minutes_until'] <= 1440],
               'historical_analogy': report.get('historical_evidence'),
               'automatic_execution': False, 'live_success_probability': None}
        doc['critic'] = engine.critic(doc)
        if doc['critic']['abstain']: doc['decision'] = 'VERİ YETERSİZ'; doc['scenarios'] = []
        doc['language_synthesis'] = await providers.synthesize(doc)
        doc['limitations'] = ['Araştırma ve koşullu senaryolar; emir veya gerçekleşmiş PnL değildir.',
                              'Rejim, yapı ve emilim çıkarımları yöntem varsayımlarına bağlıdır.',
                              'Funding sonuçlarda kapsam doğrulandığında modellenir; kapsam yoksa tam net sonuç boş kalır.',
                              'LLM metni etkinse ayrıca doğrulanmalıdır; karar kural tabanlıdır.']
        doc['id'] = engine.digest(doc)
        return doc
    return await http.cached('research-v3:'+coin, 60, build)


def text(doc):
    # Plain text shared by UI and Telegram document. No HTML parsing of provider strings.
    lines = [f"IMPERION CORE · {doc['coin']} araştırma dosyası", f"{doc['generated_utc']} · {doc['id'][:16]}",
             'Durum: '+doc['decision'], 'Rejim: '+str(doc['layers']['regime'].get('regime')),
             doc['hypothesis']['text'] or 'Pozisyonlanma yorumu için veri yetersiz.']
    for s in doc['scenarios']:
        lines.append(f"{s['name']}: teyit {s['trigger']:.4f}; geçersizlik {s['invalidation']:.4f}; araştırma hedefi {s['target']:.4f}.")
    for s in doc['counter_evidence']: lines.append('Karşı kanıt: '+s)
    for s in doc['blockers']: lines.append('Engel: '+s)
    for r in doc['critic']['warnings']: lines.append(f"Kaynak kontrolü [{r['evidence_id']}]: {r['reason']}")
    lines.extend(doc['limitations'])
    return '\n'.join(lines)
