Mobile Build 003.5 — Unified EOD Smart Entry / Momentum Scan Report

Gateway: upload extracted full ZIP contents to root of existing smart-investment-gateway repo, including core/ and static/. Keep existing Render environment variables. Deploy latest commit and verify Live. Pages: upload extracted full ZIP contents to root of existing smart-investment-mobile repo. Do not upload ZIP itself. Do not publish tokens.

Smart Entry: Yahoo daily prices and SEC companyfacts review for all universe symbols, Windows 006.5 candidate ordering, top 30 then exact Windows 006.10 EOD plan/rank and original cost formula. Shared snapshot retained in process memory only; not synced to Windows desktop executable, no paper holdings, live quote guard, 4h rotation or paper budget. First scan can take substantial time; Render free may sleep/restart, losing snapshot or in-progress job. SEC status coverage counts responses, not certified fundamentals. 90% minimum EOD and SEC response coverage; partial remains watch-only. No order route.
Momentum: explicit report even with zero qualified; unchanged gates, delayed SIP, not buy signals.
Validation: Python compile, Node syntax check, 500-symbol synthetic service test, snapshot reuse and 10 original plan equality comparisons passed. No live Render/SEC/Yahoo or actual historical-market validation.
