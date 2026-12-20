# Release procedure

The 0.1.0rc2 candidate is for local review. No deployment or publishing workflow is included.

## Rebuild from the reviewed repository

Follow [the contributor guide](../CONTRIBUTING.md) first. Use an activated Python 3.12 development environment with Twine 6 installed for metadata checks. Run from the repository root. Use new output folders.

```sh
python scripts/release.py stage releases/review
python -m zipfile -e releases/review/sweepgauge-0.1.0rc2.zip build/review
cd build/review/sweepgauge-0.1.0rc2
python -m build
python scripts/release.py audit dist
python -m twine check --strict dist/*
```

The source ZIP contains only paths listed in `release-files.txt`. Review that file and its contents before staging. The audit compares installed payloads and source contents, checks license and version metadata, follows local Markdown links and scans for common private paths and token patterns. Manual review is still necessary. The sdist excludes repository dotfiles including CI. Use the source ZIP for staging and auditing.

## Exercise the artifacts

1. Install the exact wheel with its dependencies in an empty environment. Run `python -m pip check` and `sweepgauge doctor --json`. Require a successful self-test.
2. From a new empty folder use the installed environment's interpreter with `python -I /absolute/path/to/scripts/wheel_smoke.py` from the extracted source. The script checks expected failures, uncertainty, valid controls, comparison HTML and pose reimport.
3. Extract the sdist separately. Install with development extras in a fresh environment and run `python -m pytest -q` from that tree. Check for unexpected skips.
4. Generate the README rocker comparison. With Playwright installed run `node scripts/test_viewer.cjs MODULE_PATH BROWSER_PATH ENGINE HTML_PATH NEW_FOLDER` for Chromium and WebKit. Use lowercase engine names. Run `node scripts/test_k14_form.cjs MODULE_PATH BROWSER_PATH ENGINE NEW_FOLDER` for synthetic field-form checks. Never mix those files with observations.
5. Record versions, counts, SHA-256 hashes and any unverified claims. Inspect generated examples for private information before sharing.

## Before public distribution

Recheck the sweepgauge project name and confirm rights to fixtures and contributor attribution. The intended destination is yermukhamed0777/sweepgauge. Verify ownership before adding repository and issue URLs to package metadata. Enable GitHub private vulnerability reporting and confirm that the reporting button is visible to a non-maintainer. Obtain owner approval before any public action. Review hosted Windows and Linux jobs once a remote is authorized. Keep physical validation and user trials explicitly pending until real observations exist.
