# DataTrust

[![CI](https://github.com/Shalin056/Datatrust/actions/workflows/ci.yml/badge.svg)](https://github.com/Shalin056/Datatrust/actions/workflows/ci.yml)

DataTrust is a data pipeline that checks Hugging Face datasets for licensing and provenance risks. It collects
dataset metadata and README files ("dataset cards"), cleans them into one table, identifies which dataset was built
from which, and reports license conflicts and near-duplicate cards.

> **Disclaimer:** Results are automatic, simplified readings of public information. They are not legal advice.
> Always read a dataset's actual license before using it.

## Contents

- [Problem](#problem)
- [Features](#features)
- [Results](#results)
- [Architecture](#architecture)
- [Getting started](#getting-started)
- [Configuration](#configuration)
- [Testing](#testing)
- [Project structure](#project-structure)
- [Limitations](#limitations)
- [Roadmap](#roadmap)
- [Documentation](#documentation)
- [License](#license)

## Problem

Datasets on Hugging Face are widely used to train AI models, but their licenses and origins are not verified. A
dataset can carry a permissive license while being derived from a dataset that forbids commercial use. Users who rely
on the label alone may break the terms of the original dataset.

DataTrust addresses four questions:

1. Is the license stated, and what does it allow?
2. Was the dataset built from another dataset with a stricter license?
3. Is its documentation nearly identical to that of another dataset?
4. Is it maintained and documented? *(input data collected; health checks planned)*

## Features

| Feature | Description | Status |
|---|---|---|
| Collection | Resumable download of metadata and cards, with retries and rate-limit handling | Available |
| Cleaning | One typed table with license categories, card sections and quality flags | Available |
| Lineage | Parent datasets found from card fields, links and phrases, each with evidence | Available |
| License conflicts | Every child license compared with its parent's license | Available |
| Near-duplicates | Similar cards found with MinHash LSH, then scored exactly | Available |
| Health checks | Stale or poorly documented datasets | Planned |
| Trust score | An explainable score from 0 to 100 | Planned |
| API, website, badge | Public access to the reports | Planned |

## Results

Results for the 5,000 most-downloaded datasets, collected on 18 October 2026.

**Documentation and licenses**

- 39% have no README.
- 50% state no license in their tags or README; 31% have a permissive license.
- Of the 3,041 datasets with a README, 16% describe their sources and 12% describe limitations or bias.
- 34% are flagged as *likely not a dataset* (such as file hosting or model weights). They receive 23.5% of all downloads.

**Lineage and checks**

| Measure | Result |
|---|---|
| Lineage links | 2,304 (641 strong, 1,663 weak) |
| License conflicts on strong links | 12 |
| Strong links that cannot be judged (parent license unknown) | 397 |
| Near-duplicate card pairs (Jaccard similarity ≥ 0.8) | 272 |
| Lineage precision / recall | 0.76 / 0.51 |

Precision and recall were measured on 100 datasets with AI-generated labels that have not been verified by a person.
See the [lineage evaluation](docs/lineage_evaluation.md).

A *strong* link is one named in the card's `source_datasets` field, or a link on a line with wording such as "based on"
or "subset". Only strong links are treated as warnings.

## Architecture

```
Hugging Face API
      │
      ▼
  collector ──► data/raw/*.jsonl
      │
      ▼
  clean_metadata (Spark) ──► data/clean/datasets.parquet
      │
      ▼
  refresh_names ──► data/raw/name_resolutions.json
      │
      ▼
  build_graph (Spark) ──► data/output/lineage_edges.parquet
      │
      ▼
  license_conflicts (DuckDB, Spark) ──► data/output/license_conflicts*.parquet

  duplicates (Spark; reads raw cards + clean table) ──► data/output/card_duplicates.parquet
```

- **Stages communicate through files,** so each one can be repeated on its own.
- **Network access is separate from computation.** Spark jobs run offline.
- **Rules are stored as data** in `configs/` and can be changed without editing code.
- **Unknown licenses are reported as unknown,** never as compatible.

**Technology:** Python 3.12, PySpark 4.1, DuckDB, Parquet, Docker, pytest, ruff and GitHub Actions.

## Getting started

### Requirements

- Python 3.12
- Docker Desktop, for the Spark jobs
- A free Hugging Face read token (optional; it raises the rate limits)

### Installation

```bash
git clone https://github.com/Shalin056/Datatrust.git
cd Datatrust
python -m venv .venv
.venv\Scripts\Activate.ps1          # Windows; on macOS/Linux: source .venv/bin/activate
pip install -r requirements-dev.txt
cp .env.example .env                # add the token as HF_TOKEN
docker compose build pipeline
```

### Running the pipeline

Run the stages in this order. `--limit 50` collects a small sample; leave it out to collect the configured number.

```bash
# 1. Collect metadata and cards
python -m datatrust.collector.run_collect --limit 50

# 2. Clean the raw data
docker compose run --rm pipeline python -m datatrust.pipelines.clean_metadata

# 3. Resolve dataset names (network)
python -m datatrust.lineage.refresh_names

# 4. Build the lineage graph
docker compose run --rm pipeline python -m datatrust.lineage.build_graph

# 5. Check licenses
python -m datatrust.checks.license_conflicts

# 6. Find near-duplicate cards
docker compose run --rm pipeline python -m datatrust.checks.duplicates
```

The results are Parquet files in `data/output/`.

### Reviewing results by hand

```bash
python -m datatrust.review.make_review_page
```

This builds `data/output/human_review.html`, an offline page with 30 datasets from the evaluation labels and 30 pairs of
similar cards. The review is blind: existing labels and similarity scores are kept out of the page and stored in
`data/labels/human_review_key.csv`. The review itself has not been completed yet.

## Configuration

| File | Purpose |
|---|---|
| `.env` | Token and optional `MAX_DATASETS` override (not committed) |
| `configs/settings.yaml` | Collection size, paths, timeouts and retries |
| `configs/licenses.yaml` | License IDs and their categories |
| `configs/license_aliases.yaml` | License names and phrases found in card text |
| `configs/license_rules.yaml` | License combinations that conflict |
| `configs/card_sections.yaml` | Headings that identify card sections |
| `configs/lineage_rules.yaml` | Wording and names used to detect parents |
| `configs/duplicate_rules.yaml` | Similarity thresholds |

## Testing

```bash
pytest                                       # plain Python tests; Spark tests are skipped without PySpark
docker compose run --rm pipeline pytest      # all tests, including Spark
ruff check .                                 # lint
```

The suite has 302 tests, 42 of which run Spark. Continuous integration runs on every push, on Linux and Windows, and
requires at least 90% coverage (currently 98%).

## Project structure

```
configs/       Settings and rule files
data/          Raw, clean and output data (not committed) and evaluation labels
datatrust/
  collector/   Download from Hugging Face
  pipelines/   Cleaning, license and card parsing
  lineage/     Parent detection, name resolution and evaluation
  checks/      License conflicts and near-duplicates
  review/      Page for checking results by hand
docker/        Spark image
docs/          Technical reports
tests/         Plain Python and Spark tests
```

## Limitations

- License checks use broad categories, not exact legal terms.
- Lineage detection misses about half of the labeled parents.
- Near-duplicate detection compares README text, not the data itself.
- Section detection uses English keywords; cards it cannot judge are marked as unclear.
- The published results are a single snapshot of the 5,000 most-downloaded datasets.

## Roadmap

- [x] v0.1.0: Collection and cleaning
- [ ] v0.2.0: Lineage, license conflicts and near-duplicates (implemented); health checks (planned)
- [ ] v0.3.0: Trust score
- [ ] v0.4.0: Public JSON API
- [ ] v0.5.0: Search website and badge
- [ ] v0.6.0: Scheduled data refresh
- [ ] v1.0.0: Public launch

## Documentation

- [Lineage evaluation](docs/lineage_evaluation.md): accuracy method and results
- [Code audit](docs/code_audit.md): findings and fixes
- [Labeling guide](data/labels/LABELING_GUIDE.md): rules for the evaluation labels

## License

The code is released under the [MIT License](LICENSE).
