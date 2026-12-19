# Catch missing assets before they reach a reader

Use a folder that contains both the source documents and the files they reference. For example, scan the repository root if a note in `docs/` links to `../images/map.jpg`. Scanning only `docs/` would correctly report the map as outside that folder.

## GitHub Actions

Save this as `.github/workflows/check-assets.yml` in a project with a self-contained `docs/` folder. It reads the checkout and needs no repository secrets.

```yaml
name: Check offline assets
on: [pull_request, push]
permissions:
  contents: read
jobs:
  assets:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1
        with:
          persist-credentials: false
      - uses: actions/setup-python@6d4fd22b20465ccc0f7354476588e8df7c9ca0e0
        with:
          python-version: '3.12'
      - run: python -m pip install packready==0.3.1
      - run: packready scan docs --fail-on blockers
```

## pre-commit

Add this entry to the `repos` list in your pre-commit configuration. The hook scans the folder even when a commit only deletes a file. It needs Python 3.11 or newer. An isolated environment keeps the tool out of your runtime dependencies.

```yaml
repos:
  - repo: local
    hooks:
      - id: packready
        name: Check offline assets
        language: python
        additional_dependencies: [packready==0.3.1]
        entry: packready scan docs --fail-on blockers
        pass_filenames: false
        always_run: true
```

Run `pre-commit run packready --all-files`. Local scans can see untracked files. Keep the CI check to catch images you forgot to commit.

## Verify the setup

In a temporary project, put `![Map](map.png)` in `docs/index.md`. Run the check before and after adding `docs/map.png`. The first run should exit with 1 and name the missing image. The second should exit with 0. PackReady checks file availability, not image validity.

A successful exit can still include items for manual review. Check that the source count is nonzero and read the [coverage limits](coverage.md) before relying on the result.
