# Tibber prices page

A public page with today's and tomorrow's Tibber electricity prices, for the people living in the house.

- `fetch_prices.py` asks the Tibber API for prices and writes `site/prices.json` (prices only, no address or usage).
- `.github/workflows/update.yml` runs it every afternoon, after the day-ahead prices come out, and publishes `site/` to GitHub Pages.
- The Tibber token lives in the repository secret `TIBBER_TOKEN`. It is never written to the page.

To refresh by hand: Actions → Update prices → Run workflow.
