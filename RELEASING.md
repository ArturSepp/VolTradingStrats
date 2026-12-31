# Releasing VolTradingStrats

*Author: [Artur Sepp](https://github.com/ArturSepp) / First recorded: [2026-12-27](https://github.com/ArturSepp/VolTradingStrats/commit/08e8b7243ca2f7f9d21df57c1613166ef42cf361)*

Implemented in [VolTradingStrats](https://github.com/ArturSepp/VolTradingStrats).
Software citation: [CITATION.cff](https://github.com/ArturSepp/VolTradingStrats/blob/main/CITATION.cff).

Only the repository owner authorises publication and approves the deployment to PyPI.

## Release scope

Choose the version from the changes on `main`. Record the version and release date
in the changelog and citation. Check the version in the README and project metadata.
A GitHub Release page is optional. Read the Docs builds the guide from `main`.

## Candidate verification

Use separate external environments for the source, documentation and wheel. Set
`UV_PROJECT_ENVIRONMENT` to the relevant environment before each uv project command.
Set `OUT` to a fresh directory outside the checkout. Run from the repository root.

```bash
uv sync --locked --python 3.12 --group test
uv run --no-sync python -B .github/contracts.py source
uvx --from ruff==0.16.2 ruff check src tests examples papers tools .github
uv run --no-sync python -B -m pytest -q -m "not local_data" tests --junitxml="$OUT/engine.xml"
uv run --no-sync python -B .github/results.py "$OUT/engine.xml" engine
uv run --no-sync python -B -m pytest -q -m "not local_data" papers/crypto_options_qf_2024/replication/tests --junitxml="$OUT/paper.xml"
uv run --no-sync python -B .github/results.py "$OUT/paper.xml" paper
uv run --no-sync python -B .github/contracts.py paper
uv run --no-sync python -B .github/wheel.py "$OUT/build" "$OUT/wheel-env"
uvx --from twine twine check --strict "$OUT/build/dist/"*
export UV_PROJECT_ENVIRONMENT="$OUT/docs-env"
uv sync --locked --python 3.13 --extra docs
uv run --no-sync python -B -m sphinx -E -W --keep-going -b html docs "$OUT/html"
uv run --no-sync python -B .github/contracts.py links "$OUT/html"
```

The wheel check inspects the source archive against `tools/inventory.json`, builds
the wheel from it, checks both archives and runs all twelve lessons offline.
Review notices, third-party terms and the distribution contents before tagging.

## Final-release checklist

1. Confirm required checks pass on the merged commit of `main` and verify the hosted guide.
2. Check that the PyPI publisher names `release.yml` and that the `pypi` environment
   requires the owner's review and permits the version tag.
3. Tag that commit `v<version>` and push the tag. Never move a published tag.
4. Review the `verified-distributions` manifest and archives in `release.yml`.
   The owner approves the waiting deployment. The workflow uploads the inspected files.
5. Compare both SHA-256 digests with PyPI, install the version in a clean environment
   and run the README quickstart. Check the project and documentation links.

If an upload stops partway through, compare all existing files by digest before
retrying. Never rebuild between verification and upload.
