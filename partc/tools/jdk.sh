#!/bin/sh
# Project-local Temurin 21, macOS Apple Silicon only. SHA-256 from Adoptium.
set -eu
cd "$(dirname "$0")/.."
mkdir -p .local
if [ -x .local/jdk/Contents/Home/bin/java ]; then exit 0; fi
[ "$(uname -sm)" = "Darwin arm64" ] || { echo "Provide a compatible JDK via JAVA_HOME"; exit 1; }
archive="$(mktemp -t partc-jdk)"
trap 'rm -f "$archive"' EXIT
curl -fLSs --retry 2 -o "$archive" 'https://github.com/adoptium/temurin21-binaries/releases/download/jdk-21.0.13.1%2B2/OpenJDK21U-jdk_aarch64_mac_hotspot_21.0.13.1_2.tar.gz'
echo "48067f2b7c958ed104a9d8a5749be7d25220b0a356b4d2d1bcfaab3e16ad0b14  $archive" | shasum -a 256 -c -
mkdir -p .local/jdk
tar xzf "$archive" -C .local/jdk --strip-components 1
.local/jdk/Contents/Home/bin/java -version
