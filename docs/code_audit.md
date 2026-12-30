# Code audit — Steps 3 to 5.7b (Quality sprint Q2)

_Date: 2026-12-05 · Scope: every module in `datatrust/` (25 files, ~3,300 lines), every config file,
the tests and the CI workflow · Commit audited: `086c449`_

## How the audit was done

1. Read every module line by line, looking for wrong results, crashes, silent failures, and places
   where the code does something different from what its comments or the project notes say.
2. Turned each suspicion into a **small experiment** on real data or a fake input, so every finding
   below is **confirmed**, with a number, not a guess.
3. Measured test coverage (`coverage.py`, plain tests on Windows + Spark tests in Docker).

## Summary

> **All 12 findings are fixed** (Q2b–Q2g, finished 2026-12-10). Test coverage went from 72% to **98%**.

| Severity | Count | Meaning |
|---|---|---|
| 🔴 High | 2 | Wrong results today, or the pipeline cannot finish in a normal situation |
| 🟠 Medium | 4 | Wrong or unfair results in some cases, lost work, or important untested code |
| 🟡 Low | 6 | Small edge cases, wasted work, or code that could drift |

**Overall:** the code is in good shape. It's clearly structured, the comments are accurate, and the data
checks stop bad output. The two high findings are real, though. One makes 13 lineage edges "strong" by
mistake. The other would stop the cleaning job after any network error during card collection.

---

## 🔴 High

### H1 — A phrase's "built from" word leaks onto a link and makes the edge strong — ✅ fixed in Q2b

> **Fixed (Q2b):** candidates now carry `link_has_cue` (cue on the link's own line), and the strong rule
> uses only that. Re-run results: the Step 5.4 evaluation is **unchanged** (0.76 / 0.51); exactly the 13
> edges below moved from strong to weak and nothing else changed (641 strong, 1,662 weak). Strong license
> conflicts went from 13 to **12** (MultiLegalPile dropped out). DuckDB and Spark still agree (0 differences).

- **Where:** `lineage/extract_links.py` `merge_candidates()` + `lineage/edges.py` `keep_candidate()`.
- **What:** when one parent is found both by a link (with no cue word) and by a phrase (which always has
  a cue), the merge sets `has_cue = True` for the whole candidate. The strong rule
  `field_cued_links` then sees "link + cue" and calls the edge **strong**, although the link itself had
  no cue. That's the phrase signal sneaking into a rule that should exclude phrases.
- **Why it wasn't caught:** Step 5.4 measured `field_cued_links` on candidates found **without** phrases, so
  the leak can't happen there. The graph job (5.5) finds candidates **with** phrases. So the graph
  used a slightly different rule from the one that was measured.
- **Evidence:** of the 654 strong edges, **13 (2%) are strong only because of the leak**, e.g.
  `HuggingFaceFW/fineweb-edu → HuggingFaceFW/fineweb`, `uonlp/CulturaX → legacy-datasets/mc4`.
  One of the 13 strong license conflicts (`joelniklaus/MultiLegalPile_Wikipedia_Filtered`) depends on it.
- **Note:** most of these 13 parents look correct. The issue is that the rule wasn't measured, not that
  the edges are wrong.
- **Fix:** keep a separate `link_has_cue` (cue on the link's own line) and use it in the strong rule.
  Then re-run 5.5, 5.6 and 5.6b and update the numbers. "Link + phrase agree" can become its own
  policy later, **measured on new labels** (Q3), never chosen after seeing results.

### H2 — Resuming card collection after an error makes the cleaning job stop — ✅ fixed in Q2c

> **Fixed (Q2c):** new `pipelines/raw_cards.py` keeps the **newest row per dataset** with a Spark window
> function (`row_number()` over `dataset_id`, newest `fetched_at` first, `ok` wins a tie, unreadable dates
> last via `try_to_timestamp`). Used by `clean_metadata`, `build_graph` and `duplicates`. Tests: 6 new
> (`tests/spark/test_raw_cards_spark.py`). The cleaning test now has a retried card: the old code fails it
> with "Expected 13 rows but got 14", and the new code passes. Re-running the 3 jobs on today's data
> (no duplicates yet) gives identical outputs.

- **Where:** `collector/fetch_cards.py` (append-only file) + `pipelines/clean_metadata.py` `join_cards()`.
- **What:** a card that ends in `error` is retried on the next run, and the new result is **appended**.
  `cards.jsonl` then has two rows for that dataset. The left join copies the dataset row, and the
  row-count check stops the job ("Expected 5000 rows but got 5001").
- **Evidence:** experiment: error, then resume, gives `[('a/x', 'error'), ('a/x', 'ok')]`. Our current data
  has 0 errors, so it hasn't happened yet. The scheduled refresh (Step 9) will hit network errors.
- **Good:** it fails loudly, not silently.
- **Fix:** in Spark, keep only the **latest row per dataset** (window function: `row_number()` over
  `dataset_id` ordered by `fetched_at` desc). Use it in every job that reads `cards.jsonl`.

## 🟠 Medium

### M1 — One failed lookup loses every name `refresh_names` resolved — ✅ fixed in Q2d

> **Fixed (Q2d):** `NameResolver.resolve()` catches `HFClientError` per name: the name is skipped, listed
> in `resolver.failed`, and **not cached** (the next run asks again). `refresh_names.main()` saves the cache
> in a `finally` block and returns 1 with a warning when some names failed. Proof: the new
> `tests/test_refresh_names.py` crashes on the old code with `HFClientError` and passes on the new code.
- **Where:** `lineage/name_resolver.py` `resolve()` + `lineage/refresh_names.py` `main()`.
- **What:** if a lookup still fails after 5 retries, `HFClientError` escapes, the program stops, and
  `save()` is never reached. All names resolved in that run (minutes of API calls) are lost.
- **Evidence:** experiment: a client that always fails makes `resolve` raise, and `cache saved: False`.
- **Fix:** catch the error per name (don't cache it, so it's retried next time, and count it) and always save.

### M2 — Cards are never refreshed after the first successful download — ✅ fixed in Q2e

> **Fixed (Q2e):** `fetch_all_cards()` gets each dataset's `last_modified` and downloads the card again when
> it is later than the saved card's `fetched_at` (`is_stale()`; unknown times keep the saved card). The new
> result is a new line. Because that new try can fail, **an `error` row never replaces a real answer** in any
> reader: `raw_cards.py` (Spark), `refresh_names.read_card_texts()`, `evaluate.read_cards()`. On today's data
> 0 cards are out of date, so nothing changes now.
- **Where:** `collector/fetch_cards.py` `load_done_ids()`.
- **What:** any card saved as `ok` counts as done forever. A new collection a month later downloads fresh
  metadata but keeps the **old README texts**, unless `--fresh` deletes everything.
- **Fix:** re-download a card when the dataset's `last_modified` is newer than the card's `fetched_at`.

### M3 — Cards with non-Latin headings lose all their sections — ✅ fixed in Q2f

> **Fixed (Q2f):** `normalize_heading()` keeps the letters of every language, `has_real_content()` counts
> text in every language, and a new column **`sections_unclear`** is true when more than half of a card's
> headings match no section and contain non-English letters. It is true for **30** cards (26 of them have no
> section found); Step 6 must treat those as "can't judge". `sections_found` changed for 1 card
> (`m-a-p/COIG-CQIA`, +uses). Limit: headings in plain a–z letters (like Indonesian) still look English.
> (The 18 below was an estimate with another rule: headings emptied by the old cleaning.)

- **Where:** `pipelines/parse_cards.py` `normalize_heading()` keeps only `a–z`.
- **What:** a heading like `## 许可证` (license) becomes empty and matches no section, so the dataset looks
  undocumented. The trust score (Step 6) would then **unfairly punish non-English datasets**.
- **Evidence:** **18 of 3,047** cards have most of their headings emptied.
- **Fix:** keep letters of every language when normalizing, and add a flag so the score treats those cards
  as "can't judge sections" instead of "sections missing".

### M4 — Important code has no tests — ✅ fixed in Q2g

> **Fixed (Q2g):** coverage is now **98%** (all tests, in Docker), and CI fails below 90%. New: an end-to-end
> Spark test that runs every Spark job's `main()` in order on a tiny fake project, whole-run tests for
> `run_collect`, `evaluate`, `license_conflicts` and `make_label_sample`, and tests of the DuckDB reads.

- **Coverage:** 72% overall (all tests, including Spark in Docker).
  - 0%: `collector/run_collect.py`, `lineage/refresh_names.py`.
  - About 50–60%: `evaluate.py`, `license_conflicts.py`, `clean_metadata.py`, `build_graph.py`.
- **What's untested:** mostly the `main()` functions, i.e. the code that ties the steps together.
  `read_edges_with_licenses()` (the DuckDB join in 5.6) also has no test.
- **Fix:** tests for `run_collect.main` (fake client), `refresh_names` (fake resolver), the DuckDB join
  (tiny Parquet files), and a coverage report in CI.

## 🟡 Low

| # | Where | What (confirmed) | Fix |
|---|---|---|---|
| L1 ✅ Q2e | `run_collect.py` | `--limit 0` is silently replaced by 5000; `--limit -5` is sent to the API | Validate with `parse_positive_int`. **Fixed:** `--limit 0`, `-5`, `ten` stop with a clear message |
| L2 ✅ Q2d | `name_resolver.py` | Text that is not a dataset ID is sent to the API (12 of 904 cached names, e.g. `gsm8k (https:/`). Wasted calls; no wrong matches found | Only look up names shaped like an HF ID. **Fixed:** `looks_like_dataset_id()`; it flags exactly those 12 of 904 cached names |
| L3 ✅ Q2f | `extract_links.py` | Short `hf.co/datasets/...` links aren't read as lineage links (4 cards) | Accept `hf.co` in the link pattern. **Fixed:** 1 new weak edge (2 of the 4 cards only link to themselves, 1 parent was already known) |
| L4 ✅ Q2g | `io_utils.py` | `read_jsonl` skips broken lines **silently**. Right for a half-written last line, but corruption in the middle disappears unnoticed | Count and log skipped lines. **Fixed:** also the cause: after a crash, `append_jsonl` glued the next record onto the half-written line and lost both |
| L5 ✅ Q2e | `fetch_datasets.py` | If the API's order shifts between pages, a dataset can appear twice; the clean job would stop on its duplicate check | Skip IDs already seen. **Fixed:** repeats are skipped and counted in the log |
| L6 ✅ Q2g | DuckDB queries (4 files) | File paths are pasted into SQL text; a folder name with `'` breaks the query | Pass paths as query parameters. **Fixed;** tests run in a folder named `o'neil` |
| — ✅ Q2g | `evaluate.py` / `edges.py` | Policy names are listed in two places and could drift apart | One list in `edges.py`. **Fixed:** `POLICIES` |

## Checked and fine

- **HTTP:** retries (429 + 5xx only, never 404), rate-limit wait from the `RateLimit` header, exponential
  backoff, timeouts, token never logged.
- **Spark:** explicit schemas everywhere; nulls handled in UDFs and joins; every job has data checks
  (row counts, unique keys, value ranges); `cache()` where data is reused.
- **Rules files:** every file is validated on load (bad license category, bad duplicate thresholds).
- **Duplicates (5.7b):** Spark output = Python reference on all 3,047 cards; recall 0.999 measured.
- **Security:** no secrets in code or logs; `.env` is gitignored; CI has read-only permissions.

## Fix plan (each batch: 1–3 files, explained, then your commits)

| Batch | Fixes | Spark practice |
|---|---|---|
| Q2b | H1 (+ re-run 5.5, 5.6, 5.6b, update numbers) | — |
| Q2c | H2 | **Window function** (`row_number` over a partition) |
| Q2d | M1, L2 | — |
| Q2e | M2, L1, L5 | — |
| Q2f | M3, L3 | — |
| Q2g | M4, L4, L6, policy list (+ coverage in CI) | — |
