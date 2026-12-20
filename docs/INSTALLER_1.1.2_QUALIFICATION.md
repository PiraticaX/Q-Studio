# Q-Studio Desktop 1.1.2 installer qualification

## Confirmed defects and fixes

The exact 1.1.1 DMG downloaded from GitHub passed its disk-image checksum but failed `codesign --verify --deep --strict`: “code has no resources but signature indicates they must be present”. Its executable retained a linker-generated ad-hoc signature, identifier Electron, no bound Info.plist and no resource seal.

The new Mac packaging path assembles all resources before signing, signs embedded native code and the app, verifies the complete bundle, copies it into a DMG staging directory, verifies again and checks the completed disk image. Duplicate runtime file-set declarations were removed; those caused read-only copy and duplicate-symlink failures.

After that repair, a real experiment revealed a second defect: isolated Python workers ignored PYTHONDONTWRITEBYTECODE under -I and rewrote sealed .pyc files inside the application. Both Unix and Windows workers now explicitly use -I -B. A real-subprocess test checks that importing a package creates no __pycache__; Mac installer qualification repeats strict signature verification after simulation, export and restart.

## Local verification

- Production frontend build passed.
- Seven Desktop tests passed, including deliberate resource corruption rejection and public-release preflight failure without signing inputs.
- Eleven worker tests passed, including isolated-process bytecode immutability, timeouts, cancellation and environment scrubbing.
- The final internal DMG passed hdiutil verification.
- The app copied out of that DMG passed strict deep signature verification, ran a real simulation, exported results and recovered them across two launches.
- Strict signature verification still passed after those runs. The old missing/invalid resource-seal defect no longer reproduces in this candidate.
- This verifies the tested local macOS installation; it is not a guarantee of every feature on every machine.

## Distribution boundary

The repaired Mac file is an INTERNAL AD-HOC SIGNED candidate, named with -internal.dmg. Gatekeeper still rejects it as untrusted. The owner has confirmed that no Apple Developer account is available, and no valid Developer ID identity or signing CI secret was found. Do not call this notarized, publisher-authenticated, public-production-qualified or universally error-free. Do not remove quarantine or disable OS protections as a substitute.

Public Mac mode fails closed without Developer ID and a notarytool keychain profile. It requires Accepted notarization receipts, stapled tickets and Gatekeeper acceptance for both the application and DMG. That credential-dependent path remains unqualified until the owner supplies the account and identity securely.

Windows candidates are unsigned previews. Native Windows installation, experiment/export/restart and data-preserving uninstall are exercised by the qualification workflow. This does not establish Authenticode trust, SmartScreen reputation or compatibility with every Windows device. The documented Visual C++ runtime prerequisite still applies.

The packaging tool was upgraded from electron-builder 26.0.12 to 26.18.0. The critical build-tool audit finding was removed, but the dependency audit still reports remaining build-time advisories; no zero-vulnerability or independent-security-certification claim is made. Build dependencies are not included as application runtime dependencies.

The known-invalid historical Mac release is marked withdrawn and blocked by the download website. Existing research data is not deleted by these changes.
