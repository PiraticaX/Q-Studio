# Q-Studio Desktop and download site

The desktop shell reuses the web bundle, Python API, worker, PostgreSQL job queue and local object store. It creates a single local principal. The loopback API requires an ephemeral Electron-only header on every request, including assets and event streams. Local tests should confirm that access without it fails.

## Develop and package

Build the shared client with `npm --prefix apps/web ci` and `npm --prefix apps/web run build`. Install desktop build tools with `npm --prefix apps/desktop ci` and download the pinned Electron runtime with `npm --prefix apps/desktop exec -- install-electron` if it was not downloaded during install.

On a development machine, set `QSTUDIO_DESKTOP_PYTHON` to the Python executable with API dependencies installed and `QSTUDIO_DESKTOP_PG_BIN` to PostgreSQL 16's binary directory. Start with `npm --prefix apps/desktop start`. The app creates its own research profile and never reads the hosted deployment's configuration.

Prepare a pinned standalone Python 3.13 distribution and a PostgreSQL 16 installation for the target architecture. Run `python apps/desktop/stage.py PATH_TO_PYTHON_ROOT PATH_TO_POSTGRES_ROOT` on the target operating system. On Mac, stage Homebrew PostgreSQL and build the DMG with `npm --prefix apps/desktop run package`. On Windows, stage the relocatable PostgreSQL ZIP with its `bin`, `lib` and `share` directories. Install NSIS and run `node apps/desktop/windows-package.cjs` with `makensis` on the path or set `MAKENSIS` to its location. The installer is written to `apps/desktop/dist-win/` and installs per user under `%LOCALAPPDATA%\Programs\Q-Studio`. `Setup.exe /S` is supported for automated testing. Uninstall preserves the research profile in `%APPDATA%\Q-Studio`. Verify both installers on a clean target before release and review the transitive runtime licences.

Run `python apps/desktop/smoke.py PATH_TO_PYTHON PATH_TO_POSTGRES_BIN` against the runtime. It tests a fresh profile, an actual simulation, export, and a restart. Application distribution needs platform signing and macOS notarization. No unsigned build should be enabled in the public release manifest.

The Windows PostgreSQL binaries require Microsoft's x64 Visual C++ v14 Redistributable. Install it before the first offline launch on a machine where it is missing. Keep a copy of Microsoft's installer alongside the internal setup file when preparing a disconnected test machine. [Microsoft Visual C++ Redistributable downloads](https://learn.microsoft.com/en-us/cpp/windows/latest-supported-vc-redist/)

## User data and migration

Desktop runs source that can be translated into validated circuits, bundled algorithms and simulator jobs. Arbitrary Python and external hardware jobs are disabled. On Windows the fallback runner has timeout and output limits; native process memory and CPU limits need further qualification.

For a cold backup, close Q-Studio and verify that its worker and local database have stopped. Copy the complete research folder to private storage. Keep the original and test a restore before using the copy. On restore keep the same PostgreSQL major version and reinstall the matching application. The research folder includes a database credential file and must be protected as a unit. Do not send a raw research folder to support.

For Web Studio migration, leave existing hosted data in place and use an individual export/import to verify the desired format. Historical results and organisation settings are not certified transferable as one portable workspace.

## Optional metrics

The client is off by default and uses a UUID generated on consent. The shipped collector URL is null. The independent collector can be tested with `uvicorn --app-dir apps/desktop collector:app --factory` after configuring its SQLite file and a random report token. Put it behind HTTPS and endpoint rate limits before accepting public traffic. No IP is stored in the event table. Document any reverse-proxy access log and retention before deployment.

Reports count distinct participating installation IDs per UTC day and across a rolling 30-day window. Event records are pruned beyond 90 days upon report or successful event intake. Schedule a regular authenticated report or retention task for an idle deployment. Turning consent off deletes the local ID and pending state. Received records expire under the retention policy.

## Site preview and release

The standalone files are under `apps/web/dist/desktop-site`. The normal web container remains unchanged by default. Build a routing preview with `docker build --build-arg QSTUDIO_DESKTOP_SITE=1 -f infrastructure/docker/web.Dockerfile .`. Static routes are explicitly allowlisted; existing auth routes, Web Studio deep links, legal pages, and API/health proxy locations remain active. Standalone static hosting needs equivalent routing for the web links to coexist on the same domain.

After building the site, set `QSTUDIO_TEST_DMG` and `QSTUDIO_TEST_EXE` to the two installer paths, then run `node --test apps/web/desktop-download.test.mjs`. Install Playwright Chromium with `npm --prefix apps/web exec -- playwright install chromium` if needed. The test serves an internal site on loopback, downloads both files in Chromium, and checks their filenames, byte sizes and SHA-256 digests. It also verifies that the public build still shows both downloads as pending.

Leave the release manifest entries pending until target-system qualification, signature verification and public artifact verification. Before any approved cutover, record the current web image and test the route contract on the candidate image. Roll back the web image independently of the API, DB and worker. No DNS or database change is required for this switch.

## Local Copilot and molecules

See [Local Copilot and molecule views](LOCAL_COPILOT_AND_MOLECULES.md) for model installation, structure linking, factual evaluation and platform qualification.
