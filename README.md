# DataTrust

DataTrust checks Hugging Face datasets for licensing and origin risks, using Apache Spark.

> **Status:** This branch is a simpler rebuild of the project, in progress. The earlier, complete pipeline is available
> under the [`old-version`](https://github.com/Shalin056/Datatrust/tree/old-version) tag.

## Problem

Datasets on Hugging Face are widely used to train AI models, but their licenses and origins are not verified. A dataset
can carry a permissive license while being built from a dataset that forbids commercial use.

DataTrust will answer four questions about a dataset:

1. Is the license stated, and what does it allow?
2. Was it built from another dataset with a stricter license?
3. Is its documentation nearly identical to that of another dataset?
4. Is it maintained and documented?

## Progress

| Stage | Contents | Status |
|---|---|---|
| 0 | Docker setup, first Spark program and tests | Done |
| 1 | Collect dataset information from Hugging Face | Next |
| 2 | Explore the raw data with Spark | Planned |
| 3 | Clean the data into one table | Planned |
| 4 | Find parent datasets and measure accuracy | Planned |
| 5 | Find license conflicts | Planned |
| 6 | Find near-duplicate documentation | Planned |
| 7 | Health checks and trust score | Planned |
| 8 | API and web page | Planned |

## Getting started

**Requirements:** Git and Docker Desktop. Python, Java and Spark are installed inside the Docker image.

```bash
git clone --branch rebuild https://github.com/Shalin056/Datatrust.git
cd Datatrust
docker compose build
```

Run the example Spark program:

```bash
docker compose run --rm spark python practice/first-spark.py
```

Run the tests:

```bash
docker compose run --rm spark pytest practice
```

## Project structure

```
practice/            Small Spark examples and their tests
data/                Raw, clean and output data (not committed) and evaluation labels
Dockerfile           Linux image with Python, Java and Spark
docker-compose.yml   How to run the image
requirements.txt     Python libraries
```

## Technology

Python 3.12, PySpark 4.1, pytest and Docker.

## Disclaimer

Results are automatic, simplified readings of public information. They are not legal advice.

## License

Released under the [MIT License](LICENSE).
