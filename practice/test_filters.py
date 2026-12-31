from pyspark.sql import functions as F
from pyspark.sql import SparkSession

from filters import keep_popular, keep_no_license

spark = SparkSession.builder.master("local[*]").appName("tests").getOrCreate()

def test_keep_popular():
    rows = [
        ("big", 900),
        ("exact", 100),
        ("small", 99),
        ]

    datasets = spark.createDataFrame(rows, ["name", "downloads"])

    result = keep_popular(datasets, 100)
    names = [row["name"] for row in result.collect()]
    assert sorted(names) == ["big", "exact"]     

def test_keep_no_license():
    rows = [
        ("large", 100, "mit"),
        ("medium", 200, None),
        ("small", 300, "cc-by-40"),
    ]    

    datasets = spark.createDataFrame(rows, ["name", "downloads", "license"])

    result = keep_no_license(datasets)
    names = [row["name"] for row in result.collect()]
    assert sorted(names) == ["medium"] 
