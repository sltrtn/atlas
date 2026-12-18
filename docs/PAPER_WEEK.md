# One-week laptop paper reliability run

This procedure runs **mock-money synthetic checks**, without a broker connection or observed NSE/BSE prices. It tests that the risk-to-gateway lifecycle, audit and accounting can run unattended and be verified each day. Repeating the same fixture for seven days does **not** establish strategy returns or a continuously held portfolio. A market-following paper trial needs a permitted EOD source and verified calendar/actions; see [First slice](FIRST_SLICE.md).

## Install on the other laptop

Copy this entire repository at one revision to `~/tradeng` on the Ubuntu laptop, using your normal file transfer. Python 3.12 or 3.13 and the standard library are sufficient for this slice. From `~/tradeng`, run:

```bash
python3 -W error::ResourceWarning -m unittest discover -s tests -q
python3 -m atlas daily-soak --output data/week-soak
```

The first run creates `data/week-soak/runs/YYYY-MM-DD/` for the current **Asia/Kolkata** date. Repeating it that day verifies and returns the existing run. A broken or incomplete existing run fails; it is never overwritten. Keep the laptop on, with its clock synchronized and enough free disk for seven copies of the small fixture.

## Schedule one run per day

The repository includes a [user service](../deploy/systemd/atlas-daily-soak.service) and [timer](../deploy/systemd/atlas-daily-soak.timer) for 18:00 India time. From `~/tradeng`, install and start them:

```bash
mkdir -p ~/.config/systemd/user
cp deploy/systemd/atlas-daily-soak.service deploy/systemd/atlas-daily-soak.timer ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now atlas-daily-soak.timer
systemctl --user list-timers atlas-daily-soak.timer
```

The first manual `daily-soak` above proves the service command can run. A user timer normally runs while the user manager is active; if it must run after logout, enable user lingering on that laptop with `loginctl enable-linger "$USER"` if permitted by its administrator. `Persistent=true` catches a missed timer when the user manager starts again. A powered-off laptop cannot execute at 18:00; inspect the actual run dates afterward.

## Inspect and finish the week

Each day, `journalctl --user -u atlas-daily-soak.service -n 30 --no-pager` shows the last result. After seven calendar days from the first run, use the first date shown in `data/week-soak/runs`:

```bash
python3 -m atlas soak-report --output data/week-soak --start YYYY-MM-DD --days 7
```

The command verifies each day's fixture, risk approval, audit and accounting. `complete: true`, `verified_days: 7` and exit code 0 mean all seven daily checks passed. Missing or tampered days appear as `MISSING` or `FAILED` and return exit code 2. Preserve the whole `data/week-soak` directory and the `journalctl` output for review. Copy it off the laptop if you need a durable record. Do not count a missing day as a successful run.

## For an actual market-following paper trial

ATLAS currently observes **no live market**. Both brokers offer data APIs: [Zerodha Kite WebSocket](https://kite.trade/docs/connect/v3/websocket/) and [Groww live data/feed](https://groww.in/trade-api/docs/curl/live-data) are possible read-only sources after an account subscription, credential and data-use decision. Groww documents daily token expiry and daily approval for its key flows in its [API introduction](https://groww.in/trade-api/docs/curl); Zerodha documents a login/token exchange in its [user API](https://kite.trade/docs/connect/v3/user/). These are operational requirements for a seven-day run, not code defects in the synthetic demo.

`paper-submit` and `paper-reconcile` can already process a user-supplied, permissioned one-instrument EOD CSV with source metadata, calendar and actions, while keeping all money virtual. Follow [First slice](FIRST_SLICE.md) for the exact schemas and commands. The daily import must be supplied after market close and pass freshness/rights checks; `paper-reconcile` needs a later imported bar. There is no automatic market downloader, continuously updated account feed, or safe unattended market-paper scheduler yet. Until those pieces are implemented and tested, the systemd timer above should be used only for the synthetic reliability soak.
