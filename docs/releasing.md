# Releasing

PDF Workbench releases are GitHub Releases tagged `vX.Y.Z`. A release contains the standard Python wheel, source distribution, and `SHA256SUMS`. The tag, package metadata, and `pdfworkbench.__version__` must name the same version.

Build only from a clean `main` checkout at the exact commit intended for publication:

```sh
python -m venv .venv-release
.venv-release/bin/python -m pip install --disable-pip-version-check build twine
.venv-release/bin/python -m build --sdist --wheel
.venv-release/bin/python -m twine check dist/*
sha256sum dist/pdf_workbench-*.whl dist/pdf_workbench-*.tar.gz > dist/SHA256SUMS
```

Inspect both archives for expected source, metadata, licenses, and the absence of credentials, private paths, personal documents, generated caches, and unrelated fixtures. Install the wheel into a new virtual environment, run `pdf-workbench --help`, import the package, and run the synthetic-fixture test suite against that installed artifact.

Create the release from the exact tag and attach the three integrity artifacts:

```sh
git tag -a "vX.Y.Z" -m "PDF Workbench X.Y.Z"
git push origin "vX.Y.Z"
gh release create "vX.Y.Z" dist/pdf_workbench-*.whl dist/pdf_workbench-*.tar.gz dist/SHA256SUMS --verify-tag --generate-notes
```

After publication, download the assets from GitHub rather than reusing the local build directory, verify `SHA256SUMS`, install the downloaded wheel into a clean environment, and repeat the CLI/import smoke probes. A failed hash, metadata mismatch, archive audit, installed-artifact test, or documentation check blocks the release.
