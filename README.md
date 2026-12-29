# UpdateSafe

**Will your users lose their data when they update your app?** Find out before you ship.

UpdateSafe installs your current release on an emulator, creates data, installs the new
build on top of it, and reports what disappeared.

> Status: early (0.1). Tested on an API 34 emulator with a small sample app (`e2e/`),
> not yet with real Flutter or Capacitor apps. Bug reports welcome.

## Example

An update that loses data (from the sample app in `e2e/`):

```text
FAIL  databases/game.db: table 'saves': 3 of 3 rows changed or replaced
FAIL  databases/geocache.db: file is gone
FAIL  shared_prefs/app.xml: key 'level' is gone

FAILED: 3 data files checked, 3 findings
```

## Quick start

Needs Python 3.9+, `adb`, a running emulator, and two APKs signed with the same key.

```bash
git clone https://github.com/osamanoor17/updatesafe.git
cd updatesafe
pip install .
updatesafe --old v1.apk --new v2.apk --package com.example.app
```

With no seed option it pauses so you can use the app by hand. To automate, pass
`--maestro flow.yaml` or `--seed-cmd "..."`.

## What it checks

| Data | Check |
|---|---|
| SharedPreferences (includes Flutter and Capacitor Preferences) | missing keys fail, changed values warn |
| Preferences DataStore | missing keys fail, changed values warn |
| SQLite databases | missing tables or columns and fewer rows fail; changed rows warn, or fail if every row of a table with 2+ rows changed |
| Other files (`files/`, `app_flutter/`) | missing or emptied files fail |
| WebView storage (localStorage, IndexedDB) | missing files warn only, contents are not compared |
| Launch after update | crash or exit fails |

Exit codes: `0` passed, `1` data lost or crash, `2` could not run the test.

Preference values are never printed, only key names.

## Requirements and limits

- Reading app data needs a **debuggable build**, or an emulator image that allows
  `adb root` (Google APIs or AOSP images, not Google Play images).
- Renaming a column or moving data during a migration is reported as a loss. Review it.
- Proto DataStore and other files are not compared by content.
- Encrypted databases are only checked for existence and emptiness.
- Android only. The app is uninstalled first, so physical phones are refused by default.

## CI

See [examples/github-workflow.yml](examples/github-workflow.yml).

## Roadmap

- Test with real Flutter and Capacitor sample apps
- Compare localStorage and IndexedDB contents
- Ignore rules for intentional migrations
- Test upgrades from several old versions

## License

MIT
