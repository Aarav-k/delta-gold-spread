# Delta Gold Spread Tracker

Public read-only market-data dashboard: XAUTUSD − PAXGUSD, Delta Exchange India. No trading or account access and no API keys.

The scheduled GitHub Actions workflow runs at 03 and 33 minutes each hour (UTC), reconciles missing 30-minute closed candles, saves the paired history to docs/spread.csv, generates docs/history.json and deploys GitHub Pages. The data timestamps remain the exact candle-close boundaries; workflow timing may be delayed. The dashboard requests live mid quotes directly from Delta where the browser permits cross-origin access; if unavailable it clearly shows the most recent scheduled midpoint snapshot. Historical spread uses traded closes.

Setup: create a public repo, upload these files, set Settings > Pages > Build and deployment > Source to GitHub Actions, and run the workflow once manually. All history is public market data. Workflow uses the repository-scoped default GITHUB_TOKEN; no personal credentials stored.
