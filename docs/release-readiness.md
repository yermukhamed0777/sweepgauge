# Release procedure

SweepGauge 0.2.0 is a published alpha: [PyPI](https://pypi.org/project/sweepgauge/0.2.0/) and the [v0.2.0 GitHub Release](https://github.com/yermukhamed0777/sweepgauge/releases/tag/v0.2.0) carry the wheel, sdist and checksum list. A screened result is not a safety certificate. Physical K14 readings and thermal measurements remain pending. The [release workflow](../.github/workflows/release.yml) builds and audits distributions on a version tag or manual dispatch. Use manual dispatch with `publish_testpypi` disabled for a build-only rehearsal. A manual run with that switch enabled publishes to TestPyPI. Pushing a matching `v*` tag triggers production publishing and a GitHub Release. Obtain approval before publishing a later tag.

## Rebuild from the reviewed repository

Follow [the contributor guide](../CONTRIBUTING.md) first. Use an activated Python 3.12 development environment with Twine 6 installed for metadata checks. Run from the repository root. Use new output folders.

```sh
python scripts/release.py stage releases/review
python -m zipfile -e releases/review/sweepgauge-0.2.0.zip build/review
cd build/review/sweepgauge-0.2.0
python -m build
python scripts/release.py audit dist
python -m twine check --strict dist/*
```

The source ZIP contains only paths listed in `release-files.txt`. Review that file and its contents before staging. The audit compares installed payloads and source contents, checks license and version metadata, follows local Markdown links and scans for common private paths and token patterns. Manual review is still necessary. The sdist includes the action and workflows used by contract tests and omits other repository dotfiles. Use the source ZIP for staging and auditing.

## Exercise the artifacts

1. Install the exact wheel with its dependencies in an empty environment. Run `python -m pip check` and `sweepgauge doctor --json`. Require a successful self-test.
2. From a new empty folder use the installed environment's interpreter with `python -I /absolute/path/to/scripts/wheel_smoke.py` from the extracted source. The script checks expected failures, uncertainty, valid controls, comparison HTML and pose reimport.
3. Run `python scripts/sdist_smoke.py dist/sweepgauge-0.2.0.tar.gz --suite`. The script creates a temporary environment outside the checkout, builds directly from the tarball and runs its own wheel smoke script from an empty folder. `--suite` adds the development extras and the complete tests from the extracted archive. Omit it for the runtime-only CI smoke. With a populated uv cache, add `--offline`; use `UV_FIND_LINKS` for local build wheels. Without uv the script uses pip and its `PIP_FIND_LINKS` setting. Check for unexpected skips.
4. Generate the README rocker comparison. With Playwright installed run `node scripts/test_viewer.cjs MODULE_PATH BROWSER_PATH ENGINE HTML_PATH NEW_FOLDER` for Chromium and WebKit. Use lowercase engine names. Run `node scripts/test_k14_form.cjs MODULE_PATH BROWSER_PATH ENGINE NEW_FOLDER` for synthetic field-form checks. Never mix those files with observations.
5. Generate both [shutter reports](materials-thermo.md). With Playwright installed, run `node scripts/test_thermal_report.cjs playwright - chromium,webkit hot-al/thermal.html hot-ti/thermal.html screenshots`. Select one browser by setting `SWEEPGAUGE_BROWSERS=chromium` where necessary. Inspect mobile, tablet and desktop screenshots. Check the transfer cell and its surface map with `node scripts/test_assembly.cjs MODULE_PATH BROWSER_PATH ENGINE HTML_PATH`. See [CI](../.github/workflows/ci.yml) for the complete commands.
6. Record versions, counts, SHA-256 hashes and any unverified claims. Inspect generated examples for private information before sharing.

## Before a later public distribution

Configure Trusted Publishers separately on PyPI and TestPyPI for owner `yermukhamed0777`, repository `sweepgauge`, workflow `release.yml` and environments `pypi` and `testpypi` respectively. Protect both environments with required approval and limit production to approved tags. Only publishing jobs request OIDC tokens. The tagged job creates the release with the audited wheel, sdist and checksum list from the same build. Compare checksums within a build: archive timestamps may differ on a subsequent build.

Recheck the sweepgauge project name and confirm rights to fixtures and contributor attribution. The MIT source repository is public. Keep private vulnerability reporting enabled. Obtain owner approval before tagging or distributing a later release. Review hosted Windows and Linux jobs for the exact commit to be tagged. Keep physical validation and user trials explicitly pending until real observations exist.
