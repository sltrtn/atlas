# What ATLAS needs before executing trades

Research checked 2026-12-18 (Asia/Kolkata). Scope assumed: Indian cash equities and ETFs. This is an implementation discovery record, not a broker or legal approval. Live order placement remains disabled.

Owner answers received 2026-12-18: ATLAS is for **the owner's personal account**; both **Zerodha and Groww** accounts are active; the owner wants **automatic submission after risk checks**; NSE or BSE is acceptable. Whether the owner qualifies as a self-developing tech-savvy client is **unsure**. Development will start with NSE cash equities and limit orders, with broker-neutral contracts; [broker options](BROKER_OPTIONS.md) records the unresolved route.

## Decisions that determine the route

| Needed answer | Why it changes the build |
| --- | --- |
| Is ATLAS for your own retail account, or will it trade for other people? | Client category, provider/registration obligations, hosting and authorization differ. |
| Which broker, account type, exchange, and segments? | API access, instrument IDs, order types, limits, login, broker risk controls, fees and sandbox facilities are broker and segment specific. |
| Will ATLAS submit orders automatically, or only show an order for manual approval? | Determines algo classification, order gateway, operator approval and recovery workflow. Broker/exchange must confirm the applicable path. |
| Will the strategy run on your machine, a broker server, or a provider's infrastructure? | NSE's 2026-11-20 clarification says broker-hosted is the general route, while qualifying tech-savvy clients who develop their own algos use their own static-IP host. The broker must establish eligibility and any undertaking. |
| What are the account policy values and who may approve them? | Capital, allowed instruments, max order/position/portfolio exposure, daily loss/drawdown, liquidity, trading hours, order rate, and emergency stop must be explicit and versioned. |
| What market data and reference-data rights are available? | Live decisions need permitted fresh prices, an exchange calendar, instrument master, actions, and account/order state. A historical CSV is insufficient. |

Do not send passwords, API secrets or tokens in chat. Once a broker route is chosen, register the app and store credentials in a protected secret facility with only the execution process allowed to read them.

## Current external rules and broker checks

- The [SEBI retail algo framework](https://www.sebi.gov.in/legal/circulars/feb-2025/safer-participation-of-retail-investors-in-algorithmic-trading_91614.html) and [NSE retail algo FAQ](https://nsearchives.nseindia.com/web/sites/default/files/inline-files/FAQ_Retail%20Algo_03112025_NSE.pdf) are starting points. NSE says API orders require algo tagging even within its 10 orders-per-second threshold. The selected broker must confirm registration, tagging, rate limits, allowed order types and segment rules for the exact account.
- [NSE's 2026-11-20 clarification](https://archives.nseindia.com/content/circulars/INSP77559.pdf) limits the client static-IP route to qualifying tech-savvy retail investors who develop their own algos, with a broker-held undertaking. ATLAS cannot infer eligibility from the fact that it runs on a laptop.
- A broker API needs authenticated account access and order, trade, position and funds readback. For example, [Kite's official order API](https://kite.trade/docs/connect/v3/orders/) exposes order history and trades, while [Upstox's official sandbox](https://upstox.com/developer/api-documentation/sandbox/) supports test place/modify/cancel calls. These are examples to evaluate, not selected integrations. Sandbox endpoint support does not establish that a given live order type is exchange permitted.

## Engineering work after the route is confirmed

1. Define a versioned broker port and map stable instrument IDs to broker instruments, sessions, product types, order types, lots/ticks and price bands. Build a sandbox adapter first.
2. Add independent portfolio/account risk checks. Bind each proposed order to strategy, policy, data and account-state versions, with an expiry and unique intent key.
3. Persist the intent and an outbox entry before dispatch. Record broker IDs, acknowledgments, rejects, partial fills, modifications, cancellations and all raw response references in an append-only ledger.
4. On timeout or unknown status, stop new submissions and query broker order/trade/position truth. Never assume a retry is harmless. Reconcile cash, holdings, open orders and fills after restart and each session.
5. Test the broker contract in sandbox, inject outages and duplicates, drill emergency stop and restore, and run monitored paper/shadow operation with realistic costs and alerts.
6. Perform a separate live release review for the chosen account, broker, strategy version, risk policy, operator roles, hosting route, data license and regulatory obligations. Any first live order requires explicit authorization after these are reviewable.

The [production plan](PRODUCTION_PLAN.md) tracks the broader release gates; [execution design](EXECUTION.md) specifies the order lifecycle. No broker credentials, market feed or live execution code are present in this repository.
