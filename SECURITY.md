# Security

The published 0.2.0 alpha is experimental. There is no supported stable release. A screened clearance result is not a safety certificate.

## Reporting

The maintainer is [@yermukhamed0777](https://github.com/yermukhamed0777). Use [private vulnerability reporting](https://github.com/yermukhamed0777/sweepgauge/security/advisories/new). If that button is unavailable, use an existing trusted private channel or request a private contact without including any technical details. Withhold exploit details from public issues. Include the affected version, impact and sanitized reproduction steps. Never attach proprietary geometry or secrets.

## Local handling

- Analysis runs locally. OCCT parses STEP with native code in the current process. Path and size checks provide limited protection. Use trusted files or a disposable isolated environment without sensitive data. A Python virtual environment alone provides no security isolation.
- A native hang or crash can interrupt a run. Set a job timeout and use fresh output paths. Require the expected exit status and a complete matching result document before accepting output.
- STEP headers, reports, CSV, pose exports and screenshots may disclose geometry or metadata. The interactive HTML includes executable JavaScript, meshes and fingerprints. Open only trusted exports and inspect data before sharing.
- Treat imported text as data. Review spreadsheet import settings and avoid running commands from untrusted files.
