# Multi-System E2E Platform — Delivery Backlog

This is one integrated product program. Workstreams may be developed in parallel, but the platform is accepted as one coherent release. Do not deploy a partially integrated branch to the live Render service.

## WS1 — Tenancy and platform administration
- [x] Workspace bootstrap, project selection, system/module/environment registration UI.
- [x] Project membership, roles and project-scoped permission checks; audit-event schema exists (full audit event coverage remains).
- [x] Render environment secret references; persist references only, not values.
- [x] HTTPS host allowlist and versioned Application Profiles; active connection test remains.
- [ ] Apply additive Postgres migrations only after Neon backup and review (not applied to live Neon).
- [x] Explicit opt-in migration runner and schema version checks; automated rollback remains.

## WS2 — Requirement intelligence and test design
- [ ] Source document storage and immutable references.
- [x] Requirement versioning and source-reference metadata; document change comparison remains.
- [x] Business rules, actors and acceptance criteria persisted with Requirement versions.
- [x] AI Scenario drafts and Scenario/Test Case persistence with traceability; Test Plan/Test Suite lifecycle remains.
- [ ] Equivalence partitioning, boundary analysis, decision tables, state transitions, pairwise, negative and authorization cases.
- [x] Deterministic synthetic test-data generation and dataset persistence; UI, masking, relationships and cleanup policy remain.
- [x] Requirement-to-scenario-to-case links; full execution coverage gate remains.

## WS3 — Application intelligence
- [ ] Multi-system and multi-module Application Explorer.
- [x] Manual page inventory with observation evidence and versioned semantic targets; automated component discovery/provenance timestamps remain.
- [ ] UI, API and database capability discovery.
- [ ] Semantic target suggestions backed by DOM/visual evidence.
- [x] Human reviewer verification, locator evidence and mapping version history; automated locator health checks remain.
- [ ] Application change detection and mapping impact assessment.

## WS4 — Orchestration and execution
- [x] PostgreSQL durable queue, worker leases, heartbeat, job events and step history; cancellation/resume/dead-letter handling remain.
- [ ] Per-environment concurrency quotas and distributed per-system concurrency limits (UI actions are serialized per system within a job).
- [x] Async Playwright UI adapter integrated with the new isolated platform worker and verified profile targets; existing synchronous Browser Runner remains unchanged.
- [x] REST API adapter with auth references and redirect/host protections; SOAP/contracts/schema registry remain.
- [x] Read-only SQL adapter with named parameterized query catalog and database-side read-only transaction.
- [x] Message/event adapter extension point; actual broker connector remains unconfigured and message steps stay BLOCKED.
- [x] DAG dependencies, conditions and explicit data handoff; loops, checkpoints and safe compensation remain.
- [x] Idempotency keys and execution deduplication.
- [ ] Evidence object storage, masking, retention and access controls.
- [x] Cross-system data reconciliation adapter; full lineage remains.

## WS5 — Quality intelligence
- [ ] Failure taxonomy: product, data, environment, test design, locator, timeout and flaky.
- [ ] Evidence-grounded AI root-cause suggestions with artifact references and confidence.
- [ ] Regression impact graph from requirement/system/module/profile changes.
- [ ] Flakiness analysis separate from genuine defects.
- [ ] Complete quality dashboards, exports and trends (job/step history view exists).
- [x] Conservative release gate logic; requirement coverage integration remains and the UI deliberately stays INCOMPLETE until loaded.

## Platform hardening and acceptance
- [ ] Migration tests against disposable PostgreSQL and SQLite test databases.
- [x] Adapter unit/contract tests; real non-production cross-system fixtures remain.
- [ ] Queue throughput, worker memory and parallel-run load tests.
- [ ] Security tests for SSRF, redirects, secrets, tenant isolation, authorization and evidence masking.
- [ ] Backup/restore and worker crash/recovery drills.
- [ ] Multi-project isolation, multi-system workflow and cross-system data reconciliation pass.
- [ ] Existing legacy AutoTest test suites and live pilot data remain intact.
- [x] CI compile + 109 unit/adapter tests pass on the latest platform branch head; migration and integration suites remain.
