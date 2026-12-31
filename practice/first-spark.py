from pyspark.sql import SparkSession
from pyspark.sql import functions as F

# start spark on this computer using all cpu cores
spark = SparkSession.builder.master("local[*]").appName("first_spark").getOrCreate()
spark.sparkContext.setLogLevel("ERROR")

# A tiny table: name, license, downloads
rows = [
    ("squad", "cc-by-4.0", 900),
    ("my-photos", None, 50),
    ("imdb", None, 700),
    ("tiny-test", "mit", 5),
]
datasets = spark.createDataFrame(rows, ["name", "license", "downloads"])
datasets.printSchema()
datasets.show()

# keep only datatsets with 100 or more downloads
popular = datasets.filter(F.col("downloads") >= 100)
popular.show()

print("Popular datasets: ", popular.count())
spark.stop()
 