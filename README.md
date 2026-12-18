# consent-audit

This tool measures what a browser can observe after you click **Reject all** on a cookie banner. It checks that against clicking **Accept all** and against doing nothing at all. It's the DS593 final project for John Freeman.

For every site, the crawler opens three fresh, independent browser sessions:

| visit | what happens |
|---|---|
| `reject` | clicks the CMP's "Reject all" (or the preference-centre equivalent) |
| `accept` | clicks "Accept all" |
| `control` | does nothing; the banner stays open |

All three visits follow **the same timeline**:

1. Load the page.
2. Wait for the banner (up to 10 s).
3. Settle for 8 s.
4. **Make the decision.**
5. Observe for 20 s.

The comparison is made *between visits* over the identical post-decision window. It is not a comparison of the page-load burst with the quiet period that follows. The tool also reads the CMP's own consent record (OneTrust's `OptanonConsent` cookie) to **verify** that the click really registered.

## Setup (once)

Requires Python 3.12 (tested with 3.12.3).

```bash
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python -m playwright install chromium
```

## Reproducing the report's results

All raw results from our runs on December 7, 2026 are saved in `results/`, so every number in the report can be recomputed without visiting any websites. Live websites change over time, so re-running the visits will give similar but not identical numbers.

From the saved data (no internet needed):

```bash
# OneTrust (Table 1, Figure 2, §5.3)
python analyze.py results/onetrust_run1 --figures

# Cookiebot and CookieYes (Table 2, §5.4)
python analyze.py results/cookiebot_run1 --figures
python merge_cookieyes.py              # swaps in the re-run US opt-out reject visits
python analyze.py results/cookieyes_merged --figures
python compare_cmps.py OneTrust=results/onetrust_run1 Cookiebot=results/cookiebot_run1 CookieYes=results/cookieyes_merged

# Pilot problems (§5.1)
python pilot_reanalysis.py pilot_results_nov13
```

Each `analyze.py` run prints a summary and writes `per_site.csv`, `per_run.csv` and `summary.json` into that results folder. `compare_cmps.py` writes `results/cmp_comparison.csv`.

**Correctness test (§5.2):** run the testbed commands below.

**Speed test (§5.2):** with the mock server running, time this command (it took 110 s on our machine):

```bash
python audit.py --testbed --sites testbed/sites.csv --out results/speed_test --repeats 3 --concurrency 12
```

Our recorded timings for both the new tool and the original script are in `results/benchmark_testbed.json`. The original script (`legacy_main.py`) stops for a manual prompt, so its timing has to be taken by hand.

**Re-running the live visits:** use the commands in the next two sections. For CookieYes, run `rerun_us_optout.bat` (Windows) after the first CookieYes run, then `merge_cookieyes.py`.

## Run the real crawl (~15 min for the 50 OneTrust sites; ~30 min with `--repeats 2`, as used for our results)

```bash
python audit.py --sites OneTrust_Websites.xlsx --out results/onetrust_run1
python analyze.py results/onetrust_run1 --figures
```

Useful flags:

- `--repeats 2` measures stability (doubles the run time).
- `--concurrency 8` runs more browsers at once if your laptop can take it; lower it if pages time out.
- `--limit 5` does a quick trial.
- `--only amtrak.com,pfizer.com` runs just those sites.
- `--headed` shows the browsers, which is useful for the live demo.
- `--har-dir results/<run>/har` saves browser HAR files so you can cross-check with `validate_har.py`.
- `--screenshots` saves the final page state of every run.

If the crawl is interrupted, re-run the same command. Finished runs are skipped.

## Other CMPs: Cookiebot and CookieYes

`cmps.py` has adapters for OneTrust, Cookiebot and CookieYes. Each adapter knows the CMP's buttons and the cookie where it records your choice. The crawler detects which CMP a site uses automatically.

Candidate sites come from public "sites using X" lists on BuiltWith, Wappalyzer and wmtips.com, saved in `site_lists/candidates_*.csv` with their source. Those lists can be stale, so `detect_cmps.py` loads every candidate once and keeps only sites where the CMP is present **and** shows a banner from your location. On Windows, `run_crawl_cmps.bat` does the whole thing: detection, both crawls and the analysis.

```bash
python detect_cmps.py site_lists/candidates_cookiebot.csv --expect cookiebot --out site_lists/sites_cookiebot.csv
python audit.py --sites site_lists/sites_cookiebot.csv --out results/cookiebot_run1 --repeats 2
python analyze.py results/cookiebot_run1 --figures
```

For CookieYes, run the same three commands with `cookieyes` in place of `cookiebot`.

## Validate on the local testbed (no internet needed)

`testbed/mock_server.py` serves four fake OneTrust sites with known behaviour:

- `compliant.test`: rejecting stops the trackers.
- `leaky.test`: an ad beacon keeps firing after reject.
- `prefcenter.test`: the reject button exists only in the preference centre.
- `optout.test`: US-style. There's no banner and trackers run by default.

Start the mock server in one terminal and leave it running (it serves http+https on port 8765):

```bash
cd testbed
python mock_server.py
```

Then, in a second terminal from the project folder:

```bash
python audit.py --testbed --sites testbed/sites.csv --out results/testbed_validation --repeats 3 --har-dir results/testbed_validation/har
python analyze.py results/testbed_validation --figures
python validate_har.py results/testbed_validation
# Cookiebot / CookieYes mock sites:
python audit.py --testbed --sites testbed/sites_other_cmps.csv --out results/testbed_other_cmps
```

## Files

| file | purpose |
|---|---|
| `audit.py` | the crawler (async Playwright, parallel, 3 visits, consent verification) |
| `cmps.py` | CMP adapters: OneTrust, Cookiebot, CookieYes (buttons, detection, consent record) |
| `consent_state.py` | checks the CMP's recorded consent against the intended decision |
| `detect_cmps.py` | confirms which CMP each candidate site uses; builds the crawl lists |
| `domains.py` | eTLD+1 grouping, tracker-domain categories, tracker cookie names |
| `analyze.py` | per-run / per-site CSVs, behaviour classes, Wilcoxon tests, figures |
| `validate_har.py` | cross-checks the request log against the browser's HAR export |
| `pilot_reanalysis.py` | quantifies the problems in the November pilot data |
| `compare_cmps.py` | builds the cross-CMP comparison (`results/cmp_comparison.*`) from each run's `per_site.csv` |
| `run_crawl.bat` | Windows one-click: sets up the environment, runs the 50-site OneTrust study, then analyzes it |
| `merge_cookieyes.py` | combines the first CookieYes run with the re-run US opt-out reject visits into `results/cookieyes_merged` |
| `rerun_us_optout.bat` | re-runs only the reject visits on the 15 US-style CookieYes sites (their first run clicked the opt-out link but did not confirm it) |
| `my_sites.csv` | small example site list for a quick trial |
| `legacy_main.py` | the original November script, kept for comparison |
| `tranco_947W2.csv` | site ranking used by the original November script |
| `pilot_results_nov13/` | the original pilot output |

## What is stored (privacy)

The tool stores hostnames, HTTP methods, resource types, relative timestamps and cookie metadata. It does not store full URLs, request bodies or cookie values. A cookie's value is kept only as a salted 12-character hash, which is used to detect changes within one run. The single exception is the OneTrust `groups=` consent field, which records which categories are on or off.

## Limitations

- **Browser-observable only.** The tool can't see server-side sharing.
- **"Tracker" is a heuristic.** It's a curated domain and cookie-name list, so a request to a listed domain isn't proof that anyone was tracked.
- **Region matters.** OneTrust geolocates the visitor, and a US IP often gets an opt-out experience with no banner. The results describe the region the crawl ran from.
- **Headless automation.** It may be detected by some sites, and bot defences can change what a page loads.
