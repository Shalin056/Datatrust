# Lineage detection — evaluation (Step 5.4)

_Run on 2026-11-27 with `python -m datatrust.lineage.evaluate`._

## What was measured

How well DataTrust finds a dataset's **parents** (the datasets it was built from), compared with
`data/labels/lineage_gold.csv`: 100 datasets, 92 labeled parent links, 56 datasets labeled as having no parent.

> **Important:** the labels were made by **Claude (an AI assistant)**, the same assistant that wrote the
> detector — not by a human. They were written before any detector code existed, but the detector's rules
> were written by someone who had read those cards. Read every number below as **"against AI-made labels"**.

Scoring is over **(dataset, parent) pairs**:

| | Meaning |
|---|---|
| TP (true positive) | the detector named a parent that is in the labels |
| FP (false positive) | the detector named a parent that is not in the labels |
| FN (false negative) | a labeled parent the detector did not name |
| Precision | TP / (TP + FP) — when it says "parent", how often it is right |
| Recall | TP / (TP + FN) — of the real parents, how many it found |
| F1 | one number balancing precision and recall |
| False alarms | datasets labeled "no parent" for which the detector still named one |

IDs are compared case-insensitively, and labeled IDs go through the same name resolver as the detector,
so a renamed dataset (`ptx0/photo-concept-bucket` → `bghira/photo-concept-bucket`) counts as the same.

## The rules compared (fixed before any result was seen)

| Rule | Counts as a parent |
|---|---|
| `field_only` | only the card's `source_datasets` field |
| `field_cued_links` | the field + HF links whose line has a "built from" word |
| `field_all_links` | the field + every HF link |
| `field_cued_links_phrases` | `field_cued_links` + names found after "built from" phrases |
| `everything` | every candidate |

## Results

### All 100 labeled datasets (92 parent links)

| Rule | TP | FP | FN | Precision | Recall | F1 | False alarms |
|---|---|---|---|---|---|---|---|
| field_only | 13 | 5 | 79 | 0.72 | 0.14 | 0.24 | 2 / 56 |
| **field_cued_links** | 47 | 15 | 45 | **0.76** | 0.51 | 0.61 | 7 / 56 |
| field_all_links | 63 | 48 | 29 | 0.57 | 0.68 | 0.62 | 15 / 56 |
| field_cued_links_phrases | 48 | 20 | 44 | 0.71 | 0.52 | 0.60 | 7 / 56 |
| everything | 64 | 52 | 28 | 0.55 | 0.70 | 0.62 | 15 / 56 |

### Only the 67 rows labeled `sure` (60 parent links)

| Rule | TP | FP | FN | Precision | Recall | F1 | False alarms |
|---|---|---|---|---|---|---|---|
| field_only | 9 | 0 | 51 | 1.00 | 0.15 | 0.26 | 0 / 41 |
| **field_cued_links** | 39 | 9 | 21 | **0.81** | 0.65 | 0.72 | 4 / 41 |
| field_all_links | 53 | 33 | 7 | 0.62 | 0.88 | 0.73 | 9 / 41 |
| field_cued_links_phrases | 39 | 11 | 21 | 0.78 | 0.65 | 0.71 | 4 / 41 |
| everything | 53 | 34 | 7 | 0.61 | 0.88 | 0.72 | 9 / 41 |

**Ceiling:** 8 of the 92 labeled links point to datasets that were **deleted from Hugging Face**
(`allenai/s2orc` ×3, `cerebras/SlimPajama-627B` ×2, `ArtifactAI/arxiv_s2orc_parsed`, `Samsung/samsum`,
`geodesic-research/sft-mcqa-reasoning-mix`). No detector that resolves names on HF can find them, so the
best possible recall is **0.91**.

## What the numbers say

1. **The card field alone is precise but finds little** (recall 0.14). Most authors never fill it in.
2. **The cue filter is a clear trade-off.** Dropping links without a "built from" word raises precision
   from 0.57 to 0.76 but lowers recall from 0.68 to 0.51. F1 is about the same (0.61 vs 0.62).
3. **Phrase matching did not help on this set**: +1 correct parent, +5 wrong ones. Only 8 of the 25
   "phrase" datasets have parents, and most of those parents are not in our name list. (On the full data it
   found 64 new parents, but they are not verified.)
4. **"Sure" rows score clearly higher** (0.81 / 0.65 for the chosen rule): many errors sit on rows where even
   the labeler was unsure.

## Errors of the chosen rule (`field_cued_links`)

**15 wrong parents:**

| Kind | Count | Examples |
|---|---|---|
| Child, sibling or companion on a line with a cue word | 8 | `SWE-rebench-V2 → …-Filtered-Verified` (its own filtered children); `FineWeb2-HQ → FineWeb2-embedded` (sibling); `wmt24pp → wmt24pp-images` (companion); `SHP → eli5` (comparison; the cue word "source" came from the URL anchor `#source-data`) |
| Label decision disputed, all on `unsure` rows | 5 | `wmt/wmt_t2t → 4 Helsinki-NLP corpora` (the card field names them; the label called them external); `songweig/imagenet_sketch → imagenet-1k` (field says extended, label says only the class list was reused) |
| Grandparent | 1 | `Qdrant/Coyo-VE → kakaobrain/coyo-700m` (direct parent is the LLaVA-OneVision mix) |
| Comparison | 1 | `W8Yi/tcga-wsi-uni2h-features → MahmoodLab/UNI2-h-features` ("Unlike the official … release") |

**45 missed parents** (main reasons):

| Reason | Examples |
|---|---|
| Link without a cue word on the same line (tables, lists, cue on the line before) | `IFM/K2Datasets` (7 parents in a table), `Zyphra/Zyda` (list under a "Source Data" heading), `PrimeIntellect/SWE-rebench-V2` ("Full re-upload of" on the line before the link) |
| Parent only **named**, not linked, and not in our name list or not right after a cue | `zai-org/LongBench` (8), `speechbrain/LoquaciousSet` (3), `EarthSpeciesProject/NatureLM-audio-training` (2) |
| Parent deleted from HF (unreachable) | `allenai/s2orc`, `cerebras/SlimPajama-627B`, `Samsung/samsum`, … (8 links) |
| Field written as "other-…" although an HF copy exists | `google-research-datasets/paws-x` (`extended|other-paws`) |

## Decision

DataTrust will use lineage to warn about **license conflicts**, and a wrong parent could wrongly accuse a
dataset. So **precision matters more than recall**:

- **Strong lineage edges** (used for license-conflict warnings and the trust score): rule **`field_cued_links`**
  — precision 0.76 (0.81 on sure rows), recall 0.51.
- **Weak edges** (uncued links and phrase matches) are kept in the graph with their evidence and shown as
  "mentioned", but never used to raise a warning.

## Ideas for later (not applied — changing rules after seeing the test answers would inflate the score)

- Look for a cue on the **previous line** and in **section headings** ("Source Data") and table headers.
- Ignore cue words inside URLs (`#source-data`).
- Detect "filtered/embedded/images" **children** by name similarity to the dataset itself.
- Add names from tables and lists to phrase matching.
- Any such change must be checked on **new** labeled data, not on these 100 rows.
