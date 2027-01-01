# Security

## Reporting a problem

Please report security problems privately through this repository's **Security → Report a vulnerability**
page, not in a public issue. You'll get a reply within a week.

## What the app does that matters for security

- It runs a small web server on your own PC (`127.0.0.1`, this computer only) and opens it in your browser.
  Requests from other websites are refused.
- In the game's folder it writes one file: `dd-state.json`, your Diamond Dynasty save. Settings and backups are in
  `%APPDATA%\SquadBuilder`.
- It runs the Diamond Dynasty server's own code from the install you pick, with that install's Python. Only pick
  installs you trust.
- It never connects to the internet and uses no third-party Python packages.

## Supported versions

Only the latest release gets fixes.
