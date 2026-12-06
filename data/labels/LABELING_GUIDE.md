# Lineage labeling guide

You are making the **"gold" answers** for DataTrust's lineage detector: for each dataset in
`lineage_gold.csv`, which **Hugging Face datasets** was it built from?

The detector's accuracy (precision and recall) will be measured against these answers, so
**follow the same rules for every row**, and **never look at the detector's output while labeling**.

## Who labeled the current set

All 100 rows were labeled on **2026-11-26 by Claude (an AI assistant)**, at the project owner's
request, from the README cards collected on 2026-10-18. They are **AI-labeled, not human-verified**.
The labels were written before any lineage-detection code existed, but the same assistant also writes
that code, so precision/recall measured on this set should be reported as "against AI-made labels".
Re-checking rows by hand (and noting it in `notes`) would make the set stronger.

## What to do for each row

1. Open the `url` in your browser and read the **whole dataset card** (not just `text_snippet`,
   which is only a hint to help you start).
2. Fill in the four empty columns:

| Column | What to write | Example |
|---|---|---|
| `true_parents` | HF dataset IDs this dataset was **built from**, `owner/name`, separated by `;`. Write `none` if there are none. | `rajpurkar/squad; google/boolq` |
| `external_sources` | Sources that are **not** HF datasets (websites, papers, other platforms), separated by `;`. Leave empty if none. | `Wikipedia; Common Crawl` |
| `confidence` | `sure` or `unsure` | `sure` |
| `notes` | Anything odd, in a few words | `parent named but no link` |

## What counts as a parent

Count it as a parent **only if** the card says the data was **taken from, built from, translated
from, filtered from, or is a subset/extension/version of** that dataset. Examples that count:

- "This is a cleaned **subset of** `allenai/c4`."
- "We **translated** SQuAD into French." → find SQuAD's HF ID (`rajpurkar/squad`).
- `source_datasets: extended|squad` in the card header.
- "Questions were **taken from** GSM8K." → `openai/gsm8k`.

Do **not** count:

- Datasets only **compared with**, **evaluated against**, or **mentioned as related work**.
- Datasets used to **train the model** that generated this data (unless their data is included).
- **Models** (e.g. "generated with Llama 3") — models are not datasets.
- Code-loading examples like `load_dataset("x")` for **this** dataset itself.
- **Raw sources** — Wikipedia, Common Crawl, Reddit, GitHub, websites, archives, other platforms
  (figshare, ModelScope) — even when the card's `source_datasets` field names them
  (e.g. `extended|wikipedia`). These go in `external_sources`.
- **Siblings and companions** — "see also", other parts of the same release, the other half of a split
  upload, a benchmark released alongside, or the same dataset under the owner's old name.
- **Children** — datasets built *from this one* that the card happens to link.

## Rules added while labeling (2026-11-26)

These cases came up in the real cards and are decided like this, for every row:

- **Direct parents only.** If A is built from B, and B from C, label A → B only. The lineage graph
  finds C through B.
- **Re-uploads, mirrors, repacks and resized copies count**: their parent is the original HF dataset.
- **"Version 2 of X" counts** when the card says it is a new version or refresh of X.
- **Named-only datasets** (no link) are mapped to their **official** HF upload (authors' organisation).
  If there is no official upload, the name goes in `external_sources`.
- **Parents that were deleted from HF** stay in `true_parents` (the card still names them) and are
  listed in `notes` as "no longer on HF".
- **A dataset that uses only the class list / label set** of another dataset (but new data) has no parent.
- **Empty cards** (only a license) get `none` with confidence `unsure`.

## Finding the right HF ID

- If the card links to `huggingface.co/datasets/owner/name`, use `owner/name`.
- If it only names the dataset ("based on SQuAD"), search it on <https://huggingface.co/datasets>
  and use the **original** upload (usually the most-downloaded one, often from the authors' org).
- Old datasets moved under an owner (e.g. `squad` → `rajpurkar/squad`): use the **current** ID shown
  in the browser address bar.
- If you cannot find it on HF, put it in `external_sources` instead and mention it in `notes`.

## Tips

- **Edit the file in VS Code or Excel.** It is saved with a marker so Excel shows non-English text
  correctly. Keep it as **CSV** when saving (Excel: *File → Save As → CSV UTF-8*).
- **Label in batches** (for example 20 at a time) and commit after each batch. Unfilled rows are
  simply skipped by the evaluation, so a partly labeled file still works.
- When unsure, pick your best answer, set `confidence` to `unsure`, and explain in `notes`. The
  evaluation can then be reported with and without the unsure rows.
- Spend at most about 2 minutes per dataset. If a card is too long or confusing, mark `unsure`.

## Why these rules

Every rule above exists so that two different people would label the same dataset the same way.
If labels are inconsistent, the precision/recall numbers would measure the labeler, not the detector.
