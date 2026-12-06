"""Check local Spark execution with synthetic values; no project data or API use."""

import os
from pathlib import Path
import sys

from pyspark.sql import SparkSession


def main():
    project_path = Path(__file__).resolve().parents[1]
    expected_python = project_path / '.venv' / 'Scripts' / 'python.exe'
    if Path(sys.executable).resolve() != expected_python.resolve():
        raise RuntimeError('Run this check with the project .venv Python.')
    java_home = os.environ.get('JAVA_HOME')
    if not java_home or not (Path(java_home) / 'bin' / 'java.exe').is_file():
        raise RuntimeError('Run scripts/Use-Environment.ps1 to configure JAVA_HOME.')

    os.environ.setdefault('PYSPARK_PYTHON', sys.executable)
    os.environ.setdefault('PYSPARK_DRIVER_PYTHON', sys.executable)
    os.environ['SPARK_LOCAL_IP'] = '127.0.0.1'
    print(f'[1/5] Python {sys.version.split()[0]}: project .venv OK', flush=True)

    spark = (
        SparkSession.builder
        .master('local[1]')
        .appName('ev-infra-environment-check')
        .config('spark.ui.enabled', 'false')
        .config('spark.driver.host', '127.0.0.1')
        .config('spark.driver.bindAddress', '127.0.0.1')
        .config('spark.sql.execution.arrow.pyspark.enabled', 'true')
        .config('spark.sql.execution.arrow.pyspark.fallback.enabled', 'false')
        .getOrCreate()
    )
    try:
        spark.sparkContext.setLogLevel('ERROR')
        print(f'[2/5] Spark {spark.version}: local session OK', flush=True)

        actual_count = spark.range(5).count()
        if actual_count != 5:
            raise RuntimeError(f'JVM check failed: expected 5, got {actual_count}.')
        print('[3/5] JVM calculation: count = 5 OK', flush=True)

        worker_values = (
            spark.sparkContext.parallelize([1, 2, 3], 1)
            .map(lambda value: value + 1)
            .collect()
        )
        if worker_values != [2, 3, 4]:
            raise RuntimeError('Python worker check failed.')
        print('[4/5] Python worker: [2, 3, 4] OK', flush=True)

        arrow_values = spark.range(3).toPandas()['id'].tolist()
        if arrow_values != [0, 1, 2]:
            raise RuntimeError('Arrow/pandas check failed.')
        print('[5/5] Arrow/pandas conversion: [0, 1, 2] OK', flush=True)
    finally:
        spark.stop()

    print('PASS: local PySpark environment checks completed.', flush=True)


if __name__ == '__main__':
    main()
