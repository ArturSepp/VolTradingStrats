"""Deribit history readers for the QF weekly inverse-option study.

OCA reconstructs marks by default. SS retains the compact file conventions,
strike selection and account replay. Request 'legacy' for the original reader.
"""

from dataclasses import replace
from pathlib import Path

import numpy as np
import pandas as pd

from .specs import OOS

DEFAULT_READER = 'oca'
READERS = (DEFAULT_READER, 'legacy')

META = ['t', 'K', 'fw', 'forward_age_s', 'C', 'P']
TAPE = ['timestamp', 'trade_seq', 'price', 'mark_price', 'index_price', 'amount', 'iv', 'pair', 'cp', 'K', 't']
COMPACT_PRICES = ['index_price', 'interest_8h', 'interest_1h', 'prev_index_price', 'perp', 'perp_obs', 'mark_proxy', 'delivery']


def _milliseconds(values: pd.Series | pd.Index) -> pd.DatetimeIndex:
    if not pd.api.types.is_integer_dtype(values.dtype) or values.hasnans:
        raise ValueError('Expected integer epoch milliseconds')
    return pd.DatetimeIndex(pd.to_datetime(values, unit='ms', utc=True)).as_unit('ns')


def _expand(meta: pd.DataFrame, tape: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Resolve original zero-based file offsets before any sorting, screening or selection."""
    ids = tape.pair
    if (not pd.api.types.is_integer_dtype(ids) or ids.isna().any()
            or not ids.between(0, len(meta) - 1).all() or not tape.cp.isin([1, -1]).all()):
        raise ValueError('Invalid source row number or option side')
    pos = ids.to_numpy(dtype=np.int64)
    for field in ('t', 'K'):
        if not np.array_equal(tape[field].to_numpy(), meta[field].to_numpy()[pos]):
            raise ValueError(f'Trade does not match the original candidate {field}')

    # This study stored ages in seconds from a millisecond timestamp difference.
    entry = _milliseconds(meta.t)
    age = meta.forward_age_s.to_numpy(dtype=float)
    if not np.isfinite(age).all() or not ((age > 0) & (age <= 86400)).all():
        raise ValueError('Missing or invalid prior dated forward')
    age_ms = np.rint(age * 1000).astype(np.int64)
    if not np.array_equal(age_ms / 1000, age):
        raise ValueError('Dated-forward age is not an exact millisecond interval')
    pairs = pd.DataFrame({
        'entry': entry, 'expiry': entry + pd.Timedelta(days=7), 'strike': meta.K.to_numpy(),
        'forward_price': meta.fw.to_numpy(), 'forward_source': entry - pd.to_timedelta(age_ms, unit='ms'),
        'call': meta.C.to_numpy(), 'put': meta.P.to_numpy(),
    })
    prints = tape[['trade_seq', 'price', 'mark_price', 'index_price', 'amount', 'iv', 'K']].rename(
        columns={'iv': 'trade_iv_pct', 'K': 'strike'}
    )
    prints['contract'] = np.where(tape.cp.eq(1), pairs.call.to_numpy()[pos], pairs.put.to_numpy()[pos])
    prints['entry'] = _milliseconds(tape.t)
    prints['expiry'] = pairs.expiry.array.take(pos)
    prints['trade_time'] = _milliseconds(tape.timestamp)
    if (prints.trade_time < prints.entry - pd.Timedelta(hours=48)).any():
        raise ValueError('Trade predates the requested lookback')
    return pairs, prints


def read_compact(cache: Path, ticker: str, clock: pd.DatetimeIndex):
    """Load one compact three-file input set. No derived option marks or account results."""
    try:
        from option_chain_analytics.deribit_history import read_history_inputs
    except ModuleNotFoundError as exc:
        if exc.name != "option_chain_analytics.deribit_history":
            raise
        raise ImportError("The OCA reader needs option-chain-analytics >= 6.2.0 with history support") from exc

    if ticker not in ('BTC', 'ETH'):
        raise ValueError('Expected BTC or ETH')
    meta = pd.read_csv(cache / f'{ticker}_meta.csv', usecols=META, converters={'fw': float, 'forward_age_s': float})
    tape = pd.read_parquet(cache / f'{ticker}_raw.parquet', columns=TAPE)
    pairs, prints = _expand(meta, tape)

    prices = pd.read_parquet(cache / f'price_{ticker}.parquet', columns=COMPACT_PRICES)
    prices.index = _milliseconds(prices.index)
    if not prices.mark_proxy.equals(prices.perp_obs.fillna(prices.perp)):
        raise ValueError('Inconsistent perpetual mark proxy')
    market = prices.drop(columns='mark_proxy').rename(columns={
        'perp': 'last_price', 'perp_obs': 'perp_mark_price', 'delivery': 'delivery_price',
    })
    data = read_history_inputs(ticker=ticker, candidates=pairs, trades=prints, market=market, clock=clock)

    # Weekly study coverage is a downstream constraint. Preserve original order on return.
    windows = data.candidates.groupby('entry')
    weekly = data.market.index[::168]
    if (weekly[-1] != data.market.index[-1] or not windows.size().index.equals(weekly[:-1])
            or not windows.size().eq(2).all() or not windows.forward_price.nunique().eq(1).all()
            or not windows.forward_source.nunique().eq(1).all()):
        raise ValueError('Missing weekly candidate pair or inconsistent forward')
    for field in ('perp_mark_price', 'delivery_price'):
        if not data.market[field].dropna().index.equals(weekly):
            raise ValueError(f'Unexpected boundary mask for {field}')
    return data


PAIR = ['entry', 'expiry', 'strike']
QUOTES = [
    'exchange_time', 'expiry', 'contract', 'strike', 'optiontype', 'mark_price', 'delta',
    'mark_iv', 'underlying_price', 'bid_price', 'ask_price', 'estimated', 'source_time',
    'age_hr', 'source_side', 'trade_seq',
]
ACCOUNT_PRICES = [
    'index_price', 'perp_obs', 'perp', 'interest_1h', 'delivery', 'mark_price', 'last_price',
    'perp_observed', 'fund', 'funding_proxy', 'source',
]


def select_weekly(data):
    """Rank raw volume, then distance, then original row, before any IV exclusions."""
    pairs = data.candidates.reset_index(drop=True)
    trades = data.trades
    ids = pd.MultiIndex.from_frame(pairs[PAIR]).get_indexer(pd.MultiIndex.from_frame(trades[PAIR]))
    if (ids < 0).any():
        raise ValueError('Unmatched option trade')
    raw = trades.assign(pair=ids, cp=np.where(trades.optiontype == 'C', 1, -1))
    before = raw[raw.trade_time < raw.entry]
    recent = before[before.trade_time >= before.entry - pd.Timedelta(hours=24)]
    volume = recent.groupby(['pair', 'cp']).amount.sum().unstack().fillna(0).sum(axis=1)
    age_ms = (pairs.entry - pairs.forward_source) / pd.Timedelta(milliseconds=1)
    candidates = pd.DataFrame({
        't': pd.DatetimeIndex(pairs.entry).as_unit('ms').asi8,
        'strike': pairs.strike,
        'roll_forward': pairs.forward_price,
        'forward_age_s': age_ms / 1000,
        'ATM C': pairs.call.astype(str),
        'ATM P': pairs.put.astype(str),
        'prior_volume': volume.reindex(pairs.index, fill_value=0),
        'distance': (pairs.strike - pairs.forward_price).abs(),
        'entry': pairs.entry.dt.as_unit('us'),
        'expiry': pairs.expiry.dt.as_unit('us'),
        'forward_source': pairs.forward_source,
        '_row': pairs.index,
    })
    orders = candidates.sort_values(
        ['t', 'prior_volume', 'distance', '_row'], ascending=[True, False, True, True],
    ).drop_duplicates('t').drop(columns='_row')
    if not before.groupby('pair').cp.nunique().reindex(orders.index).eq(2).all():
        raise ValueError('Expected earlier trades for both sides')
    if not pd.DatetimeIndex(orders.entry).as_unit('ns').equals(OOS.clock[:-1:168]):
        raise ValueError('Incomplete weekly schedule')
    selected = replace(
        data, candidates=pairs.loc[orders.index], trades=trades.loc[np.isin(ids, orders.index)],
    )
    return orders, selected


def ss_view(history):
    """One-to-one join and the exact SS weekly panel layout. No additional pricing."""
    quote = history.chain_ts.merge(
        history.provenance, on=['exchange_time', 'contract'], how='left', validate='1:1', sort=False,
    ).rename(columns={'forward_price': 'underlying_price'})[QUOTES]
    if len(quote) != len(history.provenance) or not (quote.source_time < quote.exchange_time).all():
        raise ValueError('Lost or non-prior print')
    for name in ('source_time', 'expiry'):
        if (quote[name].astype('int64') % 1000).any():
            raise ValueError('Lossy source or expiry timestamp')
        quote[name] = quote[name].dt.as_unit('us')
    for name in ('contract', 'optiontype'):
        quote[name] = quote[name].astype(str)
    px = history.spot_data
    prices = px.assign(
        perp_obs=px.perp_mark_price, perp=px.last_price, delivery=px.delivery_price, fund=px.interest_1h,
    )[ACCOUNT_PRICES]
    return quote, prices


def _oca(coin, raw):
    data = read_compact(raw, coin, OOS.clock)
    from option_chain_analytics import reconstruct_deribit_history

    orders, selected = select_weekly(data)
    quotes, prices = ss_view(reconstruct_deribit_history(selected))
    return orders, quotes, prices


def reconstruct(coin: str, raw: Path, *, reader: str = DEFAULT_READER):
    """Use OCA unless explicitly rolled back. Reader failures propagate to the caller."""
    if reader == 'legacy':
        from . import trades

        return trades.reconstruct(coin, raw)
    if reader == 'oca':
        return _oca(coin, raw)
    raise ValueError("Unknown reader. Choose 'legacy' or 'oca'.")


def run_oos(raw: Path, output: Path, *, reader: str = DEFAULT_READER) -> None:
    """Replay both currencies and funding conventions in a fresh output directory.

    raw is the compact input directory. Each run creates output/oos, keeping
    earlier accounts separate. No network calls, cache writes or global switches.
    """
    from .study import weekly

    if reader not in READERS:
        raise ValueError("Unknown reader. Choose 'legacy' or 'oca'.")
    root = Path(output) / 'oos'
    root.mkdir(parents=True, exist_ok=False)
    for coin in ('BTC', 'ETH'):
        weekly(coin, *reconstruct(coin, Path(raw), reader=reader), OOS, root / coin)
