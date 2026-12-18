# Quantitative research protocol

## Reproducible experiment

Every experiment freezes snapshot, point-in-time universe, action/calendar versions, strategy code/config, cost/slippage model, benchmark, split dates, seed and environment versions. Data features are computed only from records available before the decision timestamp. Orders execute no earlier than the next feasible session or bar under the stated latency model.

Chronological train/validation/test splits are mandatory for learned parameters. Walk-forward fits use only past training windows, with embargo/gap sized for label overlap and execution horizon. An untouched out-of-sample interval is evaluated once after selection; repeated peeking turns it into validation. scikit-learn's [time-series split](https://scikit-learn.org/stable/modules/generated/sklearn.model_selection.TimeSeriesSplit.html) is a possible primitive, but its equal-spacing assumptions and generic `gap` do not by themselves solve overlapping labels or market-calendar issues.

## Strategy families and baselines

The registry may eventually hold momentum, trend following, mean reversion, relative strength, events, earnings, sector rotation and regime-conditioned strategies. Start with a simple, specified momentum baseline and a passive benchmark for the first slice. Subsequent families enter as separately versioned hypotheses. Regime detection itself must use only historical information and be validated out of sample.

## Simulator requirements

- Model listing/delisting, symbol changes, dividends/splits, holidays, circuit limits, tick/lot sizes, liquidity, order timing, partial fills and fees/taxes at the venue/account level. Unknown assumptions are explicit and sensitivity-tested.
- Use configurable spread, slippage and impact assumptions; capacity and participation constraints limit tradable size. Compare gross versus net results.
- Portfolio accounting uses decimal cash and positions, event-sourced fills, reserved cash and marks with defined missing-price rules. Do not infer fills from signal prices.
- Report CAGR/absolute return where meaningful, volatility, Sharpe/Sortino with stated sampling, maximum drawdown, tail loss, turnover, exposure, hit rate, uncertainty intervals, and benchmark-relative results. Metrics with insufficient observations are `undefined`, not zero.
- Quantify selection bias: number of trials, parameter search, multiple-testing adjustment or robust uncertainty bounds as appropriate. A high backtest return is not validation.

## Promotion gates

Candidate → reproducible in-sample result → walk-forward/validation → frozen out-of-sample → sustained live-timestamp paper period → operational and compliance review → explicit live approval. Negative and inconclusive results remain in the registry. Any material strategy, data, cost or risk-policy change invalidates prior approval. Performance attribution separates market, allocation, signal, fees, slippage and operational misses.

## First-slice limitations

Daily bars and a small dataset can validate pipeline correctness but cannot establish capacity or live edge. The report must identify missing delisted/action data, exact cost assumptions, and whether only synthetic/limited data was used. No statistical superiority claim from that slice.

The implemented [chronological study](STUDY.md) tests a predeclared lookback set across train, validation and final windows with explicit gaps and higher-cost sensitivity. It is one split, resets portfolios at each window, and does not calculate a confidence interval or correct for repeated studies. Its status is engineering-only even when its validation gate passes.
