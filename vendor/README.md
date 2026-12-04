# Vendored wheels

These wheels are pinned runtime and test dependencies for the Docker build.
The Dockerfile installs with `--no-index --find-links=/app/vendor`, so the build
does not depend on PyPI availability or network speed. Both `manylinux2014`
arm64 and x86_64 wheels are included for the native dependencies
(`pydantic_core` and `PyYAML`); pure-Python wheels are architecture-independent.

Regenerate with pip (matching CPython 3.11):

```bash
pip download --only-binary=:all: --platform manylinux2014_aarch64 \
  --implementation cp --python-version 311 --abi cp311 -d vendor -r requirements-dev.txt
pip download --only-binary=:all: --platform manylinux2014_x86_64 \
  --implementation cp --python-version 311 --abi cp311 -d vendor -r requirements-dev.txt
```
