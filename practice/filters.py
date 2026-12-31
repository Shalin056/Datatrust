from pyspark.sql import functions as F

# keeps only the datasets wih atleast min_downloads downloads

def keep_popular(datasets, min_downloads):
    return datasets.filter(F.col("downloads") >= min_downloads)

def keep_no_license(datasets):
    return datasets.filter(F.col("license").isNull())
