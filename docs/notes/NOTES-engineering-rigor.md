<!-- Description: Engineering rigor baseline for custom-component migration decisions, contract inventory, and explicit tough-spot tracking. -->
<!-- Version: 2026.12.29.3 -->
<!-- Last updated: 2026-12-29 -->

# NOTES — Engineering Rigor Baseline

## Intent (non-negotiable)

### Remote label-lighting inventory (2026-12-29)

- Rapid input evidence: per-step whole-group report waits filled the HA queue.
  Mitigate with fixed-window 250ms firmware batching and no ordinary step
  report barrier. Pulse/toggle remain serialized; never enlarge the queue to
  hide lag. Relative actions depend on HA's currently reported per-light
  brightness; very delayed integration state remains an explicit limitation.
  One response-aware firmware dispatcher waits for HA action acknowledgment
  before releasing accumulated turns; this bounds requests when service
  processing itself is slow. HA service response is not lamp acknowledgment.
- Firmware contracts: `remote_brightness_mode_active`, 30-second deadline,
  pending encoder delta, **Remote Control Mode**, **Remote Lighting Label**.
  Audio continues to use the existing component target-bound route packet.
- HA contract: `script.spectra_ls_remote_lighting` takes label, operation and
  signed step. Light-entity labels are resolved on every action; no static
  room/entity fallback. All four live `remote` label members are dimmable;
  only two advertise native flash, so use a serialized brightness pulse.
- Medium race risk: pulse restoration versus subsequent knob/external input.
  One queued script owns all remote lighting actions; restore only unchanged
  pulse targets and wait for state updates. High parser/response risk: malformed
  action/empty label blocks with notification; missing brightness/unavailable
  targets and delayed reports log warnings, never fabricate success.
- Per-light saturation is independent. Off negative steps stay off; positive
  steps may wake them. Off-state brightness presets not exposed by HA are
  unknown and cannot be promised restored. Mode transitions clear pending
  turns; no failed lighting command falls back to audio.
- Runtime remote/HA implemented; component routing checked unchanged, release
  unchanged. P1 audio authority unchanged; P2 label/actions tested; P3 TCP audio
  retained. Build/OTA and live pulse/step evidence required separately.

### Stale-paused OLED incident (2026-12-13)

- Inventory: `sensor.component_active_target` identifies the control carrier;
  `sensor.component_now_playing_entity` identifies the metadata origin.
  `sensor.component_now_playing_freshness_age` exposes `paused_stale_hidden`;
  AppleTV `media_position_updated_at` supplies its clock. The existing HA
  watchdog alone owns `homeassistant.reload_config_entry`.
- Observed: hours-old paused AppleTV metadata, playing Optical In carrier and
  `audio|blank`. One scoped integration reload restored real YouTube metadata
  and `audio|oled:Funky 7 Inchies...`; no firmware masking was required.
- Medium false-positive risk: Optical In can report playing while silent and
  legitimate pauses can last indefinitely. Require selected sole AppleTV,
  resolved app, known clock at least 900 seconds old, component paused
  suppression and a different playing passthrough carrier; classify suspicion,
  not verified playback. Keep sustained suspicion, budget and cooldown.
- Stale paused metadata is idle rather than healthy without that context; it
  cannot reset the breaker. Known clocks must postdate the recovery attempt.
  Do not add volatile age attributes that restart the unchanged-context timer.
- Runtime implemented in the watchdog; component existing policy checked,
  implemented unchanged; firmware consumer unchanged. Both version tracks
  reviewed, no component/ESP release bump. P1 upstream authority unchanged;
  P2 contract consumer parity preserved; P3 one recovery writer.
- Conflict review: no active competing AppleTV reload owner, app-only display
  override or removed preview-age force-idle symbol. Keep unrelated legacy
  migration contracts and local firmware edits out of this correction.
  Pyatv transport root cause remains unproven; do not claim a protocol fix.

### Remote corrective slice inventory (2026-12-11)

- Hardware correction: operator confirms no dedicated next-track button. The
  runtime had exposed GPIO7 as next-track and EXT1 wake; remove that phantom
  input. GPIO1 encoder press and GPIO2 phase retain their existing contract.
  Runtime implementation uploaded; component route/capability surfaces are
  unchanged and have no corresponding remote GPIO. Component version unchanged;
  P1 authority and P2 route contract unchanged; P3 phantom input retired.
- Consumer update: `sensor.spectra_ls_remote_control_packet` binds
  component `sensor.component_active_target`, `sensor.component_control_hosts`,
  `sensor.component_control_port` and the selected player's volume/mute. Remote
  direct volume/mute uses that packet and verifies the active target; unavailable
  values and offline HA block writes. High: the previous offline route could not
  establish current target or absolute state, so it is suspended, not silently
  emulated. High: a locally queued TCP command is not player confirmation and a
  queued command can still be in flight during a target transition. P1 component
  authority unchanged; P2 automated parity added and live route observed, physical
  and target-switch validation pending; P3 direct dispatch retained. Runtime
  implemented and uploaded; component checked/not applicable, release metadata
  unchanged.
- Before the route correction, the remote consumed `sensor.component_active_target`,
  but reads route hosts/port from main-system ESP exports and volume from a fixed
  media player. `custom_components/spectra_ls/sensor.py` exports component
  target, hosts, and port separately; `router.py` gates supported route capability.
  HA observations show the unprefixed main-system host/port unavailable while
  component route surfaces are present. Independent subscriptions and cached
  routes are not a coherent target-bound packet.
- High: fix target/route/volume coherence without changing the existing user's
  target and gain tuning or adding unverified fallbacks. High: TCP queue success
  is not delivery success and its recent-state table is shared across tasks.
  High: the initial firmware repeatedly reset from deep sleep with undefined wake
  cause. After configuring the separate C6 RTC-domain pull-ups, an EXT1 GPIO2 wake
  was recorded and a subsequent sleep lasted about 99 seconds before another
  GPIO2 wake; the operator reported turning the encoder during this test.
  Earlier firmware also configured GPIO7 based on an incorrect hardware
  assumption; its removal is uploaded. Encoder press and first-input
  control behavior remain unverified.
- Runtime sleep and action-guard corrections were uploaded; encoder wake was
  observed but button wake remains unverified. The target-bound packet and
  firmware consumer are tested and uploaded; physical and target-switch parity are open.
  Version review: runtime source advanced, component release unchanged. P1 route
  authority unchanged; P2 live parity open; P3 delivery confirmation remains open.

### AppleTV corrective slice inventory (2026-12-11)

- Final live evidence: a playing long YouTube video was forced idle by the accumulated 900-second preview-age guard, while projected playback was still before its known track end. Remove that proxy; maintain original idle/track-end safeguards. The watchdog can suspect a playing clock only beyond known duration plus 120 seconds, never simply from old event age. Runtime package/component implemented together; ESP consumer unchanged, already built/uploaded, source-version review recorded in changelog.
- Live evidence Plan Delta: component selected the WiiM carrier, whose upstream media player reported playing/Optical In; the sole AppleTV remained idle/YouTube/no metadata. Accept independently active passthrough carrier context as bounded suspicion for that sole AppleTV, not as playback proof. Do not extrapolate the source to multiple AppleTV entries.
- `packages/spectra_ls_hw_status.yaml`: one reload writer, `spectra_ls_monitor_appletv_integration_health`. `integration_entities('apple_tv')` and `config_entry_id()` select only AppleTV entries; the Music Assistant mirror is not a recovery target. Discovery ambiguity fails closed.
- `sensor.spectra_ls_appletv_health` reports healthy/idle/suspected_stall/unreachable/ambiguous/not_configured. `binary_sensor.spectra_ls_appletv_integration_unhealthy` preserves the existing health entity contract. Persistent attempt count, entry identity and timestamp live in `input_number.spectra_ls_appletv_recovery_attempts`, `input_text.spectra_ls_appletv_recovery_entry`, `input_datetime.spectra_ls_appletv_last_reload`; result telemetry is `input_text.spectra_ls_appletv_recovery_result`.
- `custom_components/spectra_ls/metadata_stack.py` owns display/blank metadata contracts; `esphome/spectra_ls_system/spectra-ls-peripherals.yaml` consumes them. App presence alone does not permit a display keepalive. Existing legitimate source/progress evidence remains supported.
- High severity: upstream idle + YouTube + no title/artist cannot distinguish a stalled transport from a genuinely idle app. Mitigation: selected app context only, sustained two-minute snapshot, three attempts, 15-minute global spacing, persistent notification, no automatic reset on idle. Medium severity: independent old cooldowns and Music Assistant reload targets are retired. No selector forcing, dual write or legacy revival.
- Runtime track implemented; component track implemented; version review complete for touched sources, release manifest unchanged for unreleased correction. P1 source stays AppleTV; P2 component/runtime metadata parity remains; P3 recovery writer consolidated in HA package.
- Remaining root-cause evidence gap: actual pyatv connection/exception diagnostics when the AppleTV entity stalls. Manual reload restoring playing/title metadata proves the upstream recovery boundary, not a particular AppleTV protocol bug. End-to-end success requires healthy upstream metadata and OLED output after activation, not merely valid YAML.

- No cowboy changes.
- No assumptions presented as fact.
- No install-specific hardcodes in tracked product logic.
- Discovery-first + capability-mapped behavior by default.
- If evidence is incomplete, say exactly what is missing and block risky progression.

## Phase-0 hardcode guard policy (active)

- New install-specific hardcoded entity IDs/private IP literals are blocked in active product logic paths.
- Guard scope: `custom_components/spectra_ls/**`, `packages/**`, `esphome/spectra_ls_system/**`.
- Enforcement path: CI workflow `Hardcode Guard` with changed-files audit script `bin/audit_hardcoded_entities.py`.
- Contract-safe prefixes are explicitly allowlisted in the audit script (for example `sensor.ma_*`, `sensor.component_*`, `sensor.spectra_ls_*`, `number.control_board_v2_*`).
- Exceptions are not silent: if a bounded exception is required, it must be documented in `docs/CHANGELOG.md` with rationale in the same slice.

## Residual exposure split + universal handler execution (required)

Use this split before mutating any residual literal findings:

- `acceptable historical/reference`: archive evidence snapshots, local-only historical debug payloads, and intentionally bounded local notes that are not active product defaults.
- `sanitize now`: active runbooks/roadmaps/governance docs and portable default examples that could propagate install-specific values.

Universal handlers (apply in every remaining phase):

- Add changelog-first entry with two-track disposition before sanitization edits.
- Replace install-specific host/IP literals with placeholders (`<ha_host>`, `<device_ip>`, `<wled_host_or_ip>`).
- Replace install-specific entity examples/defaults with contract-safe placeholders (`light.<target_light>`, `media_player.<target_player>`).
- Preserve behavior/contract meaning; mutate literals only.
- Record P1/P2/P3 impact check (`ownership reassignment` vs `portability/governance hardening`).

## Evidence boundary (explicit)

This note is based on repository-contract inventory and documented diagnostics.
Live HA runtime state can differ at any moment due to startup timing, integration reload order, or transient unavailable entities.

Required to close this gap before write-path changes:

1. fresh runtime parity template output,
2. fresh route-trace + contract-validation output,
3. explicit comparison against legacy source-of-truth surfaces.

## Current contract inventory baseline (ma_control_hub + spectra_ls)

Control-hub `.inc` files inventoried:

- `packages/ma_control_hub/input_select.inc`
- `packages/ma_control_hub/input_boolean.inc`
- `packages/ma_control_hub/input_number.inc`
- `packages/ma_control_hub/input_text.inc`
- `packages/ma_control_hub/rest.inc`
- `packages/ma_control_hub/rest_command.inc`
- `packages/ma_control_hub/script.inc`
- `packages/ma_control_hub/automation.inc`
- `packages/ma_control_hub/template.inc`

Component legacy surface mapping baseline:

- `sensor.ma_active_target`
- `sensor.ma_active_control_path`
- `binary_sensor.ma_active_control_capable`
- `sensor.ma_control_hosts`
- `sensor.ma_control_host`
- `sensor.ma_control_targets`
- `sensor.spectra_ls_rooms_json`
- `sensor.spectra_ls_rooms_raw`

Static contract inventory snapshot:

- Distinct referenced entity/service surfaces in `packages/ma_control_hub/*.inc`: **59**
- Key referenced surfaces include:
  - `sensor.ma_*` routing/meta/now-playing derivatives,
  - `sensor.spectra_ls_rooms_*` room-map sources,
  - `input_select.ma_active_target`,
  - `input_boolean.ma_control_fallback_enabled`,
  - `script.ma_update_target_options`, `script.ma_auto_select`.

## Tough spots (must be surfaced; not glossed)

1. **Selection loop risk (High)**
   - `ma_auto_select` and `state_changed`-driven automation activity can conflict with component write-path trials.
   - Mitigation: single-writer switch + correlation IDs + debounce + reentrancy guard required before P3-S01 enablement.

2. **Fallback ambiguity risk (Medium)**
   - Static fallback hosts/entities still exist and can hide discovery-routing regressions when enabled.
   - Mitigation: preserve explicit fallback-off default and validate both fallback-off and fallback-on behavior with separate evidence.

3. **Parser-shape risk (Medium)**
   - Broad dual-mode payload parsing (native object + string JSON) has high coupling and drift risk.
   - Mitigation: keep shape contract explicit and fail noisy in diagnostics when shape assumptions break.

4. **Authority boundary risk (High)**
   - Legacy template graph mixes routing + selection + metadata concerns; unsafe to hand off all at once.
   - Mitigation: enforce P3 sub-slices with routing-only first, then selection, metadata later.

5. **Ghost-broadcaster stale-playing risk (High)**
   - Some players can continue reporting `playing` while effectively stale (progress clock not moving), causing stale metadata to remain selected/displayed.
   - Mitigation: enforce dual-threshold freshness policy in runtime + component parity (`input_number.ma_meta_stale_s` for `playing` freshness, `input_number.ma_meta_paused_hide_s` for paused hold/hide), and publish explicit suppression reasons (`playing_stale_hidden`, `paused_stale_hidden`, `long_idle_stale_hidden`) for deterministic operator triage.

## P1/P2 validation checkpoint status

- P1-S01: validated as read-only parity slice (legacy source-of-truth retained).
- P2-S01/P2-S02: validated with deterministic diagnostics and closure template support.

Still required on every P3 trial:

- rerun parity templates and capture fresh outputs in-slice,
- verify no flapping and no mismatches before widening scope.

## Active rolling validation/test ledger (metadata stack)

The active metadata stack now uses a single deterministic closeout checklist:

- `docs/testing/raw/meta_stack_end_to_end_validation_checklist.md`

Required discipline for all remaining slices in this lane:

1. capture pre-change baseline,
2. capture in-change probe evidence,
3. capture stale-root-cause probe evidence when stale/ghost behavior appears,
4. capture post-change closeout proof (build + OTA + git sync).

Step-3 consolidated runtime assessment surface:

- `docs/testing/raw/meta_stack_step3_full_validation.jinja` (single DT render covering scheduler, metadata policy/suppression, stale-root-cause classification, and ESP UX gate checks).

No metadata-stack slice is considered complete without a recorded evidence packet row in that checklist.

## Active scoped execution ledger (file-level, no-miss contract)

Purpose: prevent implementation miss risk when naming/contracts are introduced in real files by keeping one explicit done/remaining file map.

### Slice-D metadata authority plan delta (2026-05-03)

- Authority trial gate contract is now **authority-satisfied** (legacy baseline **or** active component cutover), not legacy-only.
- Canonical cutover state fields are now expected in authority packet/service outputs:
  - `metadata_authority_owner`
  - `metadata_cutover_active`
- Metadata trial closeout evidence must include these two fields for every authority/cutover validation window.
- Metadata bridge closeout packets must include explicit checkpoint evidence from:
  - `cutover_proof.pre_window`
  - `cutover_proof.in_window`
  - `cutover_proof.post_window`
- Cutover-prep endpoint contract is now explicit and required in readiness packets:
  - `cutover_prep_validation.cutover_prep_complete`
  - `cutover_prep_validation.checks`
  - `cutover_prep_validation.blocking_reasons`

### MA authority-contract propagation scope

Completed (implemented in code):

- `custom_components/spectra_ls/const.py`
  - canonical MA authority mode/reason tokens centralized.
- `custom_components/spectra_ls/coordinator.py`
  - metadata-prep now emits tokenized `authority_mode`, `authority_gate_results`, and degraded-reason tokens.
- `custom_components/spectra_ls/diagnostics.py`
  - config-entry diagnostics now exports normalized `authority_contract` packet.
- `custom_components/spectra_ls/sensor.py`
  - shadow/control-center/meta-policy sensors now expose `authority_contract` attributes.
- `custom_components/spectra_ls/binary_sensor.py`
  - shadow control-capable binary sensor now exposes `authority_contract` attributes.

Completed (implemented in code, Slice A follow-up):

- `custom_components/spectra_ls/authority_contract.py`
  - shared packet-normalization helper added as canonical authority-contract builder.
- `custom_components/spectra_ls/services.yaml`
  - service-facing authority echo contract documented via `get_authority_contract`.
- `custom_components/spectra_ls/__init__.py`
  - response-capable `get_authority_contract` service added; optional metadata-prep refresh + packet echo implemented.
- `custom_components/spectra_ls/diagnostics.py` + `sensor.py` + `binary_sensor.py`
  - local authority-packet helper duplication removed; all surfaces now consume shared helper.

Execution rule (active):

- Any new authority/naming token added in code must be recorded here with exact file path and status (`completed`/`remaining`) in the same slice.

## Slice-A fabric file ownership integrity (required)

Purpose: prevent wrong-file patches and contract drift by forcing every data-fabric/authority edit through canonical file ownership boundaries.

### Canonical owner map (do not bypass)

- `custom_components/spectra_ls/authority_contract.py`
  - Owner for authority packet normalization/build shape (`authority_mode`, `authority_gate_results`, `authority_reasons`).
- `custom_components/spectra_ls/coordinator.py`
  - Owner for snapshot assembly, metadata-prep gate derivation, and authority diagnostics source fields.
- `custom_components/spectra_ls/diagnostics.py`
  - Owner for config-entry diagnostic export projection (must consume shared builder, no local packet shape forks).
- `custom_components/spectra_ls/sensor.py`
  - Owner for shadow/control-center attribute projection of authority packet.
- `custom_components/spectra_ls/binary_sensor.py`
  - Owner for binary-sensor authority projection attributes.
- `custom_components/spectra_ls/__init__.py`
  - Owner for authority-facing service lifecycle/wiring (registration, response-capability, unload cleanup).
- `custom_components/spectra_ls/services.yaml`
  - Owner for service contract schema/docs for authority retrieval endpoints.
- `custom_components/spectra_ls/const.py`
  - Owner for authority token constants and service-name constants.

### Required parity anchors (active)

- Runtime anchor: `packages/ma_control_hub/template.inc`
- Component anchor: `custom_components/spectra_ls/registry.py`

Rule: any behavior-visible authority/fabric slice must explicitly verify both anchors as `implemented`, `compatibility-shimmed`, or `deferred with rationale` in the same slice note/changelog.

### Anti-mispatch pre-edit checks (mandatory)

Before editing any fabric/authority behavior path:

1. identify changed field/contract,
2. route change to canonical owner file above,
3. confirm no parallel local helper/shape fork exists in projection files,
4. add/update changelog entry before functional edits,
5. record two-track disposition (runtime + component),
6. rerun parity review after fix iteration (parity → validate/debug/fix → parity).

### No-go conditions

- Introducing a second local authority-packet builder in projection files.
- Editing projection files (`diagnostics.py` / `sensor.py` / `binary_sensor.py`) without shared-owner alignment in `authority_contract.py` when shape changes.
- Service behavior change without synchronized update to `services.yaml` and `__init__.py` lifecycle handling.
- Token changes outside `const.py` without synchronized constant ownership review.

### Divergence handling

If strict lock-step ownership edits are not feasible in one slice, record explicit shim/defer rationale and impacted owner files in:

- `docs/CHANGELOG.md`, and
- this notes file under active execution ledger.

## Slice-B compact service/write-path integrity map (scheduler + metadata bridge)

Purpose: apply the same no-mispatch ownership rigor from Slice-A to the two highest-risk write lanes that drive behavior-visible handoff decisions.

### Lane 1 — Scheduler write path

Canonical owner files:

- `custom_components/spectra_ls/coordinator.py`
  - Owner for scheduler decision payload, candidate ranking context, guarded apply gating, and write attempt audit fields.
- `custom_components/spectra_ls/registry.py`
  - Owner for target/host/control-capable capability feed used by scheduler ranking and eligibility.
- `custom_components/spectra_ls/const.py`
  - Owner for scheduler status/action constants and write-control key names.
- `custom_components/spectra_ls/__init__.py`
  - Owner for scheduler service wiring and call lifecycle behavior.
- `custom_components/spectra_ls/services.yaml`
  - Owner for scheduler service contract schema/docs (inputs/outputs and dry-run semantics).

Allowed mutation boundary:

- Selection/ranking/apply behavior changes must start in `coordinator.py` and only propagate through service contracts/constants after owner alignment.
- Registry capability-shape changes that influence scheduler eligibility must be declared in `registry.py` first, then consumed in scheduler logic.

### Lane 2 — Metadata bridge write path

Canonical owner files:

- `custom_components/spectra_ls/coordinator.py`
  - Owner for metadata bridge stage orchestration, readiness gates, and bridge trial diagnostics payload.
- `custom_components/spectra_ls/__init__.py`
  - Owner for metadata bridge service invocation lifecycle and runtime dispatch handoff hooks.
- `custom_components/spectra_ls/services.yaml`
  - Owner for metadata bridge/validation service schema and dry-run/write semantics.
- `custom_components/spectra_ls/const.py`
  - Owner for metadata-bridge status/reason constants and write-control key names.
- `packages/ma_control_hub/script.inc`
  - Runtime owner for legacy-compatible metadata provider refresh dispatch path consumed by bridge-trigger compatibility behavior.

Allowed mutation boundary:

- Bridge-stage behavior, verdicting, and gate reasons are owned by `coordinator.py`; avoid ad-hoc stage mutation in service wiring files.
- Runtime dispatch compatibility behavior is owned by `packages/ma_control_hub/script.inc`; component bridge changes must not silently fork runtime dispatch semantics.

### Slice-B anti-mispatch preflight (mandatory)

Before scheduler/metadata bridge behavior edits:

1. classify lane (`scheduler` or `metadata_bridge`),
2. identify canonical owner file for the intended mutation,
3. confirm constants/service schema parity when behavior contract changes,
4. verify runtime parity anchor check outcome (`packages/ma_control_hub/template.inc`) and component parity anchor (`custom_components/spectra_ls/registry.py`),
5. update `docs/CHANGELOG.md` before functional edits,
6. record two-track disposition (`implemented` / `compatibility-shimmed` / `deferred with rationale`).

### Slice-B no-go conditions

- Scheduler decision/apply behavior changed outside `coordinator.py` without corresponding owner-file alignment.
- Metadata bridge stage semantics changed in service wiring/docs files without synchronized `coordinator.py` stage logic update.
- Bridge-trigger runtime dispatch assumptions changed without explicit runtime owner review in `packages/ma_control_hub/script.inc`.
- Behavior-visible lane edits merged without explicit two-track disposition and changelog note.

## Slice-C quick owner matrix (scheduler + metadata bridge)

Purpose: provide a one-screen execution matrix for rapid owner routing during active slices.

| Lane | Change intent | Edit here (owner) | Do not fork here | Required paired review |
| --- | --- | --- | --- | --- |
| Scheduler | candidate scoring / selected target / apply verdict | `custom_components/spectra_ls/coordinator.py` | ad-hoc scheduler logic in `sensor.py`, `diagnostics.py`, or docs-only schema files | `const.py`, `services.yaml`, `__init__.py` |
| Scheduler | capability eligibility inputs (`control_capable`, host/path readiness) | `custom_components/spectra_ls/registry.py` | local eligibility patches in service handlers | `coordinator.py` |
| Metadata bridge | stage flow, readiness gates, bridge verdict reasons | `custom_components/spectra_ls/coordinator.py` | bridge-stage rewrites inside `services.yaml` or caller wrappers | `const.py`, `__init__.py` |
| Metadata bridge | service call schema and response contract | `custom_components/spectra_ls/services.yaml` | hidden service-shape drift in coordinator payload-only changes | `__init__.py`, `coordinator.py` |
| Metadata bridge | runtime provider dispatch compatibility handoff | `packages/ma_control_hub/script.inc` | component-only shadow dispatch forks | `custom_components/spectra_ls/__init__.py`, `coordinator.py` |

Quick rule: if the intended behavior changes and the owner column is untouched, treat as no-go until routed to the canonical owner file.

## Slice-C enforcement micro-checklist (scheduler + metadata bridge)

Purpose: convert the quick owner matrix into a repeatable preflight/PR checklist so lane edits are merge-ready and auditable.

### Preflight (must pass before behavior edits)

- [ ] Lane identified: `scheduler` or `metadata_bridge`.
- [ ] Canonical owner file selected from Slice-C quick owner matrix.
- [ ] `Do not fork` boundary reviewed and acknowledged.
- [ ] Paired-review files identified and touched/reviewed as required.
- [ ] Changelog-first update completed (`docs/CHANGELOG.md`).

### PR readiness (must pass before merge)

- [ ] Two-track disposition recorded (`runtime`, `component`) as `implemented` / `compatibility-shimmed` / `deferred with rationale`.
- [ ] Runtime parity anchor status recorded (`packages/ma_control_hub/template.inc`).
- [ ] Component parity anchor status recorded (`custom_components/spectra_ls/registry.py`).
- [ ] No-go checks passed (no owner bypass, no silent service/schema drift, no runtime bridge dispatch fork).
- [ ] Roadmap parity sync complete (`docs/roadmap/v-next-NOTES.md` + `docs/roadmap/CUSTOM-COMPONENT-ROADMAP.md`).

Ready-to-paste enforcement line:

`Slice-C enforcement: owner route confirmed, paired-review complete, no-go checks clear, two-track disposition recorded.`
