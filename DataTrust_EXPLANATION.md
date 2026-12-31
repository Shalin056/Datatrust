# DataTrust: My Study Guide

I am rebuilding this project from scratch, with help from Claude, so that I understand every line. This guide grows by
one section per stage. It only describes what exists today; anything else is marked as planned.

The first, larger version is saved under the git tag `old-version`.

## The project in 30 seconds

Many people train AI models on Hugging Face datasets, but nobody checks whether the license on a dataset is right. A
dataset can say "free to use" while being built from one that forbids commercial use. DataTrust collects information
about datasets and uses Spark to look for these risks.

## Where I am

- **Done:** stage 0 (setup, first Spark program, first tests)
- **Next:** stage 1 (collect data from Hugging Face)
- **Planned:** explore, clean, find parents, license conflicts, near-duplicates, health and score, API

---

## Stage 0: Setup and first Spark program

### The files

| File | What it does |
|---|---|
| `requirements.txt` | Lists the Python libraries, with exact versions |
| `Dockerfile` | Recipe for a small Linux computer with Python, Java and our libraries |
| `docker-compose.yml` | Says how to start that computer and shares the project folder with it |
| `practice/first-spark.py` | Makes a small table, filters it and prints it |
| `practice/filters.py` | Two filter functions: `keep_popular` and `keep_no_license` |
| `practice/test_filters.py` | Tests for both functions |

### Commands

| Command | When to use it |
|---|---|
| `docker compose build` | The first time, and after changing `Dockerfile` or `requirements.txt` |
| `docker compose run --rm spark python practice/first-spark.py` | To run the program |
| `docker compose run --rm spark pytest practice` | To run the tests, before every commit |

### Ideas to remember

**Docker**
- **Image:** the finished recipe, with Linux, Java and the libraries inside.
- **Container:** a running copy of the image. `--rm` deletes it when the command ends.
- **Volume:** shares my project folder with the container as `/app`. That is why code changes need no new build.
- Spark needs Java because Spark runs on Java. PySpark lets me control it from Python.

**Spark**
- **SparkSession:** how my Python code talks to Spark.
- **DataFrame:** a table with named columns. It never changes; `filter` returns a new one.
- **`local[*]`:** run on this computer, using all CPU cores.
- **Transformation:** adds a step to the plan, such as `filter`. No rows are processed yet.
- **Action:** runs the plan, such as `show`, `count` or `collect`.
- **Lazy execution:** Spark waits for an action. This lets it see the whole plan and find a faster way to run it.
- **Driver:** the process that runs my Python program. `collect()` copies every row into the driver's memory.

**Testing**
- pytest runs functions whose names start with `test_`, in files whose names start with `test_`.
- `assert` means "this must be true, or the test fails".
- Test the edges: 100 and 99 catch the mistake of writing `>` instead of `>=`.
- Spark does not promise a row order, so sort the results before comparing them.

### Mistakes I made and what they taught me

| Mistake | Lesson |
|---|---|
| Ran `first-spark.py` when the file was `first_spark.py` | File names must match exactly. Use underscores, because Python cannot import a name with a hyphen. |
| Left `>` in place of `>=` | The test failed with `['big'] == ['big', 'exact']`: left is what I got, right is what I expected. |

### Interview questions

**Why use Spark?**
Spark splits data into pieces and works on them at the same time, on many cores or many computers. My data is small enough
for simpler tools. I use Spark to learn it, and because the same code can run on a cluster.

**What is lazy execution?**
Spark does not process rows when I write `filter`. It saves the step in a plan and runs the plan when I call an action
such as `show()`.

**Why is `collect()` risky on a big table?**
It copies all rows from Spark into the memory of one Python program. If they do not fit, the program can crash. Use
`show()` or `limit()` to look at a few rows.

**Why test with a tiny made-up table?**
I know the correct answer in advance, I can include tricky cases on purpose, and the test does not depend on real data
that changes.

**Why use Docker?**
Everyone gets the same Linux, Java, Python and Spark versions, so the project runs the same way on any computer.
