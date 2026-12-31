# UpdateSafe

**Will your users lose their data when they update your Android app?** Find out before you ship.

UpdateSafe installs your old version, lets you create some data, installs the new version
on top, and shows you what disappeared.

![Result page saying "Users would lose data", with three lost items listed](docs/3-data-lost.png)

## What you need

- A computer with [Python 3.9 or newer](https://www.python.org/downloads/)
- `adb`, from [Android platform-tools](https://developer.android.com/tools/releases/platform-tools).
  Check that it works by running `adb version`.
- An Android phone with USB debugging turned on, or an emulator
- Two APKs of your app, old and new ([how to get them](#getting-the-two-apks))

## Install

```bash
git clone https://github.com/osamanoor17/updatesafe.git
cd updatesafe
pip install .
```

## Use it

```bash
updatesafe ui
```

A page opens in your browser. If the command is not found, use `python -m updatesafe ui`.
Everything stays on your computer: your APKs are not sent anywhere.

> [!WARNING]
> The test uninstalls your app first, so **its data on that device is deleted**.
> On a real phone, UpdateSafe asks before it starts. Your other apps are not touched.

### 1. Choose the two APKs and your device

Click each box or drop a file on it, pick your phone or emulator, and press **Start test**.
If your device is missing, connect it, accept the prompt on its screen, and press **Refresh**.

![Page with the old APK, the new APK and the device chosen](docs/1-choose.png)

### 2. Use your app like a real user

When the old version opens, log in, save something, change a setting or play a level.
Then press **I've created data**. Only data you create here can be checked.

![Page showing the test steps and asking you to use the app](docs/2-your-turn.png)

### 3. Read the result

UpdateSafe installs the new version and compares the data.

![Result page saying "No data loss found"](docs/4-no-loss.png)

| Result | Meaning |
|---|---|
| **No data loss found** | The data you created survived. |
| **Users would lose data** | Something is gone, or the app crashed. Fix it before you release. |
| **The test could not finish** | A setup problem. The page tells you what went wrong. |
| Items under **Worth a look** | Something changed, which is often normal. These do not fail the test. |

## Getting the two APKs

Build the version your users have now, then the version you want to release. On a phone,
both must be **debug builds** signed with the **same key**. Building both on the same
computer takes care of the key.

| App | Command | APK location |
|---|---|---|
| Flutter | `flutter build apk --debug` | `build/app/outputs/flutter-apk/app-debug.apk` |
| Native Android | `./gradlew assembleDebug` | `app/build/outputs/apk/debug/app-debug.apk` |

For the old version, check out its git tag first, for example `git checkout v1.0`.
Copy the APK somewhere else before you build the new one, because the next build replaces it.

## If something goes wrong

| Problem | What to do |
|---|---|
| No device in the list | Turn on USB debugging in Developer options, reconnect, and accept the prompt on the phone. |
| The phone blocks the install | Accept the prompt, or turn on **Install via USB** in Developer options (Xiaomi and some others). |
| "Signed with different keys" | Build both APKs on the same computer with the same key. |
| "Cannot read app data" | Use a debug build, or an emulator image without Google Play. |

## Command line

```bash
updatesafe --old v1.apk --new v2.apk --package com.example.app
```

It pauses so you can use the app by hand. To automate that step, pass
`--maestro flow.yaml` or `--seed-cmd "..."`. For a real phone, add `--allow-real-device`.

```text
FAIL  databases/game.db: table 'saves': 3 of 3 rows changed or replaced
FAIL  databases/geocache.db: file is gone
FAIL  shared_prefs/app.xml: key 'level' is gone

FAILED: 3 data files checked, 3 findings
```

Exit codes: `0` passed, `1` data lost or crash, `2` could not run the test.

To run it on every pull request, see [examples/github-workflow.yml](examples/github-workflow.yml).

## What it checks

| Data | Fails the test | Only warns |
|---|---|---|
| SharedPreferences and Preferences DataStore | a key is missing | a value changed |
| SQLite databases | a table or column is missing, there are fewer rows, or every row changed (in tables with 2 or more rows) | some rows changed, or a table was empty before the update |
| Other files (`files/`, `app_flutter/`) | a file is missing or now empty | |
| WebView storage (localStorage, IndexedDB) | | a file is missing |
| Opening the app after the update | it crashes or closes | |

Preference values are never shown, only key names.

## Limits

- Android only.
- Release builds work only on emulators that allow `adb root` (Google APIs or AOSP images).
- The contents of localStorage, IndexedDB, Proto DataStore and other files are not compared.
- Encrypted databases are only checked for being missing or empty.
- Renaming a column or moving data on purpose is reported as a loss. Review it yourself.

## Status

Early (0.1). Tried so far with a small sample app, a Flutter game (debug builds) and
[Loop Habit Tracker](https://github.com/iSoron/uhabits), on an API 34 emulator and an
Android 11 phone. Not yet tried with Capacitor or React Native. Bug reports are welcome.

Next: compare localStorage and IndexedDB, ignore rules for intentional migrations, and
upgrades from several old versions.

## License

MIT
