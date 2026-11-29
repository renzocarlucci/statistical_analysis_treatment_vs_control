# Make a release archive

How a vsctrl release archive is made, hashed and checked against its tag. `X.Y.Z` stands for the version.

## 1. Preconditions

- `main` is clean (`git status --short` prints nothing).
- The release's section in `CHANGELOG.md` is closed (`## X.Y.Z – YYYY-MM-DD`, with a new empty `## Unreleased` above it).
- The version is bumped in `pyproject.toml` and in `src/vsctrl/__init__.py` (`tests/test_version.py` checks that they agree).
- CITATION.cff `version` and `date-released` are updated.
- These pass:

  ```bash
  pytest
  pytest -m regression          # with VSCTRL_REGRESSION_DATA and VSCTRL_GOLDEN_RUN set
  ```

  and `pytest --runslow` as well if `inference.py`, `precision.py`, `blocks.py`, `diagnostics.py`, `rng.py` or `pipeline.py` changed since the last release.

## 2. Tag

```bash
git tag -a vX.Y.Z -m "vsctrl X.Y.Z"
```

## 3. Archive and hashes

```bash
git archive --format=tar --prefix=vsctrl-X.Y.Z/ -o vsctrl-X.Y.Z.tar vX.Y.Z
sha256sum vsctrl-X.Y.Z.tar > vsctrl-X.Y.Z.tar.sha256
git rev-parse vX.Y.Z^{commit} vX.Y.Z^{tree}
```

The archive has one top-level folder, `vsctrl-X.Y.Z/` (see [reproduce.md](reproduce.md) for installing from it).

## 4. Deposit

Deposit the `.tar` itself. Record its SHA-256, the commit hash and the tree hash in the deposit README.

Do not cite a `.tar.gz` hash: gzip output depends on the git version (git 2.43.0 and 2.34.1 give different `.tar.gz` hashes for v3.1.0; the `.tar` hashes agree).

## 5. Check that the archive is the tag's tree

```bash
mkdir t && tar -xf vsctrl-X.Y.Z.tar -C t && cd t/vsctrl-X.Y.Z && git init -q && git add -A -f && git write-tree
```

The printed hash must equal `vX.Y.Z^{tree}` from step 3.

## 6. Re-check the study runs

Re-check every study run the release will be cited with:

```bash
vsctrl verify RUN --data DATA --rerun
```

The user records the result in the study folder.
