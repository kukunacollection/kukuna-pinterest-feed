# kukuna-pinterest-feed

Daily Pinterest catalog feed for Kukuna Collection (Maui art prints). Public product data only: titles, prices, photos and links already on kukunacollection.com. No secrets or API keys.

- `build_feed.py` reads the live Squarespace store and writes `pinterest-feed.csv` and `feed-check-report.txt`. Python standard library only.
- `.github/workflows/feed.yml` runs it every day at 09:17 UTC (11:17 PM Hawaii time) and commits changes.
- Title spelling (ʻĪao, Haleakalā, Kāʻanapali and so on) is fixed in the feed only. The website is not changed.
- `additional_image_link` holds 4 lifestyle mockups per print (Pinterest allows up to 10). Change `MAX_EXTRA_IMAGES` in `build_feed.py` to adjust.

**Feed URL for Pinterest** (Catalogs > Data sources > Provide URL link, format CSV):

```
https://raw.githubusercontent.com/<user>/kukuna-pinterest-feed/main/pinterest-feed.csv
```

Replace `<user>` with the GitHub account name. Suggested repo name: `kukuna-pinterest-feed`.
