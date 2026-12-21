# Source from the project root before local Spark or Playwright runs.
if [ -x "$PWD/.local/jdk/Contents/Home/bin/java" ]; then
    export JAVA_HOME="$PWD/.local/jdk/Contents/Home"
fi
export PYSPARK_PYTHON="$PWD/.venv/bin/python"
export SPARK_LOCAL_IP=127.0.0.1
export PLAYWRIGHT_BROWSERS_PATH="$PWD/.local/browsers"
export PATH="$PWD/.venv/bin:${JAVA_HOME:+$JAVA_HOME/bin:}$PATH"
