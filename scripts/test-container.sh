#!/bin/sh
# Exercise the built Linux image as its normal postgres user, without publishing a port.
set -eu
cd "$(dirname "$0")/.."
snapshot=$(mktemp -d)
trap 'rm -rf "$snapshot"' EXIT
# Only copy tracked test inputs and docs. Keep local databases, .env and models out.
git ls-files -z -- tests docs .github/workflows README.md Dockerfile compose.yaml .dockerignore > "$snapshot/files"
tar -cf "$snapshot/check.tar" --null -T "$snapshot/files"
tar -xf "$snapshot/check.tar" -C "$snapshot"
docker compose run --build --rm --no-deps -T \
    -v "$snapshot/tests:/opt/coach/tests:ro" \
    -v "$snapshot/docs:/opt/coach/docs:ro" \
    -v "$snapshot/.github/workflows:/opt/coach/.github/workflows:ro" \
    -v "$snapshot/README.md:/opt/coach/README.md:ro" \
    -v "$snapshot/Dockerfile:/opt/coach/Dockerfile:ro" \
    -v "$snapshot/compose.yaml:/opt/coach/compose.yaml:ro" \
    -v "$snapshot/.dockerignore:/opt/coach/.dockerignore:ro" \
    demo sh -ec 'python -m scripts.test_all --tb=short -rs && python -m scripts.showcase --check'
