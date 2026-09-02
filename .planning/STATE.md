---
gsd_state_version: 1.0
milestone: v1.0
milestone_name: milestone
status: executing
stopped_at: Completed 07-04-PLAN.md
last_updated: "2026-09-03T00:00:00.000+08:00"
last_activity: 2026-09-03 -- Completed quick task 260903-0k3: ported the LLM reporting pipeline to repository-root llm_reporting_harness
progress:
  total_phases: 7
  completed_phases: 6
  total_plans: 17
  completed_plans: 16
  percent: 94
---

# Project State

## Project Reference

See: .planning/PROJECT.md (updated 2026-03-28)

**Core value:** The LLM must never fabricate findings. Every extracted finding must trace to the radiologist's draft input.
**Current focus:** Phase 07 — replace-ggwave-with-minimodem-both-sides

## Current Position

Phase: 07 (replace-ggwave-with-minimodem-both-sides) — ROUND TRIP VALIDATED
Plan: 5 of 5
Status: minimodem cutover functionally validated end-to-end (wired UCA202, 1200 baud, RECV_OK both ends, 2026-06-25). Wave-4 follow-ups (corruption/baud-sweep tests, retire ggwave DLLs, re-enable compression) outstanding but non-blocking.
Last activity: 2026-09-03 -- Completed quick task 260903-0k3: ported the LLM reporting pipeline to repository-root llm_reporting_harness

Progress: [█████████░] 97%

## Performance Metrics

**Velocity:**

- Total plans completed: 0
- Average duration: -
- Total execution time: 0 hours

**By Phase:**

| Phase | Plans | Total | Avg/Plan |
|-------|-------|-------|----------|
| - | - | - | - |

**Recent Trend:**

- Last 5 plans: -
- Trend: -

*Updated after each plan completion*
| Phase 01 P01 | 2min | 2 tasks | 2 files |
| Phase 01 P02 | 2min | 2 tasks | 4 files |
| Phase 02 P01 | 4min | 3 tasks | 13 files |
| Phase 02 P02 | 3min | 2 tasks | 5 files |
| Phase 03 P01 | 2min | 2 tasks | 3 files |
| Phase 03 P02 | 3min | 2 tasks | 3 files |
| Phase 04 P01 | 8min | 3 tasks | 14 files |
| Phase 04 P02 | 2min | 1 tasks | 1 files |
| Phase 05 P01 | 5min | 3 tasks | 11 files |
| Phase 05 P02 | 4min | 2 tasks | 4 files |
| Phase 06 P01 | 4min | 3 tasks | 4 files |
| Phase 06 P02 | 3min | 2 tasks | 6 files |
| Phase 07 P01 | 20min | 3 tasks | 19 files |
| Phase 07 P02 | 40min | 3 tasks | 6 files |
| Phase 07 P03 | 25min | 2 tasks | 5 files |
| Phase 07 P04 | 7min | 2 tasks | 6 files |

## Accumulated Context

### Decisions

Decisions are logged in PROJECT.md Key Decisions table.
Recent decisions affecting current work:

- Roadmap: 6 phases derived from 28 requirements at standard granularity
- Roadmap: Renderer flags (TMPL-04/05/06/10) assigned to Phase 4 (behavior), schema definitions (TMPL-01-03/07-09) to Phase 1 (structure)
- [Phase 01]: All Pydantic models use ConfigDict(extra=forbid) for strict YAML key validation
- [Phase 01]: Test fixture uses 4 fields, 1 group, 1 measurement, 1 sex-dependent field per D-31 as reference implementation
- [Phase 02]: Backward-compat shim in template_schema.py preserves all existing import paths
- [Phase 02]: Standalone import test checks source code for audio imports rather than sys.modules
- [Phase 02]: Standalone import test checks source code for audio imports rather than sys.modules
- [Phase 03]: optional: bool = False added to FieldDefinition -- optional fields silently omitted when blank
- [Phase 03]: CT AP template established as reference pattern with 18 craniocaudal fields, sex-dependent pelvis, and clinical guidance
- [Phase 03]: US HBS measurement placeholders appear in both frontmatter normal text and body for test compatibility and render-time access
- [Phase 03]: CT AP structured variant uses markdown table for organ status with Key/Other Findings subsections
- [Phase 04]: TABLE_ROW_PATTERN anchored with ^ and re.MULTILINE to prevent cross-line captures from separator rows
- [Phase 04]: Two-pass substitution pattern: field/technique first, then measurements for normal text containing measurement placeholders
- [Phase 04]: Parametrized cross-template tests for guidance stripping and header conversion
- [Phase 05]: validate_fields_nonempty converted to model_validator for conditional empty-fields check on composites
- [Phase 05]: Body placeholder validation deferred to compose_template() for composites (Pitfall 5)
- [Phase 05]: Composed schema sets composable_from=None to indicate resolved state
- [Phase 05]: CT TAP body uses ### subheadings for anatomical section separation
- [Phase 05]: Two-pass registry loading: bases first, composites second via compose_template()
- [Phase 06]: Module-level imports for template system in pipeline.py (safe, no circular dependency)
- [Phase 06]: Sex inference from findings keys (prostate->male, uterus/ovaries->female)
- [Phase 06]: PIPELINE_MODE env var defaults to test for backward compatibility
- [Phase 06]: Golden files generated from actual pipeline output then committed as reference
- [Phase 06]: Snapshot comparison uses strip + CRLF->LF normalization for cross-platform compatibility
- [Phase 07]: RX thread uses pthreads (portable to Linux .so); one mutex guards all queue access (Pitfall 7)
- [Phase 07]: Half-duplex read-and-discard during TX via is_transmitting flag (Pitfall 3)
- [Phase 07]: -UNDEBUG forced on DLL+loopback — vendored tone generator emits the audio write inside assert(); NDEBUG stripped it so TX emitted silence (Rule 1 bug)
- [Phase 07]: CRC32 over UTF-8 bytes of ct; vectors 0xCBF43926 + 0xBF16E982 baked identically into Python+AHK tests
- [Phase 07]: AHK ChunkMessage now emits a single newline-framed frame (ci=0, cc=1) with crc=Crc32Str(ct); legacy split renamed to dormant ChunkMessageSplit; MainLoop call site unchanged
- [Phase 07]: AHK receive verifies CRC before surfacing; mismatch -> discard + full-message retransmit (ci=[0]), never displays a corrupt report (medico-legal)
- [Phase 07]: BAUD_RATE global (default 1200) in config.ahk passed to minimodem_simple_init; old protocol-id arg is now baud
- [Phase 07]: AHK CRC compared numerically ((received+0) != expected) and retx frames newline-terminated to match wrapper framing (deviations, Rules 2+3)
- [Phase 07]: Python lib/minimodem.py ctypes binding sets explicit restype/argtypes on all 12 exports; receive() uses a sized create_string_buffer (Security: signature mismatch -> memory corruption)
- [Phase 07]: backend.py transport swapped to minimodem (no ggwave/pyaudio); --baud (default 1200) replaces -p/--protocol; receive loop sleeps ~10ms between empty polls (no busy-spin); pipeline call UNCHANGED
- [Phase 07]: Binding searches BOTH libminimodem_simple.so and minimodem_simple.so (CMake PREFIX "" emits minimodem_simple.so) (Rule 1 bug)
- [Phase 07]: A7 -- removing -p/--protocol breaks any external Pi service unit invoking it; flagged in code + startup log (cannot verify from repo)

### Roadmap Evolution

- Phase 7 added: Replace ggwave with minimodem (both sides) — design spec at docs/superpowers/specs/2026-06-17-minimodem-transport-design.md

### Pending Todos

- [Phase 7 follow-up] Remaining Wave-4 / Plan 07-05 validation: CRC + induced-corruption retransmit test; baud sweep (1200/4800/9600 — higher likely viable on the wire); then retire AHK/ggwave_simple.dll + AHK/SDL2.dll (cutover proven). Non-blocking; round trip already works.
- [Phase 7 follow-up] Re-enable compression (LZNT1 + Base62), gated behind an AHK↔Python cross-impl round-trip check (agreed: first step after round-trip validation).
- [Phase 7 bug] Fix the `-1`→`plughw:-1,0` Linux device bug in minimodem_simple.c (deviceId<0 should pass NULL → ALSA "default"); currently must pass explicit `-i/-o` indices.
- [Phase 7 / future] Audio source auto-recognition + level calibration — auto-detect the correct USB audio interface on both ends and run a tone/preamble calibration handshake to self-tune TX volume / RX gain, instead of manual device selection + alsamixer/Windows-volume setup. (Surfaced during Pi bring-up: capture was silent until the ALSA capture channel was unmuted/armed.) See docs/superpowers/specs/2026-06-17-minimodem-transport-design.md "Out of scope / v2".
- [Phase 7 / future] Stereo-aware wrapper option (use one explicit channel) so single-RCA-per-run cabling works; today a mono stream over the stereo UCA202 requires BOTH channels wired. See documentation/testing-audio.md.

### Quick Tasks Completed

| # | Description | Date | Commit | Directory |
|---|-------------|------|--------|-----------|
| 260626-wf6 | Remove ggwave/quiet references from AHK frontend and Python backend | 2026-06-26 | fb0664c | [260626-wf6-remove-ggwave-quiet-references-from-ahk-](.planning/quick/260626-wf6-remove-ggwave-quiet-references-from-ahk-/) |
| 260709-tsm | Document the data-over-minimodem protocol into protocol.md with a review | 2026-07-09 | acafef9 | [260709-tsm-document-the-data-over-minimodem-protoco](.planning/quick/260709-tsm-document-the-data-over-minimodem-protoco/) |
| 260709-ua2 | Spec v1.1 protocol revision in protocol.md: size fix, compression, FDD full duplex, src field, ACK, retry cap | 2026-07-09 | 20670e3 | [260709-ua2-spec-v1-1-protocol-revision-in-protocol-](.planning/quick/260709-ua2-spec-v1-1-protocol-revision-in-protocol-/) |
| 260903-0k3 | Port python-backend/llm_reporting to repository-root llm_reporting_harness, preserving behavior and updating imports/tests | 2026-09-03 | fe39806 | [260903-0k3-port-python-backend-llm-reporting-to-rep](./quick/260903-0k3-port-python-backend-llm-reporting-to-rep/) |

### Blockers/Concerns

- Research flagged LLM hallucination risk (8-15% in medical contexts) -- mitigated by __NOT_DOCUMENTED__ default and constrained output
- interpolate_normal must default OFF -- "not mentioned" is not "evaluated and normal"
- Placeholder syntax decision needed early (Phase 1): {field_name} vs custom delimiter to avoid markdown conflicts

## Session Continuity

Last session: 2026-06-17T04:30:00.000Z
Stopped at: Completed 07-04-PLAN.md
Resume file: None
