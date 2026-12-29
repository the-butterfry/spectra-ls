<!-- Description: Practical operations runbooks for docs parity, runtime validation, deployment proof, and rollback readiness. -->
<!-- Version: 2026.12.29.4 -->
<!-- Last updated: 2026-12-29 -->

# Operations Runbooks

Remote firmware corrections are in progress. The first sleep/guard slice has
been uploaded; physical sleep/wake checks remain outstanding. Charging is
estimated from voltage and is not proof of charger connection.
The target-routing update blocks remote volume and mute when Home
Assistant or the selected target's route/state is unavailable; reconnect HA and
wait for the remote transport mode to report `wifi_api_live`. It has been
uploaded and reported that mode; physical button-wake checks remain open.
The operator confirms the remote has no dedicated next-track button; the GPIO7
input and wake path were removed and the correction uploaded. Encoder turn and
press are unchanged.

Use this page when something is broken and you want a clear next step, not a theory lecture.

Need the full install→validate→rollback flow in one page? Use [Complete Operator Runbook](Complete-Operator-Runbook).

## Symptom routing

| If your problem is... | Start here |
| --- | --- |
| Docs are out of sync | Documentation parity runbook |
| Runtime change needs proof | Runtime-impacting change runbook |
| Wiki sync is failing | Wiki sync failed runbook |
| Bug needs triage routing | Bug intake to execution runbook |

## Remote lighting

Remote logs show Audio/Lighting status every 10 seconds and computed battery
SoC percentage, voltage and estimation model every 25 seconds. HA mode changes
remain immediate. Only these status tags enable INFO; other logging stays WARN.

1. Apply the HA label `remote` to the **light entities** the remote should control.
   Device/area labels alone are not expanded; unrelated switches are excluded.
2. In the remote's HA device configuration, **Remote Lighting Label** accepts
   another existing label name/ID. It persists across reboot; no firmware rebuild
   is required when changing membership or the configured label.
3. Hold the encoder button for about 1.1 seconds and release: enter Lighting.
   The labelled lights pulse once, then return to their previous on/off and
   brightness. **Remote Control Mode** reports Lighting.
4. Turn to adjust each dimmable light relative to its current level. A light at
   100% does not prevent the others increasing. Downward rotation does not wake
   off lights; reaching zero turns a light off. Upward rotation can turn it on.
   Fast turns are combined into bounded 250ms batches, not a delayed stream of
   individual commands. Very slow light-state reporting may affect relative steps.
   While HA is processing an action, further turns are combined within the
   remote's bounded detent budget and sent after its acknowledgment.
5. Short press: if any available target is on, turn the group off; otherwise
   turn it on. Non-dimmable lights support toggle/pulse, not brightness.
6. Another long press returns to Audio. Thirty seconds without a lighting
   input also returns to Audio; reboot/deep-sleep wake starts in Audio.
   Audio rotation and short-press mute are unchanged.

Deploy/reload `packages/spectra_ls_remote.yaml` scripts in HA before uploading
the matching remote firmware. `script.spectra_ls_remote_lighting` serializes
pulse, step and toggle actions so a pulse cannot restore over queued knob input.
The pulse does not change color. If an external controller changes a light during
the pulse, restoration is skipped rather than overwriting it. Delayed/unconfirmed
device responses are logged; mode acknowledgment is not proof of player/light
action. Off-light brightness presets unavailable from HA cannot be reconstructed.

Missing labels or no available light targets create a HA notification and block
the command. Partially unavailable targets and missing brightness are logged and
skipped. There is no old room/entity fallback or lighting-to-audio fallthrough.
HA API action permission must remain enabled for the remote.

## AppleTV metadata / blank OLED

The watchdog discovers AppleTV players and reloads only their integration entry.
It waits for two minutes of unchanged unhealthy context; attempts are spaced by
at least 15 minutes, with at most three attempts per incident. Attempts and spacing
survive HA restarts. A selected idle app with no metadata is only **suspected**
stalled: HA cannot prove from this state whether you are actually watching video.
Normal idle without selected app context is not reloaded.
Playing with a known duration and position clock also qualifies for suspicion if
its projected position exceeds track end by 120 seconds. Old position timestamps
alone do not: HA extrapolates playback from them. Live/unknown-duration and
missing-clock sessions are not declared expired.
The exception is independently playing Optical/Line-In/AUX/Coax/HDMI/ARC
on the component's active control target with exactly one AppleTV: its idle app without metadata
also qualifies as suspicion. This still does not prove what AppleTV is playing.

Stale paused metadata also qualifies only for the selected sole AppleTV, a
resolved app, a known position clock at least 15 minutes old, component
`paused_stale_hidden`, and a different active control target playing on that
passthrough source. A recent pause, missing clock or inactive carrier does not
qualify. A genuinely paused TV with a continuously playing optical carrier may
still match; the same cooldown and attempt limit prevent an endless reload loop.
Stale paused metadata otherwise reports idle rather than healthy.

Check `sensor.spectra_ls_appletv_health` and
`input_text.spectra_ls_appletv_recovery_result`. Home Assistant shows one persistent
notification while recovery is unconfirmed. If the reload service fails, the attempt
is still counted and its error is visible in the watchdog automation trace. At three
failed attempts, automatic reloads stop. Check AppleTV connectivity/pairing and
integration diagnostics; do not repeatedly reload Music Assistant.

Actual playing/paused/buffering state **with title or artist metadata**, stable for
one minute and updated after the attempt (including its position clock when
present), resets the breaker and dismisses the
notification. Idle or availability alone does not. After correcting the upstream
cause, manually setting `input_number.spectra_ls_appletv_recovery_attempts` to `0`
re-arms recovery without bypassing the 15-minute cooldown. Ambiguous multi-player
discovery is reported in the health sensor and does not reload any entry.

Deployment: validate HA configuration. For watchdog-only changes with existing
helpers, reload templates and automations; restart HA only when adding helpers
or changing component code. Verify the health entities and automation are loaded.
Firmware cleanup requires compile and OTA independently of HA activation.

## HA ESPHome builder

Follow the official [paired-dashboard process](https://github.com/esphome/device-builder#send-builds-to-another-dashboard).
The initial direct-dashboard API substitute is superseded.

1. Start a persistent sender dashboard with private identity state and authentication.
2. On HA, enable Build server and keep **Pairing requests** open.
3. On the sender, **Send builds → Pair with another dashboard**: enter the HA
   host and peer port **6055**. Preview and verify the receiver fingerprint.
4. Send the request with a recognizable sender label.
5. On HA, **Review** the request. Compare the sender fingerprint shown on both
   sides, then the operator clicks **Accept**. Do not auto-approve or rotate keys.
6. Verify **approved + connected** and enable remote routing with the sender's
   **Include local in build pool** disabled. This prevents silent local fallback.

The [paired build client](../../bin/esphome_spectra_build_ha.py) connects to the
**sender's dashboard URL**, not directly to HA's dashboard or peer port:

```bash
<python-with-websockets> bin/esphome_spectra_build_ha.py \
  --sender-url http://<sender-host>:<sender-dashboard-port> \
  --sender-auth-file <private-sender-auth.json> \
  --configuration spectra_ls_system.yaml \
  --device <spectra-device-ip>
```

Keep the authenticated sender dashboard running with its existing private
configuration/identity directory. Approved trust persists there; recreating that
identity requires operator pairing again. This workstation's sender remains
running, but reboot autostart has not been configured or promised.

The sender needs a staged self-contained copy of the active YAML and local
dependencies. The existing private workstation wrappers stage these without
deleting identity/pairing files, and now default to the paired sender. Use
`--paired-sender-url <url>` / `SPECTRA_ESPHOME_SENDER_URL` to select the sender;
`--local` is the explicit local alternative, never an automatic fallback.

The client requires exactly one enabled approved-connected receiver, follows the
compile job, and verifies its final **remote source + receiver fingerprint** before
upload. It records sender and receiver/job ESPHome versions rather than enforcing
a workstation version constant. Pairing can provision the sender-requested
ESPHome version on the receiver; do not infer the build version from a dashboard
badge alone. No claim that pairing eliminates version compatibility entirely.

Upload runs from the sender to the explicit device using the returned artifact.
It must report `OTA successful`; a completed job without that proof is an error.
Omitting `--device` is an explicit compile-only request. Do not edit staged sources
while a job runs. Build, OTA and post-upload OLED/HA checks remain separate gates.

When firmware sources changed: first run explicitly compile-only, commit/push the
validated slice, then run with `--device` (it recompiles before uploading as a
stale-artifact guard). Do not use the combined compile/upload command to bypass
the repository's pre-commit build or pre-OTA commit/push sequence.

Upload wrappers require `--device <target>` and reject `--no-build` for the paired
route to avoid stale artifacts. `--clean-stage` cannot wipe the persistent sender
identity directory. Their local paths/auth defaults remain ignored workstation
configuration; the portable client above is tracked.

Use an authenticated, private sender endpoint; never expose an unauthenticated
dashboard publicly or disable its authentication. The auth JSON contains the
sender dashboard's credentials or session token, is mode 0600 in a private
directory, and must never be committed. `ESPHOME_BUILDER_TOKEN` can instead carry
a private sender session token. The client needs `websockets` (provided by the
ESPHome environment); the sender needs Device Builder and ESPHome bundle support.

## Documentation parity runbook

1. Update [`docs/CHANGELOG.md`](https://github.com/the-butterfry/spectra-ls/blob/main/docs/CHANGELOG.md).
2. Update affected roadmap docs:
   - [`docs/roadmap/v-next-NOTES.md`](https://github.com/the-butterfry/spectra-ls/blob/main/docs/roadmap/v-next-NOTES.md)
   - [`docs/roadmap/CUSTOM-COMPONENT-ROADMAP.md`](https://github.com/the-butterfry/spectra-ls/blob/main/docs/roadmap/CUSTOM-COMPONENT-ROADMAP.md)
3. Update changed wiki pages under [`docs/wiki/`](https://github.com/the-butterfry/spectra-ls/tree/main/docs/wiki).
4. Update [`README.md`](https://github.com/the-butterfry/spectra-ls/blob/main/README.md) if user-facing behavior/workflow changed.
5. Run markdown/diagnostic checks.
6. Commit and push with a clear slice label.

Outcome: no mystery drift between README, roadmap, and wiki.

## Runtime-impacting change runbook

1. Edit runtime/package files.
2. Build/compile before commit.
3. If build fails, fix root cause and rebuild.
4. Commit and push checkpoint.
5. If deployment is requested or implied, run OTA upload.
6. Capture and report proof lines.

Required proof lines:

- build summary (pass/fail),
- upload summary (`OTA successful` or exact error),
- git sync summary (`HEAD` and `origin/main` short SHAs).

## Wiki sync failed (`Wiki Sync`) runbook

1. Check failing step in Actions run details.
2. If failure is **preflight wiki access**:
   - verify wiki is enabled,
   - verify wiki was initialized once from GitHub UI,
   - verify `WIKI_FINE_GRAINED_PAT` exists and has `Contents: Read and write`.
3. If failure is **sync/push**:
   - verify PAT repository selection includes this repo,
   - push a small change under [`docs/wiki/*`](https://github.com/the-butterfry/spectra-ls/tree/main/docs/wiki) and rerun.
4. Confirm the `Sync docs/wiki to GitHub Wiki` step is green.

Quick triage cheatsheet:

- If clone of `<repo>.wiki.git` fails: wiki is disabled/uninitialized or token cannot read it.
- If push fails with auth error: token scope/target repo is wrong.

## Bug intake to execution runbook

1. Validate issue has deterministic repro + impact.
2. Apply labels (`type`, `area`, `priority`).
3. Add issue to project board with `Status`, `Area`, `Track`, `Priority`.
4. Move to implementation only after scope is clear.
5. Require PR evidence + docs parity before merge.

## Proof required in status updates

- Build result (success/failure summary)
- OTA result (`OTA successful` or exact failure)
- Git sync evidence (`HEAD` and `origin/main` SHAs)

If one is missing, the slice is not complete.

## Recovery and rollback expectations

- Keep change sets small and reversible.
- Document rollback plan in PRs for behavior/contract modifications.

## Operational references

- [Install-on-Your-Own-HA.md](Install-on-Your-Own-HA)
- [Welcome-README-and-Bug-Workflow.md](Welcome-README-and-Bug-Workflow)
- [Discussions-and-Projects-Workflow.md](Discussions-and-Projects-Workflow)
