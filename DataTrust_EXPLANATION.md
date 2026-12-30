# DataTrust: My Study Guide

This guide explains the whole project, from the first idea to today.

- **Written on:** 2026-12-29, for the code at commit `ae34972`. Updated the same day for the human-review page.
- **Where facts come from:** the code, the configs, the tests, the git history, the files in `docs/`, and the
  real output tables in `data/`. Some reasons and plans come from the old project handbook. That file was removed, but it is
  still in the git history.
- **"Likely reason"** means the project does not write the reason down. It is my best explanation.
- **"Planned"** means it is not built yet. Never describe a planned part as finished.

## Table of contents

1. [Project in 30 seconds](#1-project-in-30-seconds)
2. [The problem](#2-the-problem)
3. [The solution](#3-the-solution)
4. [Tools and languages](#4-tools-and-languages)
5. [Architecture](#5-architecture)
6. [Project flow](#6-project-flow)
   - [The example](#the-example)
   - [Step by step](#step-by-step)
   - [Commands in order](#commands-in-order)
7. [File-by-file guide](#7-file-by-file-guide)
   - [Folder tree](#folder-tree)
   - [Root and setup files](#root-and-setup-files)
   - [Config files](#config-files)
   - [Shared helpers](#shared-helpers)
   - [Collector](#collector)
   - [Pipelines](#pipelines)
   - [Lineage](#lineage)
   - [Checks](#checks)
   - [Review](#review)
   - [Data and docs](#data-and-docs)
   - [Tests](#tests)
8. [Key concepts](#8-key-concepts)
   - [Data collection concepts](#data-collection-concepts)
   - [Spark concepts](#spark-concepts)
   - [License concepts](#license-concepts)
   - [Lineage concepts](#lineage-concepts)
   - [Near-duplicate concepts](#near-duplicate-concepts)
   - [Measuring concepts](#measuring-concepts)
   - [Engineering concepts](#engineering-concepts)
9. [Project journey](#9-project-journey)
10. [Current status](#10-current-status)
11. [Interview questions](#11-interview-questions)
    - [Basics](#basics)
    - [Design decisions and trade-offs](#design-decisions-and-trade-offs)
    - [Algorithms and Spark](#algorithms-and-spark)
    - [Scaling](#scaling)
    - [Security](#security)
    - [Testing](#testing)
    - [Failure cases](#failure-cases)
    - [Improvements and honesty](#improvements-and-honesty)
12. [Quick revision sheet](#12-quick-revision-sheet)

---

## 1. Project in 30 seconds

**Say this out loud:**

> "Hugging Face is a website where people share datasets for training AI. Anyone can upload, and nobody checks
> the license or where the data came from. DataTrust checks this automatically. I collected the 5,000
> most-downloaded datasets, cleaned them with Apache Spark, and built a family tree that shows which dataset was
> built from which. Then I check if a dataset's license breaks its parent's license, and I find copied dataset
> pages. On real data, it found 641 strong family links and 12 possible license conflicts.
> The data pipeline works and is tested. The trust score, the API and the website are the next steps."

**Shorter version:**

> "DataTrust is a data pipeline that finds license risks and copies among Hugging Face datasets."

Words you need first:

| Word | Meaning |
|---|---|
| **Dataset** | A collection of data, for example 10,000 questions with answers. |
| **Hugging Face (HF)** | A website where people share AI models and datasets. |
| **License** | The rules that say how you may use something. |
| **Pipeline** | A chain of steps. Each step reads the result of the step before it. |
| **README / dataset card** | The page that explains a dataset. "Card" and "README" mean the same thing here. |
| **Metadata** | Facts about a dataset, such as its license, dates and number of downloads. |
| **Repo** | Short for repository: a folder of files that is stored online, on Hugging Face or GitHub. |
| **API** | A way for one program to ask another program for data. |
| **Apache Spark** | A tool that processes large tables by splitting the work into parts. |
| **License conflict** | A dataset allows something that its parent forbids. |

> **Remember this:** DataTrust collects, cleans, links and checks datasets. The score and website are still planned.

---

## 2. The problem

### What it is

A person picks a dataset from Hugging Face and trains an AI model with it. They usually do not know:

1. Is the license real, and is it safe for my use?
2. Was this dataset built from another dataset with a **stricter** license?
3. Is it a near-copy of another dataset?
4. Is it abandoned or badly documented?

### Who has it

- **Machine learning engineers and researchers** who choose training data.
- **Companies** that need a first check before a lawyer looks.
- **Dataset authors** who want to show that their work is well documented.

### Why it matters

Here is the main danger, step by step:

1. Dataset A says "no commercial use".
2. Someone builds dataset B from A.
3. They label B as `mit`. MIT is a license that allows almost anything.
4. A company uses B in a product because the label looks safe.
5. The company may now be breaking the rules of A, without knowing it.

### Evidence from the project's own data

These numbers cover the top 5,000 datasets by downloads, collected on 2026-10-18.

| Finding | Number |
|---|---|
| No README at all | 1,953 (39%) |
| No license in the tags or in the README | 2,502 (50%) |
| Clearly permissive license ("use it freely, give credit") | 1,572 (31%) |
| README has a real "sources" section | 488 (16% of the 3,041 with a README) |
| README has a real "limitations" section | 365 (12% of the 3,041 with a README) |
| Not updated for more than one year | 1,501 (30%) |
| Probably not a real dataset (file hosting, model files) | 1,689 (34%) |
| Share of all downloads that go to those "not real" ones | 23.5% |

> **Remember this:** a "free to use" label can hide a parent dataset that is not free to use.

---

## 3. The solution

### What DataTrust does

It works in stages. Each stage saves files, and the next stage reads them.

1. **Collect.** Download the dataset list and every README from Hugging Face.
2. **Clean.** Turn the messy raw data into one tidy table with one row per dataset.
3. **Link.** Find each dataset's parents. This is called **lineage**: which dataset was built from which.
4. **Check licenses.** For every link, compare the child's license with the parent's license.
5. **Check copies.** Find pairs of README pages with almost the same text.
6. **Score, API, website, badge.** *Planned.* A trust score from 0 to 100 with reasons.

### A real-life analogy

Think of a **food safety inspector** in a supermarket.

| Supermarket | DataTrust |
|---|---|
| Collect every product's label | Download metadata and READMEs |
| Rewrite messy labels in one standard form | Clean everything into one table |
| Ask which ingredients each product was made from | Lineage (parent datasets) |
| "It says nut-free, but one ingredient contains nuts!" | License conflict |
| Two brands with the same label text | Near-duplicate card |
| A final hygiene grade on the door | Trust score (planned) |

The inspector does not go to court. The inspector raises a **flag** so a person can look closer. DataTrust also
says in its output that it is **not legal advice**.

### Three ideas that guide the design

1. **"Unknown" is never "OK".** If a license is unclear, the result is `parent_unknown` or `child_unknown`.
2. **A false accusation is worse than a missed case.** So only strong evidence can create a warning.
3. **Rules must be explainable.** There is no machine learning model that decides. Every link keeps its evidence.

> **Remember this:** DataTrust is an inspector that checks labels and ingredients, then raises flags with evidence.

---

## 4. Tools and languages

Two words first. A **library** is ready-made code that you add to your project. **CI** means that a computer runs your
checks on every push ([more](#engineering-concepts)).

### Used today

| Tool | What it does here | Why it was chosen | Alternatives |
|---|---|---|---|
| **Python 3.12** | The main language. | It was chosen as the main language for data work. | Scala, Java, SQL |
| **requests** | Sends web requests to Hugging Face. | Likely reason: simple, and it handles sessions and page links. | httpx, aiohttp, the `huggingface_hub` library |
| **python-dotenv** | Reads the secret token from the `.env` file. | Keeps secrets out of the code. | Plain environment variables, a secret manager |
| **PyYAML** | Reads the rule files in `configs/`. YAML is a simple text format for settings. | Rules can change without changing code. | JSON, TOML, a database |
| **Apache Spark (PySpark 4.1.3)** | Processes tables in parallel. Runs the cleaning, lineage and copy-finding jobs. | It is strong at finding near-copies. **Learning Spark is also a main goal of this project.** | DuckDB, Polars, pandas, Dask |
| **Java 17** | Spark needs it to run. | Spark 4 needs Java 17 or newer. | Java 21 |
| **NumPy** | Spark's machine learning tools need it. | Required, not a free choice. | None for this use |
| **DuckDB 2.0.1** | A small, fast SQL database inside Python. Reads Parquet files on Windows. | The right size for small tables. Needs no Java and no Docker. | SQLite, Polars, pandas |
| **JSONL** | Raw file format. One JSON record per line. | Can add one line at a time, so a crash loses little. | CSV, one big JSON file, a database |
| **Parquet** | Clean file format. Stores tables by column, compressed and typed. | Raw files are about 54 MB. The clean table is 2.3 MB. | CSV, ORC, Avro |
| **Docker + Docker Compose** | Runs Spark in a small Linux box. | Spark on plain Windows needs extra helper files. Docker works the same everywhere. | WSL, a virtual machine, a cloud notebook |
| **pytest** | Runs the automatic tests. | Likely reason: it is the common choice for Python. | unittest |
| **coverage** | Measures which lines of code the tests run. | Stops new code from arriving without tests. | pytest-cov (a wrapper around it) |
| **ruff** | Checks the code for mistakes and style. | Likely reason: fast, and one tool does many checks. | flake8, pylint, isort |
| **GitHub Actions** | Runs the checks on every push. | Free for public repos. | GitLab CI, Jenkins, CircleCI |
| **Git + GitHub** | Stores the code and its history. | Free and visible to recruiters. | GitLab, Bitbucket |

### Planned, not built

| Tool | Planned use |
|---|---|
| FastAPI + Pydantic | The public JSON API |
| React (Vite) | The search website and report pages |
| shields.io | The badge for READMEs |
| Hugging Face Spaces | Hosting the API |
| Cloudflare Pages | Hosting the website |

**None of these have code in the project yet.**

### Tools that were rejected

- **Hadoop (HDFS)** spreads files over many computers. The project has one computer and little data. It would add
  work and no benefit.
- **A hosted AI chatbot** costs money and could give wrong legal advice.
- **AI for scoring** was rejected because scores must be repeatable and explainable.

> **Remember this:** Spark for heavy jobs and learning, DuckDB for small joins, Docker so Spark runs anywhere.

---

## 5. Architecture

**Architecture** means the main parts of a system and how they connect.

### Diagram

```
                     Hugging Face website (API + README files)
                          │                         ▲
                          │ download                │ ask: "what is this
                          ▼                         │ name's current ID?"
 STAGE 1  ┌──────────────────────────┐              │
 collect  │ collector/run_collect.py │              │
          └────────────┬─────────────┘              │
                       ▼                            │
          data/raw/datasets.jsonl                   │
          data/raw/cards.jsonl                      │
                       │                            │
 STAGE 2  ┌────────────▼─────────────┐              │
 clean    │ pipelines/               │              │
 (Spark)  │   clean_metadata.py      │              │
          └────────────┬─────────────┘              │
                       ▼                            │
          data/clean/datasets.parquet               │
                       │                            │
 STAGE 3  ┌────────────▼─────────────┐              │
 names    │ lineage/refresh_names.py ├──────────────┘
          └────────────┬─────────────┘
                       ▼
          data/raw/name_resolutions.json
                       │
 STAGE 4  ┌────────────▼─────────────┐
 link     │ lineage/build_graph.py   │
 (Spark)  └────────────┬─────────────┘
                       ▼
          data/output/lineage_edges.parquet
                       │
 STAGE 5  ┌────────────▼──────────────┐     ┌─────────────────────────┐
 check    │ checks/                   │     │ checks/duplicates.py    │
          │  license_conflicts.py     │     │ (Spark)                 │
          │  license_conflicts_       │     │ reads cards + clean     │
          │  spark.py                 │     │ table, not the edges    │
          └────────────┬──────────────┘     └───────────┬─────────────┘
                       ▼                                ▼
          license_conflicts.parquet          card_duplicates.parquet
          license_conflicts_spark.parquet
                       │                                │
                       └───────────────┬────────────────┘
                                       ▼
 PLANNED             trust score ─► API ─► website + badge
```

### What each part does

| Part | Folder | Job |
|---|---|---|
| **Collector** | `datatrust/collector/` | The only stage that downloads the bulk data. It does not clean anything. |
| **Pipelines** | `datatrust/pipelines/` | Cleans raw data. Decides the license category and finds README sections. |
| **Lineage** | `datatrust/lineage/` | Finds parents, resolves names, builds the edges, and measures accuracy. |
| **Checks** | `datatrust/checks/` | Uses the clean table and the edges to find problems. |
| **Configs** | `configs/` | Holds the rules as text files. |
| **Tests + CI** | `tests/`, `.github/` | Prove that the parts work. |

### How the parts connect

**They connect through files, not through direct calls.** One job writes a file. The next job reads it.

- *Why?* If stage 4 fails, you fix it and run stage 4 again. You do not download everything again.
- *Cost:* you must run the jobs in the right order by hand. There is no single "run everything" command yet.

### Two important separations

1. **Network work is separate from computing work.** Only `run_collect`, `refresh_names` and `evaluate` can use the
   internet. All Spark jobs work offline. So Spark jobs are repeatable and do not hit web limits.
2. **Plain Python logic is separate from Spark.** For example, `clean_rules.py` knows the rules for *one* dataset.
   `clean_metadata.py` runs those rules on *all* datasets. So the rules can be tested in seconds without Spark.

> **Remember this:** stages talk through files; network is apart from computing; rules are apart from Spark.

---

## 6. Project flow

### The example

We follow one real dataset: **`allenai/tulu-3-sft-mixture`**. It is a mixture of training examples for AI models.
All values below come from the real files in `data/`.

The final answer we expect: *"This dataset uses the open license ODC-BY, but one of its parents,
`HuggingFaceH4/no_robots`, does not allow commercial use."*

### Step by step

**Step 1. Start the collector.**
File: [`run_collect.py`](datatrust/collector/run_collect.py). Function: `main()`.

- `load_settings()` in `config.py` reads the settings and the secret token.
- It builds an `HFClient`, the object that talks to Hugging Face.

**Step 2. Download the dataset list.**
File: [`fetch_datasets.py`](datatrust/collector/fetch_datasets.py). Function: `fetch_dataset_list()`.

- It asks the **API** for the most-downloaded datasets, up to 1,000 per page. (An API is a way for programs to ask
  another program for data.)
- `HFClient.get_paged_json()` follows the "next page" link until there are enough.
- `to_record()` keeps only the needed fields.
- `write_jsonl()` saves everything to `data/raw/datasets.jsonl`.

Our dataset's row now contains, among other fields:

```json
{"dataset_id": "allenai/tulu-3-sft-mixture", "license_from_tags": ["odc-by"],
 "downloads": 30570, "last_modified": "2024-12-02T19:48:33.000Z"}
```

**Step 3. Download the README.**
File: [`fetch_cards.py`](datatrust/collector/fetch_cards.py). Functions: `fetch_all_cards()`, `fetch_card()`.

- It downloads `README.md` (7,705 characters, status `ok`).
- `append_jsonl()` adds one line to `data/raw/cards.jsonl` **immediately**. A crash loses at most one card.

**Step 4. Read the raw files in Spark.**
File: [`clean_metadata.py`](datatrust/pipelines/clean_metadata.py). Function: `read_raw()`.

- It uses the hand-written column types from `raw_schemas.py`.
- `read_latest_cards()` in `raw_cards.py` keeps only one card row per dataset.

**Step 5. Join and clean.**
Functions: `join_cards()`, then `add_clean_fields()`.

- The join puts each dataset next to its README.
- For every row, Spark calls `build_clean_fields()` in [`clean_rules.py`](datatrust/pipelines/clean_rules.py).
- `parse_card()` finds these sections: `citation`, `license`, `structure`.
- The dataset has a license tag, so the tag wins. The README license text is not used.
- `normalize_license()` looks up `odc-by` in `licenses.yaml` and returns the category `permissive`.
- `source_datasets_from()` keeps the list of 18 sources that the authors wrote in the card header.

**Step 6. Finish and save the clean row.**
Functions: `select_final_columns()`, `add_not_a_dataset_flag()`, `check_quality()`.

- Text dates become real dates. `days_since_update` becomes 685.
- `likely_not_a_dataset` is `False`, because it has a README.
- `check_quality()` stops the job if rows were lost or repeated.
- The row is written to `data/clean/datasets.parquet`.

**Step 7. Find the current names of the parents.**
File: [`refresh_names.py`](datatrust/lineage/refresh_names.py). Class: `NameResolver` in `name_resolver.py`.

- Datasets get renamed. The card says `CohereForAI/aya_dataset`, but the current ID is `CohereLabs/aya_dataset`.
- The resolver asks Hugging Face once per unknown name and saves the answer in `name_resolutions.json`.

**Step 8. Build the family links.**
File: [`build_graph.py`](datatrust/lineage/build_graph.py). Function: `extract_edges()`.

- For every dataset, Spark calls `extract_links()` in `extract_links.py`.
- `parents_from_source_field()` finds `HuggingFaceH4/no_robots` in the header list.
- `parents_from_hf_links()` also finds a link to it in the README.
- `merge_candidates()` joins the two findings into one, with methods `["hf_link", "source_field"]`.
- `edge_strength()` in `edges.py` says **strong**, because the authors named it in the header.

Our dataset gets **19 edges: 18 strong and 1 weak**. The weak one is `allenai/blog-images`. It is only a link to a
banner picture, so it is not a real parent. This shows why weak edges never cause warnings.

**Step 9. Check the licenses.**
File: [`license_conflicts.py`](datatrust/checks/license_conflicts.py). Functions: `read_edges_with_licenses()`, `check_edge()`.

- DuckDB joins each edge with the child's license and the parent's license.
- `check_edge("non_commercial", "permissive", rules)` finds a match in `license_rules.yaml`.

```python
# datatrust/checks/license_conflicts.py
rule = rules["conflicts"].get(parent_category)
if rule and child_category in rule["child_categories"]:
    return "conflict", rule["reason"]
```

Result for the 18 strong edges: **1 conflict, 7 ok, 10 parent_unknown**.

**Step 10. The final output.** One row in `data/output/license_conflicts.parquet`:

| Column | Value |
|---|---|
| child_id | `allenai/tulu-3-sft-mixture` |
| child_license_ids | `odc-by` |
| parent_id | `HuggingFaceH4/no_robots` |
| parent_license_ids | `cc-by-nc-4.0` |
| strength / status | `strong` / `conflict` |
| reason | The parent dataset does not allow commercial use, but this dataset's license does. |
| evidence | `source_datasets: HuggingFaceH4/no_robots` |

**Step 11. Check for copies.**
File: [`duplicates.py`](datatrust/checks/duplicates.py). Function: `find_pairs()`.

- The README is compared with other READMEs. No similar pair was saved for this dataset.
- A dataset that *does* match: `idleengine/fineweb` has the same card text as `HuggingFaceFW/fineweb` (similarity 1.0).

**An honest detail about this example.** The authors themselves write that "some portions of the dataset are
non-commercial". So they are not hiding anything. DataTrust reads the `odc-by` tag and raises a flag. A person must
then read the card. That is the correct way to use the tool.

### Commands in order

Run these from the project folder. Commands with `docker compose` need Docker Desktop to be open.

| # | Command | Writes |
|---|---|---|
| 1 | `python -m datatrust.collector.run_collect` | `data/raw/*.jsonl` |
| 2 | `docker compose run --rm pipeline python -m datatrust.pipelines.clean_metadata` | `data/clean/datasets.parquet` |
| 3 | `python -m datatrust.lineage.refresh_names` | `data/raw/name_resolutions.json` |
| 4 | `docker compose run --rm pipeline python -m datatrust.lineage.build_graph` | `lineage_edges.parquet` |
| 5 | `python -m datatrust.checks.license_conflicts` | `license_conflicts.parquet` |
| 6 | `docker compose run --rm pipeline python -m datatrust.checks.license_conflicts_spark` | `license_conflicts_spark.parquet` |
| 7 | `docker compose run --rm pipeline python -m datatrust.checks.duplicates` | `card_duplicates.parquet` |

Useful extras:

- `python -m datatrust.lineage.evaluate` measures how accurate the lineage is.
- `docker compose run --rm pipeline python -m datatrust.pipelines.inspect_raw` prints facts about the raw data.
- `pytest` runs the tests. `ruff check .` checks the style.

> **Remember this:** collect → clean → resolve names → link → check licenses → check copies.

---

## 7. File-by-file guide

### Folder tree

```
datatrust/                      (project root)
├── README.md, LICENSE
├── pyproject.toml              tool settings
├── requirements*.txt           3 lists of libraries
├── docker-compose.yml, .dockerignore
├── .env.example, .gitignore, .gitattributes
├── .github/workflows/ci.yml    automatic checks
├── docker/spark.Dockerfile     recipe for the Spark box
├── configs/                    7 rule and settings files
├── datatrust/                  the Python code
│   ├── config.py, io_utils.py, logging_setup.py
│   ├── collector/              download
│   ├── pipelines/              clean
│   ├── lineage/                family links
│   ├── checks/                 license conflicts and copies
│   └── review/                 page for checking results by hand
├── data/
│   ├── raw/, clean/, output/   made by the jobs, not in Git
│   ├── labels/                 answer sheet and review key (in Git)
│   └── samples/                empty for now
├── docs/                       audit and evaluation reports
└── tests/                      20 plain test files + 6 Spark test files
```

### Root and setup files

| File | Purpose | Works with |
|---|---|---|
| [`README.md`](README.md) | Formal front page: problem, features, results, how to run, limitations, roadmap. | Shows the CI badge |
| `LICENSE` | MIT license for the project's own code. | |
| `pyproject.toml` | Settings for pytest, coverage and ruff. | All tests, CI |
| `requirements.txt` | Libraries needed to run. Exact versions. | Included by the other two |
| `requirements-dev.txt` | Adds pytest, coverage, ruff. | Windows setup, CI, Docker |
| `requirements-pipeline.txt` | Adds PySpark and NumPy. | Docker, CI Spark job |
| `docker/spark.Dockerfile` | Builds the Linux box: Python 3.12, Java 17, PySpark, test tools. | `docker-compose.yml` |
| `docker-compose.yml` | Defines one service, `pipeline`. Shares the project folder with the box. | The Dockerfile, `.env` |
| `.dockerignore` | Keeps `.env`, `data` and `.git` out of the image. | Docker build |
| `.env.example` | Template for secrets. Has no real values. | Copied to `.env` |
| `.gitignore` | Keeps secrets, big data and caches out of Git. | Git |
| `.gitattributes` | Uses Linux line endings, so scripts work in Docker. | Git |
| `.github/workflows/ci.yml` | Runs lint (style checks), tests on Linux and Windows, and Spark tests with coverage. | requirements, `pyproject.toml` |

### Config files

These files hold **rules as data**. You can change a rule without touching the code.

| File | What it holds | Read by |
|---|---|---|
| `settings.yaml` | How many datasets, page size, paths, timeout, retries. | `config.py` |
| `licenses.yaml` | Each license ID, its full name and its category. | `normalize_license.py` |
| `license_aliases.yaml` | Different spellings of licenses, and warning phrases like "academic use only". | `license_from_text.py` |
| `card_sections.yaml` | README heading keywords for 7 sections. Order matters. | `parse_cards.py` |
| `lineage_rules.yaml` | "Built from" words, names to skip, and names that are too common. | `extract_links.py`, `phrase_links.py` |
| `license_rules.yaml` | Which child licenses conflict with which parent licenses, and why. | `license_conflicts.py` (and the Spark version) |
| `duplicate_rules.yaml` | Limits for finding copied cards. | `card_text.py`, `duplicates.py` |

### Shared helpers

**[`datatrust/config.py`](datatrust/config.py)** loads all settings.

- `load_settings()` reads the YAML file and `.env`, and returns one dictionary.
- `parse_positive_int()` checks that a number is whole and above 0.
- `project_path()` turns `data/raw` into a full path.
- Works with: almost every job.

**[`datatrust/io_utils.py`](datatrust/io_utils.py)** reads and writes JSONL.

- `write_jsonl()` replaces a file. `append_jsonl()` adds one line.
- `ends_mid_line()` notices if a crash left half a line. Then the next record starts on a new line.
- `read_jsonl()` skips broken lines, but writes a log message about them.
- Works with: `run_collect.py`, `fetch_cards.py`.

**`datatrust/logging_setup.py`** has `get_logger()`, which prints messages with a time and a level.

**`__init__.py` files** mark folders as Python packages. They contain only a comment.

### Collector

**[`hf_client.py`](datatrust/collector/hf_client.py)** is the careful messenger to Hugging Face.

- Class `HFClient`: `get()` retries busy or broken requests. `get_paged_json()` reads all pages.
  `get_text()` downloads a README.
- `backoff_seconds()` waits longer after each failure. `wait_seconds_for()` obeys the server's wait time.
- `HFClientError` is raised when all retries fail.
- Used by: both fetch files, `run_collect.py`, `refresh_names.py`, `evaluate.py`.

**[`fetch_datasets.py`](datatrust/collector/fetch_datasets.py)** downloads the list.

- `fetch_dataset_list()` collects records and skips repeated IDs.
- `to_record()` makes a flat record. `license_from_tags()` reads tags like `license:mit`.
- `now_utc_text()` returns the current time as text.

**[`fetch_cards.py`](datatrust/collector/fetch_cards.py)** downloads the READMEs.

- `fetch_card()` gets one card. `card_status()` turns 200/404/401 into `ok`/`missing`/`no_access`, else `error`.
- `load_saved_cards()` finds what is already saved. `is_stale()` checks if the dataset changed later.
- `fetch_all_cards()` runs the loop and can continue after a stop.

**[`run_collect.py`](datatrust/collector/run_collect.py)** is the command. `main()` gets the list first, then the
cards. Options: `--limit`, `--skip-cards`, `--fresh`.

### Pipelines

**[`spark_session.py`](datatrust/pipelines/spark_session.py)** has `create_spark()`. It starts Spark on one computer
with all CPU cores, 2 GB of driver memory, 8 partitions and UTC time. Used by every Spark job.

**[`raw_schemas.py`](datatrust/pipelines/raw_schemas.py)** holds `DATASETS_SCHEMA` and `CARDS_SCHEMA`, the exact column
types of the raw files.

**[`raw_cards.py`](datatrust/pipelines/raw_cards.py)** keeps one card per dataset.

- `keep_latest_cards()` picks the newest real answer. An `error` row never hides a good older row.
- `read_latest_cards()` reads the file and then does that.
- Used by: `clean_metadata.py`, `build_graph.py`, `duplicates.py`.

**[`inspect_raw.py`](datatrust/pipelines/inspect_raw.py)** only looks. It prints counts and changes nothing.

**[`normalize_license.py`](datatrust/pipelines/normalize_license.py)** gives license IDs a meaning.

- `load_license_table()` reads and checks the YAML. `category_for()` looks up one license.
- `pick_strictest_category()` picks the strictest if there are several.
- `normalize_license()` is the main function.

**[`license_from_text.py`](datatrust/pipelines/license_from_text.py)** finds a license written in README text.

- `normalize_text()` turns "CC BY-NC 4.0" into "cc by nc 4 0".
- `find_license_ids()` matches the longest names first. `find_signals()` finds phrases like "all rights reserved".
- `licenses_from_text()` decides. `choose_license_source()` says that tags always win.

**[`parse_cards.py`](datatrust/pipelines/parse_cards.py)** reads README sections.

- `split_front_matter()` separates the settings block at the top.
- `split_into_sections()` splits by headings and ignores code blocks.
- `has_real_content()` ignores filler such as "More Information Needed".
- `headings_are_unclear()` marks cards in other languages as "cannot judge".
- `parse_card()` is the main function.

**[`clean_rules.py`](datatrust/pipelines/clean_rules.py)** holds all cleaning logic for **one** dataset, in plain Python.

- `build_clean_fields()` combines the license, section and tag logic.
- `not_a_dataset_reasons()` returns `not_loadable`, `bulk_uploader`, both, or nothing.

**[`clean_metadata.py`](datatrust/pipelines/clean_metadata.py)** is the Spark job for **all** datasets.

- `join_cards()`, `add_clean_fields()`, `select_final_columns()` build the table.
- `find_bulk_uploaders()` finds owners with at least 10 repos and no README on any of them.
- `check_quality()` stops the job if the result is wrong.
- Output: 5,000 rows and 35 columns.

### Lineage

**[`make_label_sample.py`](datatrust/lineage/make_label_sample.py)** picks 100 datasets to label, 25 from each of 4 groups.
Key functions: `assign_stratum()`, `pick_sample()`, `write_labels()`. It refuses to overwrite existing labels.

**[`name_resolver.py`](datatrust/lineage/name_resolver.py)** turns an old or short name into the current ID.

- `looks_like_dataset_id()` blocks text that cannot be an ID.
- `NameResolver.resolve()` checks known IDs, then the saved answers, then Hugging Face.
- `NameResolver.save()` writes the saved answers to disk.

**[`phrase_links.py`](datatrust/lineage/phrase_links.py)** finds parents named in a sentence, like "translated version of SQuAD".

- `build_name_index()` makes a lookup of known names. `match_names()` reads names right after a "built from" phrase.
- `looks_like_name()` needs a capital letter or a digit. This stops matches with ordinary words.
- `find_phrase_mentions()` is the main function.

**[`extract_links.py`](datatrust/lineage/extract_links.py)** collects parent candidates from three signals.

- `parents_from_source_field()`, `parents_from_hf_links()`, `parents_from_phrases()`.
- `merge_candidates()` makes one entry per parent. `extract_links()` is the main function.

**[`edges.py`](datatrust/lineage/edges.py)** decides trust.

- `POLICIES` lists the 5 rules that were compared. `STRONG_POLICY` is the chosen one.
- `keep_candidate()` applies a rule. `edge_strength()` returns `strong` or `weak`.

**[`refresh_names.py`](datatrust/lineage/refresh_names.py)** is the network step. `main()` looks up new names and always saves,
even after an error. It returns 1 if some lookups failed.

**[`build_graph.py`](datatrust/lineage/build_graph.py)** is the Spark job that runs `extract_links()` on every dataset with a README.

- `prepare_extractor()`, `extract_edges()`, `add_collection_flag()`, `check_edges()`.

**[`evaluate.py`](datatrust/lineage/evaluate.py)** grades the detector against the labels.

- `load_gold()` reads the labels. `run_detector()` runs the real code. `score()` counts right and wrong answers.
- `normalize_gold()` updates renamed parents in the labels, so a rename is not counted as a mistake.

### Checks

**[`license_conflicts.py`](datatrust/checks/license_conflicts.py)** checks each edge with DuckDB.

- `load_conflict_rules()` stops on spelling mistakes in the rules. `check_edge()` judges one edge.
- `read_edges_with_licenses()` does the join. `write_results()` saves the answer.

**[`license_conflicts_spark.py`](datatrust/checks/license_conflicts_spark.py)** does the same check in Spark.

- `rules_to_dataframe()`, `join_licenses()`, `add_status()`.
- `compare_results()` proves that Spark and DuckDB agree. I compared the current files in both
  directions: 0 rows differ.

**[`card_text.py`](datatrust/checks/card_text.py)** is the plain Python version of card comparing.

- `clean_for_compare()`, `words_of()`, `shingles()`, `jaccard()`, `load_duplicate_rules()`.

**[`duplicates.py`](datatrust/checks/duplicates.py)** is the Spark job that finds similar cards.

- `add_words()`, `add_shingles()`, `remove_boilerplate()`, `find_pairs()`, `add_exact_jaccard()`.
- `exact_pairs()` and `measure_recall()` measure how many pairs the fast method missed.

### Review

**[`make_review_page.py`](datatrust/review/make_review_page.py)** builds a page where a person checks 30 lineage rows and 30 pairs of cards.

- `pick_lineage_rows()` takes rows evenly from the 4 label groups. `pick_pairs()` uses each dataset at most once.
- `build_review()` splits every item in two: what the person sees, and the hidden answer.
- `render_page()` puts the items into the page and escapes `<`, so a stranger's card cannot run code there.
- It refuses to replace a review that already exists.

**[`review_page.html`](datatrust/review/review_page.html)** is the page itself. It works offline, remembers answers in the browser, and
downloads them as a CSV file.

*Why blind?* If I saw the AI's answer first, I would tend to agree with it. Then the check would prove nothing.

*Why pairs below the limit too?* If every right answer were "same card", I could stop reading. The mix also tests the 0.8 limit
from both sides.

### Data and docs

| File | Purpose |
|---|---|
| `data/labels/lineage_gold.csv` | 100 datasets with their correct parents. **Labeled by an AI, not by a person.** |
| `data/labels/human_review_key.csv` | Hidden answers for the human review, saved before the review starts. |
| [`data/labels/LABELING_GUIDE.md`](data/labels/LABELING_GUIDE.md) | Rules for what counts as a parent. |
| `data/*/.gitkeep` | Empty files that keep the folders in Git. |
| [`docs/lineage_evaluation.md`](docs/lineage_evaluation.md) | Accuracy results and the reason for the chosen rule. |
| [`docs/code_audit.md`](docs/code_audit.md) | 12 problems found in the code and how they were fixed. |

### Tests

| Test file | Cases | Checks |
|---|---|---|
| `conftest.py` | – | Shared helpers: fake internet, no waiting, fake project folder |
| `fixtures/api_datasets_page.json` | – | A real 2-item API answer |
| `test_config.py` | 4 | `config.py` |
| `test_io_utils.py` | 9 | JSONL files, broken lines |
| `test_hf_client.py` | 14 | Retries, waiting, pages |
| `test_fetch_datasets.py` | 7 | Dataset list, repeated IDs |
| `test_fetch_cards.py` | 14 | Cards, continuing, changed cards |
| `test_run_collect.py` | 10 | The collect command |
| `test_normalize_license.py` | 12 | License categories |
| `test_license_from_text.py` | 20 | Licenses in text |
| `test_parse_cards.py` | 31 | README sections |
| `test_clean_rules.py` | 13 | One dataset's cleaning |
| `test_make_label_sample.py` | 9 | Sampling |
| `test_name_resolver.py` | 18 | Names and saved answers |
| `test_extract_links.py` | 17 | Parent candidates |
| `test_phrase_links.py` | 17 | Names in sentences |
| `test_edges.py` | 9 | Strong and weak |
| `test_refresh_names.py` | 4 | Failed lookups |
| `test_evaluate.py` | 14 | Grading maths |
| `test_license_conflicts.py` | 17 | License rules |
| `test_card_text.py` | 15 | Text comparing |
| `test_make_review_page.py` | 6 | Review sample, blind page |
| **Plain tests, total** | **260** | Run on Windows and Linux |
| `spark/test_clean_metadata_spark.py` | 7 | Cleaning job |
| `spark/test_raw_cards_spark.py` | 8 | Newest card row |
| `spark/test_build_graph_spark.py` | 6 | Lineage job |
| `spark/test_license_conflicts_spark.py` | 5 | Spark equals Python and DuckDB |
| `spark/test_duplicates_spark.py` | 6 | Spark words equal Python words, copies are found |
| `spark/test_jobs_end_to_end_spark.py` | 10 | Six jobs in order on 3 fake datasets |
| **Spark tests, total** | **42** | Need Java and PySpark |

**All tests: 302.**

> **Remember this:** `collector` downloads, `pipelines` cleans, `lineage` links, `checks` judges, `configs` holds the rules.

---

## 8. Key concepts

Each concept has three parts: **what** it is, **why** it is needed, and **where or how** it is used.

### Data collection concepts

**Rate limit**
- *What:* the maximum number of requests a server allows in a time window.
- *Why:* if you ignore it, the server refuses you with code 429.
- *How:* `wait_seconds_for()` in `hf_client.py` reads the wait time from the reply and waits exactly that long.

**Retry with exponential backoff**
- *What:* try again after a failure, and wait longer each time: 2, 4, 8, 16 seconds, never more than 60.
- *Why:* a struggling server needs time to recover.
- *How:* `backoff_seconds()` in `hf_client.py`. It retries 429, 500, 502, 503, 504 and network errors.
  It does **not** retry 404, because "not found" will not change.

**Pagination**
- *What:* a long list is split into pages.
- *How:* `get_paged_json()` follows the "next" link in the reply header.

**Resumable work**
- *What:* a stopped job can continue where it left off.
- *Why:* downloading 5,000 READMEs took about 14 minutes.
- *How:* each card is saved at once. The next run skips saved cards, but retries errors and changed cards.

**Append-only file**
- *What:* a file where you only add lines and never edit old ones.
- *Why:* simple and safe during a crash.
- *Cost:* one dataset can have several lines. So readers must pick the right line (`raw_cards.py`).

### Spark concepts

**DataFrame**
- *What:* a table with named columns that Spark can split over many workers.

**Lazy evaluation**
- *What:* Spark does not work when you describe a step. It works only when you ask for a result, for example with
  `count()` or `write`.
- *Why:* Spark can see the whole plan first and make it faster.

**Local mode, `local[*]`**
- *What:* Spark runs on one computer and uses all its CPU cores. Set in `spark_session.py`.

**Partition and shuffle**
- *What:* a partition is a chunk of data. A shuffle moves rows between chunks, for example for a join or a grouping.
- *Why it matters:* shuffles are slow. The default is 200 shuffle partitions. This project uses 8, because the data is small.

**Schema**
- *What:* the list of columns and their types.
- *Why:* letting Spark guess **crashed**. One card used `formats` and another used `Formats`. Spark saw the same column twice.
- *How:* the types are written by hand in `raw_schemas.py`. The card header is kept as one text column.

**UDF (user-defined function)**
- *What:* your own Python function that Spark runs for each row.
- *Why:* the cleaning rules are too complex for simple column operations.
- *Cost:* rows must travel between Java and Python, so it is slower. Spark also cannot optimize inside it.
- *Where:* `clean_metadata.py` and `build_graph.py`. The newer jobs (`duplicates.py`, `license_conflicts_spark.py`)
  avoid UDFs.

**Left join, inner join, left anti join**
- *Left join:* keep every left row, even with no match. Used so that no dataset is lost.
- *Inner join:* keep only matching rows.
- *Left anti join:* keep only rows **without** a match. Used to remove template text and to find missed pairs.

**Broadcast join**
- *What:* copy the small table to every worker, so the big table does not move.
- *Where:* `join_licenses()` and `add_status()` in `license_conflicts_spark.py`.

**Window function**
- *What:* looks at a row together with other rows in its group, without joining them into one row.
- *Why:* we need one *whole* card row per dataset: the best one.

```python
# datatrust/pipelines/raw_cards.py (shortened)
newest_first = Window.partitionBy("dataset_id").orderBy(
    (F.col("status") != "error").desc_nulls_last(),                # real answers first
    F.try_to_timestamp(F.col("fetched_at")).desc_nulls_last(),     # then the newest
    (F.col("status") == "ok").desc_nulls_last(),                   # same time: "ok" wins
)
```

**`explode`**
- *What:* turns one row that holds a list into one row per item. Used to get one row per edge.

**`cache()`**
- *What:* keeps a result in memory. Without it, the checks, the write and the summary would each repeat the slow work.

**`coalesce(1)`**
- *What:* writes one output file instead of many. Good for small tables. Bad for very large ones.

**ANSI mode**
- *What:* Spark 4 is strict by default. A bad date with `to_timestamp` stops the whole job.
- *How:* `raw_cards.py` uses `try_to_timestamp`, which returns an empty value instead.

### License concepts

**License categories**, from least to most strict (`CATEGORY_ORDER` in `normalize_license.py`):

| Category | Meaning | Example |
|---|---|---|
| `public_domain` | No conditions | `cc0-1.0` |
| `permissive` | Use for anything, give credit | `mit`, `apache-2.0`, `cc-by-4.0` |
| `restricted_use` | Some uses are banned | `openrail` |
| `share_alike` | Things you build must use the same license | `cc-by-sa-4.0`, `gpl-3.0` |
| `non_commercial` | No commercial use | `cc-by-nc-4.0` |
| `no_derivatives` | You may not share changed versions | `cc-by-nd-4.0` |
| `custom` | The owner wrote their own rules | `other` |
| `unclear` | Too vague | `unknown`, plain `cc` |
| `missing` | No license given | – |

**Strictest license wins**
- *What:* if a dataset lists several licenses, use the strictest category.
- *Why:* we cannot tell "choose one" from "each part has its own". So we take the careful option.
- *Cost:* sometimes too strict, for example for `speechbrain/LoquaciousSet`.

**License conflict**
- *What:* the child allows something that the parent forbids.
- *How:* `license_rules.yaml` lists the conflicting pairs. For example, a `share_alike` parent needs a `share_alike` child.

**The four statuses:** `conflict`, `ok`, `parent_unknown`, `child_unknown`.

### Lineage concepts

**Graph, node, edge**
- *What:* a graph is a set of things (nodes) and links between them (edges). Here a node is a dataset and an edge means
  "child was built from parent".
- *How it is stored:* as a simple table with one row per edge. This is called an **edge list**.

**The three signals**

| Signal | Example | Trust |
|---|---|---|
| Header field `source_datasets` | `extended\|squad` | High, but few authors fill it in |
| Link to an HF dataset | `huggingface.co/datasets/bigcode/the-stack` | Good only with a cue word on the same line |
| Name in a sentence | "a translated version of SQuAD" | Low |

**Cue**
- *What:* a word that suggests "built from", like "based on", "subset" or "filtered".
- *Why:* many links only mean "see also".

**Strong and weak edges**
- *Strong:* the header field names the parent, **or** a link has a cue word on its own line.
- *Weak:* everything else.
- *Why:* only strong edges should cause warnings. A wrong warning would accuse someone unfairly.

**Name resolution**
- *What:* turning `squad` into its current ID `rajpurkar/squad`.
- *How:* known IDs first, then the saved answers, then Hugging Face, which redirects old names.

**Heuristic**
- *What:* a practical rule that is usually right, but not always. `likely_not_a_dataset` is one.

### Near-duplicate concepts

**Important:** this compares **README text**, not the data files.

**Shingle**
- *What:* a group of 5 words in a row.
- *Why:* two texts can share many single words by chance. Sharing many 5-word groups means copied sentences.

**Jaccard similarity**
- *What:* shared shingles divided by all different shingles of both texts. 0 means nothing shared. 1 means the same.
- *Example:* A has 4 shingles, B has 4, and 3 are shared. All different ones: 5. So 3 ÷ 5 = 0.6.
- *Limits here:* 0.5 or more is saved. **0.8 or more is called a near-duplicate.**

**Boilerplate**
- *What:* template text that many cards share, such as "from datasets import load dataset".
- *How:* a shingle in more than 2% of the cards is ignored. The documented run ignored 286 of them.

**Why not compare every pair?**
- 2,564 cards make about 3.3 million pairs. 100,000 cards would make about 5 billion pairs.

**MinHash LSH**
- *What:* a fast way to find pairs that are *probably* similar.
- *How, step by step:*
  1. **Hashing** turns text into a number. `HashingTF` turns each shingle into one of 16.7 million slots.
  2. **MinHash** gives each card a short fingerprint. The chance that two cards share one fingerprint equals their
     Jaccard similarity.
  3. **LSH** (locality-sensitive hashing) puts cards with the same fingerprint in the same bucket.
  4. Only cards that share a bucket are compared.
  5. The project makes 10 fingerprints per card. More tries mean fewer missed pairs.
  6. Finally the code computes the **exact** Jaccard on the real shingles. So the final number is not a guess.
- *Analogy:* to find people with the same surname in a crowd, first send them to rooms by first letter. Then compare only inside each room.
- *The maths:* the chance to catch a pair with similarity *s* is `1 − (1 − s)^10`. For *s* = 0.5 that is 99.9%.
  The measured result was 687 of 688 pairs, which is also 99.9%.

### Measuring concepts

**Gold labels**
- *What:* an answer sheet used to grade the program. Here: 100 datasets and 92 parent links.
- *Warning:* the labels were made by **Claude, an AI assistant**. No person has checked them yet.

**Precision and recall**
- *Precision:* when the program says "parent", how often is it right?
- *Recall:* of all real parents, how many did it find?
- *F1:* one number that balances both.

For the chosen rule: 47 right, 15 wrong, 45 missed.

```
precision = 47 / (47 + 15) = 0.76
recall    = 47 / (47 + 45) = 0.51
```

**Stratified sample**
- *What:* take a fixed number from each group, here 25 from each of 4 groups.
- *Why:* a purely random sample would contain mostly easy cases with no parent.
- *Cost:* the sample does not have the same mix as the real data.

**Data leakage**
- *What:* using the test answers to improve the program. Then the score looks better than it really is.
- *How it was avoided:* the 5 rules were written before the results were seen. Ideas found later wait for new labels.

### Engineering concepts

**CI (continuous integration)**
- *What:* a computer at GitHub runs all checks on every push. Defined in `ci.yml`.

**Code coverage**
- *What:* the share of code lines that tests run. Here it is 98%, and CI fails below 90%.
- *Limit:* it shows that a line *ran*, not that its answer was right.

**Docker image and container**
- *What:* an image is a packed Linux box. A container is a running copy of it.

**Dependency injection**
- *What:* give a function the tool it needs, instead of letting it create the tool.
- *Why:* tests can pass a fake tool. `HFClient(session=...)` accepts a fake internet. `extract_links(resolve=...)` accepts a small dictionary.

**Parameterized query**
- *What:* pass values separately from the SQL text.
- *Why:* a quote mark in a folder name cannot break the query. It is also the standard defence against SQL injection.

**Fail fast**
- *What:* stop at once with a clear message when something is wrong.
- *Where:* `check_quality()`, `check_edges()`, `check_results()`, `check_pairs()`, and the rule file checks.

**Idempotent job**
- *What:* running it twice with the same input gives the same result. The Spark jobs overwrite their output, so a repeat is safe.

> **Remember this:** precision before recall, exact check after the fast search, and "unknown" is never "ok".

---

## 9. Project journey

Git words used here: a **commit** is a saved snapshot of the code. A **branch** is a separate line of work. A **pull request
(PR)** asks to merge a branch into `main`. A **tag** is a permanent name for one commit, like `v0.1.0`.

### Timeline

| Date (2026) | What happened |
|---|---|
| Oct 18 | Plan, Git setup, collector. Downloaded 5,000 datasets and cards with 0 errors. PR #1 merged. |
| Oct 24 | Spark in Docker. First look at the raw data. |
| Nov 2 | License categories and README section parser. |
| Nov 23 | Licenses from text, Spark cleaning job, "not a dataset" flag. PR #2 merged. Tag **v0.1.0**. |
| Nov 25–26 | Label sample, labeling guide, 100 AI-made labels. Name resolver and link extractor. |
| Nov 27 | Phrase signal, accuracy report, Spark lineage graph, license conflicts with DuckDB. |
| Nov 28 | The same license check in Spark. Plain Python version of card comparing. |
| Dec 5 | Spark near-duplicate job. CI on GitHub. Full code audit with 12 findings. PR #3 merged. |
| Dec 10 | Last audit fixes. Coverage from 72% to 98%. PR #4 merged. |

(Commit dates and pull request times can differ by a day, because GitHub shows UTC time.)

### Major decisions

| Decision | Reason | Cost |
|---|---|---|
| Spark, but not Hadoop | One computer and little data. Spark reads files directly. | Spark is still heavy for this size |
| Save raw data first, clean later | Downloading is slow. Cleaning is repeated often. | More files |
| Tags win over README text for licenses | Hugging Face checks tags against a fixed list. | A README that disagrees is not noticed |
| Make labels before the detector | Labels should not copy the detector's mistakes. | Slower start |
| Precision over recall | A wrong parent is a false accusation. | About half of the parents are missed |
| License check in DuckDB **and** Spark | DuckDB fits the size. Spark was for practice. Comparing them finds bugs. | Two versions to maintain |
| Compare cards, not data files | Only the cards were downloaded. | A copied card does not prove copied data |

### Challenges and fixes

**1. Spark crashed when guessing column types.** Two cards used `formats` and `Formats`.
Fix: hand-written schemas.

**2. A real answer was called empty.** The first rule needed 20 characters, so a License section saying "MIT" was
"empty". A test caught it. Fix: only 3 letters or digits are needed.

**3. Template text counted as content.** `[More Information Needed](link)` counted, because of the letters in the link.
Fix: remove comments and link addresses before checking.

**4. The first plan for junk detection did not work.** "No README and no description" just meant "no README". Some real
datasets have no README. Fix: also require that HF cannot load it, **or** that the owner is a bulk uploader.

**5. Ordinary words matched dataset names.** "Collected from **multiple** sources" matched `nuprl/MultiPL-E`.
Fix: a name must contain a capital letter or a digit.

**6. The Git tag went on the wrong commit.** The pull request was not merged yet. Fix: delete the new tag, merge, and tag
again. Lesson: tag only after the merge has arrived on your computer.

**7. Spark and Python disagreed on 324 cards.** Java and Python define a "word character" differently for some symbols and
emoji. Fix: write the Java pattern as `[\p{L}\p{N}]+`. After that, 0 cards differed.

**8. The audit (12 findings).** The most important ones:

| ID | Problem | Fix |
|---|---|---|
| **H1** | A cue from a *sentence* made an uncued *link* look strong. 13 edges were wrongly strong. | Keep a separate flag, `link_has_cue` |
| **H2** | A retried card gave two rows, and the cleaning job would stop. | Window function keeps the best row |
| **M1** | One failed name lookup lost all answers from that run. | Catch the error per name, and always save |
| **M2** | Saved READMEs were never updated. | Download again if the dataset changed |
| **M3** | Non-English READMEs looked undocumented. | Keep all letters, add `sections_unclear` |
| **M4** | Important code had no tests. | End-to-end tests, coverage limit in CI |

**A good interview story is H1.** The accuracy test ran *without* the phrase signal, but the real job ran *with* it. So the
real job used a rule that nobody had measured. After the fix, exactly 13 edges moved from strong to weak, and strong
conflicts went from 13 to 12.

### How the work was done

I wrote the code with help from Claude, an AI assistant. I also made the decisions and the commits.
The 100 lineage labels are different: Claude made those, and no person has checked them yet.

> **Remember this:** the best stories are H1 (an unmeasured rule), the 324 cards, and precision over recall.

---

## 10. Current status

### What works

| Part | Result on real data |
|---|---|
| Collector | 5,000 datasets: 3,047 cards found, 1,953 missing, 0 errors |
| Clean table | 5,000 rows, 35 columns, 2.3 MB |
| Lineage graph | 2,304 edges: **641 strong**, 1,663 weak. 767 child datasets. |
| Lineage accuracy | Precision 0.76, recall 0.51 (against AI-made labels) |
| License check | 641 strong edges: **12 conflicts**, 186 ok, 397 parent unknown, 46 child unknown |
| Near-duplicates | 687 similar pairs, **272 near-duplicates** (149 by different authors) |
| Tests | 302 pass. 98% coverage. |

I recounted these from the saved files, and re-ran the evaluation and the 254 plain tests while writing this guide.
The Spark jobs were not run again. Their tests passed in the last CI run on `main` (2026-12-10).

### What is incomplete

- **Trust score:** not built. The planned points are: license clarity 25, license safety 25, documentation 20,
  maintenance 15, originality 15.
- **API, website, badge, deployment:** not built.
- **Health checks:** not built. The input columns already exist.
- **Which copy is the original?** Not decided by the code yet.
- **Human check of the labels:** the review page is ready, the review is not done.
- **One command to run everything, and a scheduled refresh:** not built.
- **Version tag:** only `v0.1.0` exists. The lineage work is merged, but `v0.2.0` is not tagged.

### Known limitations

1. **The labels are AI-made.** 33 of the 100 rows are marked "unsure".
2. **Recall is about half.** 8 of the 92 labeled parents were deleted from HF, so even a perfect program could reach only 0.91.
3. **397 of 641 strong edges cannot be judged.** The parent is outside the 5,000, or its license is unknown.
4. **License rules are simplified.** They use categories, not exact legal terms.
5. **Strictest-license rule** can create false warnings.
6. **Near-duplicates mean similar READMEs**, not similar data.
7. **Section keywords are English.** 30 cards are marked `sections_unclear`.
8. **The data is one snapshot** from 2026-10-18.
9. **Only the top 5,000** datasets are included.

### Things I noticed in the code while writing

These are not in the project docs. They are good to know, because a strong interviewer might find them.

1. **The shown evidence may not show the cue.** `merge_candidates()` keeps the *first* mention and cuts it at 200
   characters. For 157 of the 568 strong edges that come from links, the saved text has no cue word. The edge can still be correct,
   but the reader cannot see why it is strong.
2. **Wikipedia is treated in two ways.** In the header field and in phrases, Wikipedia is skipped as a raw source. In links it
   is not. So 4 strong edges point to Wikipedia datasets, and 2 of the 12 conflicts come from them.
3. **At least one conflict looks wrong.** `verstar/MRSAudio` links to a "refreshed version" of *itself* at `MRSAudio/MRSAudio`.
   That is a newer copy, not a parent.
4. **A slow pattern.** The pattern that removes HTML comments gets much slower on a card with thousands of unclosed `<!--`.
   In my test, 16,000 characters took 1.3 seconds, and doubling the size took over 3 times longer. A harmful card of
   200,000 characters could block a job for minutes (my estimate from this test, not measured).
5. **Unused fields.** `license_from_card`, `private`, `disabled` and `truncated` are collected, but do not reach the clean table.

### Next steps

1. A person checks 30 lineage rows and 30 pairs of cards. The page for it is built.
2. Decide which copy is the original.
3. Add health checks. Then tag `v0.2.0`.
4. Trust score, API, website, deployment, launch.

> **Remember this:** the pipeline and checks work; the score and everything the user sees are still planned.

---

## 11. Interview questions

These are suggested answers. The facts come from the project. Opinions, such as in questions 40 to 43, are proposals: change them
until they are true for you.

Each answer is short on purpose. Learn the idea, not the exact words. **"Follow-up"** marks the harder next question.

### Basics

**1. What does your project do?**
It checks Hugging Face datasets for hidden risks. It collects metadata and READMEs, cleans them, finds which dataset was
built from which, and flags license conflicts and copied cards.

**2. Who would use it?**
Engineers who choose training data, and companies that need a first check before legal review.

**3. What is finished and what is not?**
Collection, cleaning, lineage, license checks and near-duplicate detection work. The trust score, API and website are planned.

**4. What is lineage?**
The family tree of datasets: which one was built from which. I store it as a table with one row per child–parent link.

**5. What was your most interesting finding?**
34% of the top 5,000 "datasets" are probably not real datasets, but file storage or model files. They get 23.5% of the downloads.
So "most downloaded" does not mean "trustworthy".

*Follow-up: how do you know they are not datasets?*
I do not know for sure. It is a heuristic. The repo has no README, **and** either HF cannot load it as a dataset or its owner has at
least 10 repos with no README at all. That is why the column is called `likely_not_a_dataset` and saves the reasons.

### Design decisions and trade-offs

**6. Your data is only about 54 MB. Why Spark?**
Honestly, DuckDB or pandas could clean 5,000 rows. I used Spark for two reasons: learning Spark was a goal, and comparing all pairs
grows very fast, which is where Spark helps. For the small license join I used DuckDB first, because it fits the size.

*Follow-up: so is Spark over-engineering?*
For today's size, yes, for the cleaning step. I would defend it for the near-duplicate job at 100,000 cards, which means 5 billion pairs.
In a job with a deadline and this data size, I would start with DuckDB.

**7. Why did you write the license check twice?**
DuckDB was the practical choice. The Spark version was for practice. Comparing them row by row is also a strong test: two engines, one answer.

*Follow-up: would you keep both in production?*
No. Two versions cost double maintenance. I would keep one and keep the comparison only as a test.

**8. Why do stages talk through files?**
Each stage can be repeated and tested alone. If the lineage job fails, I do not download again. The cost is that I must run the jobs in
order, and there is no orchestrator yet. An orchestrator is a tool that runs jobs in the right order.

**9. Why JSONL for raw data and Parquet for clean data?**
JSONL lets me add one record at a time, so it is safe during a crash. Parquet has types, is compressed, and reads only the needed columns.

**10. Why are rules in YAML files?**
So rules can be read and changed without changing code. The license files and the duplicate settings are checked when loaded,
so a typo there stops the job instead of silently never matching.

*Follow-up: are all of the rule files checked?*
No. `lineage_rules.yaml` and `card_sections.yaml` are only loaded, not validated. That is a fair improvement.

**11. Why did you choose precision over recall?**
A strong edge can lead to a warning like "this dataset may break its parent's license". A wrong parent is a false accusation.
So I accept that I miss about half of the parents.

*Follow-up: 0.76 precision means 1 in 4 is wrong. Is that good enough to accuse someone?*
No, not for a public accusation. It is good enough to say "please check this", with the evidence shown. Before launch, I would have
a person review the 12 conflicts and improve the rules with new labels.

**12. Why not use a language model to find parents?**
Rules are free, repeatable and explainable. I evaluated the idea: a model could help with parents named without a link. The plan is to try it only
as an experiment, let it choose only from real dataset IDs, and keep it only if it beats the rules on the labels.

**13. Why does the strictest license win?**
If a dataset lists two licenses, I cannot tell if the user may choose, or if different parts have different rules. The strictest one is the safe guess.
It can be too strict, and `LoquaciousSet` is an example.

### Algorithms and Spark

**14. Explain MinHash LSH simply.**
Each card gets 10 short fingerprints. Similar cards often share a fingerprint. I compare only cards that share one. Then I compute the exact
similarity for those pairs.

*Follow-up: what does it miss?*
A pair with similarity *s* is missed with probability `(1 − s)^10`. At 0.5 that is about 0.1%. I also computed the exact answer: LSH found 687
of 688 pairs. The missed pair had similarity 0.53. True near-duplicates at 0.8 are almost never missed.

*Follow-up: more hash tables?*
Fewer missed pairs, but more work and more false candidates to check.

**15. Why shingles of 5 words?**
Shorter groups match by chance. Longer groups break when one word changes. Five words usually means a copied sentence.

**16. Why is the near-duplicate limit 0.8?**
The limit was set after looking at real pairs. Between 0.5 and 0.8, many were only the same template or the same family, like ImageNet and ImageNet-Sketch.
Above 0.8, most were real copies.

*Follow-up: how do you know 0.8 is right?*
There is no measured precision for it. It comes from looking at examples. The plan is to review 30 pairs by hand.

**17. What is a UDF, and why avoid it?**
It is my own Python function inside Spark. Data must move between Java and Python, and Spark cannot optimize it. I use it for complex cleaning rules,
but the newer jobs use built-in functions.

**18. How did you handle repeated rows per dataset?**
With a window function. I group by dataset, put real answers before errors, sort by newest, and keep row number 1.

*Follow-up: why not `groupBy` with `max`?*
`max` gives me the newest time, but I need the whole row that belongs to it. I would then need a second join, and ties would create two rows.

**19. What is a broadcast join, and when is it dangerous?**
The small table is copied to every worker, so the big table does not move. It is dangerous when the "small" table is large, because it can fill the memory.
Here the clean table has only 5,000 rows.

**20. Why did you write the schema by hand?**
Guessing crashed on `formats` and `Formats`. A fixed schema is also faster and does not change when new data arrives.

### Scaling

**21. What breaks first with 500,000 datasets?**
The download. Cards are fetched one after another. 5,000 took about 14 minutes, so 500,000 would take about 23 hours at the same speed.
I would download several at once, with one shared limit, and split the output into many files.

*Follow-up: what else breaks?*
- `load_saved_cards()` reads the whole card file into memory.
- `prepare_extractor()` collects all IDs on one machine.
- `coalesce(1)` writes everything through one task.
- The Python UDFs become slow.
- The `--check-recall` join grows very fast. I would run it only on a sample.

**22. How would you move this to a cluster?**
Put the files in object storage such as S3, remove `local[*]`, tune the partitions, remove `coalesce(1)`, and use a pandas UDF or built-in functions
where possible. The logic can stay, because the rules are plain Python.

**23. How would you process only new data?**
The collector already downloads only new or changed cards. The Spark jobs still process everything each time. I would add a date partition and
update only the changed datasets. The near-duplicate job must compare new cards with all old ones, so I would save the fingerprints.

**24. How would you serve results to many users?**
The results are small and change rarely. The plan is one ready-made JSON file per dataset on a static host, plus a small API for search.

### Security

**25. How do you protect secrets?**
The Hugging Face token is only in `.env`, which Git and the Docker build ignore. Only `.env.example` without values is in Git. The code does not log the token.

*Follow-up: is the token inside the container?*
Yes, as an environment variable at run time, even though the Spark jobs work offline. A stricter setup would give it only to the network steps.
The token is also read-only, which limits the damage.

**26. The READMEs are written by strangers. What are the risks?**
- The code treats them only as text and never runs them.
- YAML files are read with `safe_load`, and card headers with `json.loads`.
- Card length is limited to 200,000 characters.
- Future website: the evidence text must be escaped, or it could run scripts in a browser.

*Follow-up: can a harmful README still hurt you?*
Yes. Thousands of unclosed `<!--` make one pattern very slow. I would replace it with a simple scan or a time limit.
A person can also write false "built from" text to create a false link.

**27. Do you protect against SQL injection?**
File paths go into DuckDB as parameters, not as pasted text. The tests use a folder named `o'neil` to prove it.

**28. What about CI security?**
The workflow can only read the repository. Library versions are fixed. A next step would be to fix the actions by commit hash and add automatic
vulnerability alerts.

### Testing

**29. How do you test code that needs the internet?**
With fakes. `FakeSession` returns prepared answers, and `no_sleep` removes the waiting. So the tests are fast and never call Hugging Face.

**30. How do you test the Spark jobs?**
On small hand-made tables. One end-to-end test runs six jobs in order on three datasets and checks that the results fit together. These tests need Java,
so they run in Docker and CI and skip on Windows.

*Follow-up: skipped tests can hide problems. How do you prevent that?*
CI first imports PySpark. If the installation is broken, that step fails. So the tests cannot all skip and still look green.

**31. You have 98% coverage. Does that mean the code is correct?**
No. It means the lines were run. Bug H1 is a good example: a test existed, but it had the wrong expectation. That is why I also compare two engines,
check real data, and measure accuracy.

**32. How do you know a new test is useful?**
For several fixes, I ran the new test on the old code and confirmed that it failed. For example, the old cleaning job failed with "Expected 13 rows but got 14".

**33. How good is the lineage detector?**
Precision is 0.76 and recall is 0.51, on 100 datasets, against labels made by an AI.

*Follow-up: an AI helped write the detector and also made the labels. Is that a fair test?*
Not fully. The labels were made before the detector, but they are not independent. I always say "against AI-made labels". The next step is a blind check by a person.

*Follow-up: how sure are you about 0.76?*
It is 47 of 62, so it is a small sample. A rough 95% range is 0.64 to 0.85. The sample also has 25 rows per group, not the real mix.

### Failure cases

**34. What happens if the network fails in the middle?**
Each request is tried up to 5 times with longer waits. If one card still fails, it is saved as `error` and the job continues. The next run tries it again.

**35. What if the computer crashes while writing?**
Cards are saved one by one, so at most one is lost. A half-written line is skipped with a log message, and the next record starts on a new line.

*Follow-up: is every write safe?*
No. `write_jsonl()` and the name cache overwrite the file directly. A crash at that moment could damage the file. A safer way is to write a
temporary file and then rename it.

**36. What if a README is deleted, or a new download fails?**
A 404 is a real answer, so the dataset becomes "missing". An error means "we do not know", so it never replaces an older good answer.

**37. What if bad data reaches the clean table?**
The job checks the row count, repeated IDs and empty IDs **before** writing. If a check fails, the job stops and the old table stays.

**38. When does your lineage give a wrong answer?**
Mostly when a line has a cue word but the link goes to a child or a sibling dataset. That was 8 of the 15 errors.
It misses parents in tables, or when the cue is on the line before the link.

**39. Can the license check be wrong even if the parent is right?**
Yes. It uses categories, not legal text. Examples: a dataset with several licenses, two different share-alike licenses, or special permission from the owner.

### Improvements and honesty

**40. What would you improve first?**
Trust in the results. First, a person checks a sample of labels and all 12 conflicts. Second, get the licenses of parents outside the 5,000, because
397 strong edges cannot be judged. Third, show the line with the cue as evidence. Then build the score.

*Follow-up: how hard is the second one?*
Quite easy. `refresh_names` already asks the API about many of those datasets, but keeps only the ID. I could
save the license from the same answer. I would have to ask once more for the names that are already saved.

**41. What would you do differently if you started again?**
I would add CI and the end-to-end test in the first week, not after the main features. I would also plan the human labels early. And I would show one small
result to users sooner, even without a full website.

**42. What was the hardest bug?**
H1. A cue word from a sentence made a link look strong. The accuracy test ran without sentences, so it could not see the problem. I learned to measure exactly
the same setup that runs in production.

**43. Did you use AI to build this?**
Yes. I wrote the code with help from Claude, an AI assistant. I chose the goals and the trade-offs, and I made the commits.
Claude also made the 100 lineage labels, so I always report accuracy as "against AI-made labels".

*Follow-up: which parts did Claude help with?*
Prepare one true example of a part you wrote and one part where Claude helped. Be ready to explain or change any function live.

**44. Is this legal advice?**
No. The tool gives simplified, automatic hints. Both license jobs print that sentence. A person must read the real license.

**45. Why should a company trust the result?**
It should not trust it blindly. It can check it: every warning has a parent, a reason and a piece of evidence. Unknown cases are marked as unknown.

> **Remember this:** give the answer, name the trade-off, then say what you would improve.

---

## 12. Quick revision sheet

**One sentence:** DataTrust checks Hugging Face datasets for unclear licenses, hidden parents and copied cards.

**Flow:** collect → clean → resolve names → link → check licenses → check copies → *(planned: score → API → website)*

**Files to name**

| Topic | File | Function |
|---|---|---|
| Retries | `hf_client.py` | `HFClient.get()` |
| Download and continue | `fetch_cards.py` | `fetch_all_cards()` |
| One dataset's rules | `clean_rules.py` | `build_clean_fields()` |
| Spark cleaning | `clean_metadata.py` | `check_quality()` |
| Newest card row | `raw_cards.py` | `keep_latest_cards()` |
| Parents | `extract_links.py` | `extract_links()` |
| Strong or weak | `edges.py` | `edge_strength()` |
| License judge | `license_conflicts.py` | `check_edge()` |
| Copies | `duplicates.py` | `find_pairs()` |
| Accuracy | `evaluate.py` | `score()` |

**Numbers to know**

| What | Number |
|---|---|
| Datasets / with README | 5,000 / 3,041 |
| No license anywhere | 50% |
| Probably not datasets | 34%, with 23.5% of downloads |
| Edges: all / strong / weak | 2,304 / 641 / 1,663 |
| Precision / recall | 0.76 / 0.51 (AI-made labels) |
| Strong conflicts / cannot judge the parent | 12 / 397 |
| Near-duplicate pairs / LSH recall | 272 / 0.999 |
| Tests / coverage | 302 / 98% |

(3,047 cards were downloaded. 6 of them were empty, so 3,041 count as having a README.)

**Decisions in one line each**

- **Spark:** for pair comparing and learning. **DuckDB:** for small joins. **No Hadoop:** one computer.
- **Precision over recall:** a wrong parent is a false accusation.
- **Strong edge:** header field, or a link with a cue on its own line.
- **Unknown is never OK.** Tags beat text. The strictest license wins.
- **Rules live in YAML. Logic lives in plain Python. Spark only runs it.**

**Three stories**

1. **H1:** the measured rule was not the rule that ran. 13 edges fixed.
2. **324 cards:** Java and Python disagreed about letters. Comparing two engines found it.
3. **H2:** an append-only file gave repeated rows. A window function fixed it.

**Weak points to admit first**

- Labels are AI-made. Recall is about half.
- Copies are found by README text, not by data.
- No score, API or website yet. Jobs are run by hand.

**The worked example:** `allenai/tulu-3-sft-mixture` (ODC-BY) was built from `HuggingFaceH4/no_robots` (non-commercial) → **conflict**.

> **Remember this:** collect, clean, link, check. Show the evidence. Be honest about what is unknown.
