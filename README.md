# Costco UK Fuel Prices

**Created and developed by Rob Moore**  
**Copyright © 2026 Rob Moore**  
**Licence: MIT**

An independent project for monitoring and comparing fuel prices at Costco UK fuel stations, designed as an installable web app for iOS and Android. This project is not affiliated with or endorsed by Costco Wholesale.

## Features
- Fuel-price monitoring and automatic discovery of fuel stations
- Straight-line and estimated road distances
- Sort by GPS location or an entered town/postcode
- Cheapest-price and nearest-road-distance highlighting
- Warehouse telephone numbers, opening hours and update status

## Deployment
This package contains a Progressive Web App and a Python/Playwright data collector. The collector must be hosted somewhere for live data. For a serverless GitHub Actions + Pages version, the collection and API components still need to be adapted.

1. Keep the files together, including `static/` icons and manifest.
2. Install Flask and Playwright, including Playwright Chromium, on the collector host.
3. Run `python server.py` locally to test.
4. Deploy behind HTTPS before installing on mobile devices.
5. iOS: Safari > Share > Add to Home Screen > Open as Web App.
6. Android: Chrome > Install app / Add to Home screen.

Live prices, routing and postcode lookup require an internet connection. The app shell can be cached, but live data is not available offline. The configured refresh interval is 300 seconds.

## Licence and attribution
Licensed under the MIT Licence. See [LICENSE](LICENSE). Preserve the copyright and licence notices when redistributing the software. Third-party services and data retain their respective rights and attribution requirements.


## GitHub Pages edition

This edition runs the Playwright collector in GitHub Actions and publishes a static `fuel-data.json` snapshot to GitHub Pages. No personal computer or running Flask server is required. Scheduled runs are best-effort, not guaranteed to start at exact times. The **Check Published Data** button reloads the latest published snapshot; it does not trigger a scrape. The collector is unverified against live Costco pages on GitHub-hosted runners. See Actions logs for scraping errors.

Creator: Rob Moore. Independent project, not affiliated with Costco.
