# Lineage labeling guide

You are making the **"gold" answers** for DataTrust's lineage detector: for each dataset in
`lineage_gold.csv`, which **Hugging Face datasets** was it built from?

The detector's accuracy (precision and recall) will be measured against these answers, so
**follow the same rules for every row**, and **never look at the detector's output while labeling**.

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
