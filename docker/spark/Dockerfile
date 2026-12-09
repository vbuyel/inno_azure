FROM apache/spark:3.5.5-scala2.12-java17-python3-ubuntu

USER root

ARG DELTA_SPARK_VERSION=3.3.3
ARG ANTLR4_VERSION=4.9.3

# Install Python dependencies matching the project's Spark/Delta stack
RUN pip3 install --no-cache-dir \
    "delta-spark==${DELTA_SPARK_VERSION}" \
    "pandas>=2.2.0" \
    "pyarrow>=17.0.0" \
    "pytest>=8.0.0"

# Pre-bake Delta Lake 3.3.3 JARs into Spark's classpath so cluster jobs start offline without Ivy downloads
RUN python3 -c "import urllib.request; \
    base = 'https://repo1.maven.org/maven2'; \
    jars = [ \
      f'{base}/io/delta/delta-spark_2.12/${DELTA_SPARK_VERSION}/delta-spark_2.12-${DELTA_SPARK_VERSION}.jar', \
      f'{base}/io/delta/delta-storage/${DELTA_SPARK_VERSION}/delta-storage-${DELTA_SPARK_VERSION}.jar', \
      f'{base}/org/antlr/antlr4-runtime/${ANTLR4_VERSION}/antlr4-runtime-${ANTLR4_VERSION}.jar', \
    ]; \
    [urllib.request.urlretrieve(u, '/opt/spark/jars/' + u.rsplit('/', 1)[1]) for u in jars]"

COPY docker/spark/spark-defaults.conf /opt/spark/conf/spark-defaults.conf

# Prepare shared event log and warehouse directories accessible by the spark user
RUN mkdir -p /opt/spark/spark-events /opt/spark/warehouse /workspace \
    && chown -R spark:spark /opt/spark/spark-events /opt/spark/warehouse /opt/spark/conf \
    && chmod -R 775 /opt/spark/spark-events /opt/spark/warehouse

ENV SPARK_HOME=/opt/spark
ENV PATH="${SPARK_HOME}/bin:${SPARK_HOME}/sbin:${PATH}"
ENV PYTHONPATH="/workspace:${PYTHONPATH}"
ENV PYSPARK_PYTHON=python3
ENV PYSPARK_DRIVER_PYTHON=python3

WORKDIR /workspace

USER spark
