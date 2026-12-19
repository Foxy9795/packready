# Catch missing files in a Python wheel

A help page can render perfectly in a checkout and lose its illustrations after installation. Run this check against your installed wheel in a clean environment before publishing.

## Add a test dependency

For a project using Python 3.11 or newer, add this entry to your existing test dependency group in `pyproject.toml`. Create the group if necessary.

```toml
[dependency-groups]
test = ["packready>=0.3.1,<0.4"]
```

With uv, run `uv add --group test "packready>=0.3.1,<0.4"` instead of editing by hand. Keep this dependency in the test environment unless your application actually runs scans.

## Check the installed folder

Copy [check_installed_assets.py](../examples/check_installed_assets.py) into your release checks. In a fresh virtual environment install your wheel and the test dependency, then run the script. Substitute your own wheel name, distribution name and installed data path.

```sh
python -m pip install ./dist/trail_guide-1.0-py3-none-any.whl "packready>=0.3.1,<0.4"
python -I check_installed_assets.py trail-guide trail_guide/help
```

The script locates the distribution through installed metadata. Use a normal wheel installation. An editable install can mask missing package data. The directory must contain the files it references.

## Reproduce the failure

Suppose `trail_guide/help/index.md` contains `![Map](map.svg)`. The source folder has both files, but the setuptools configuration only includes Markdown. The check should report the missing map on line 1 and exit with code 1.

Include both file types, rebuild in a clean directory, and install the new wheel in a fresh environment.

```toml
[tool.setuptools.package-data]
trail_guide = ["help/*.md", "help/*.svg"]
```

The check now reports one resolved reference. It also fails on missing folders, unsupported inventories, partial scans, exclusions and manual review findings. Adjust this strict policy for your project. It checks recognized references and cannot detect omitted files that nothing references.
