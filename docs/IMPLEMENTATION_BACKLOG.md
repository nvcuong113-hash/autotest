# Multi-System E2E Platform — Delivery Backlog

This is one integrated product program. Workstreams may be developed in parallel, but the platform is accepted as one coherent release. Do not deploy a partially integrated branch to the live Render service.

## WS1 — Tenancy and platform administration
- [ ] Workspace/project/system/module/environment CRUD.
- [ ] Project membership, roles, permission checks and audit.
- [ ] Secret-provider interface; persist secret references only.
- [ ] Environment connection test, host allowlist and profile versioning.
- [ ] Apply additive Postgres migration only after Neon backup and review.
- [ ] Add migration runner, schema version check and rollback procedure.

## WS2 — Requirement intelligence and test design
- [ ] Source document storage and immutable references.
- [ ] Requirement versioning and document change comparison.
- [ ] Business rules, actors, preconditions and acceptance criteria as first-class fields.
- [ ] Scenario, Test Plan and Test Suite lifecycle.
- [ ] Equivalence partitioning, boundary analysis, decision tables, state transitions, pairwise, negative and authorization cases.
- [ ] Test data sets, generation, masking, relationships and cleanup policy.
- [ ] Requirement-to-scenario-to-case-to-execution traceability and coverage gates.

## WS3 — Application intelligence
- [ ] Multi-system and multi-module Application Explorer.
- [ ] Route/page/component/element inventory with provenance and timestamps.
- [ ] UI, API and database capability discovery.
- [ ] Semantic target suggestions backed by DOM/visual evidence.
- [ ] Human verification, locator health checks and mapping version history.
- [ ] Application change detection and mapping impact assessment.

## WS4 — Orchestration and execution
- [ ] Durable job queue, worker leases, heartbeat, cancellation, resume and dead-letter handling.
- [ ] Per-environment and per-system concurrency limits.
- [ ] Playwright UI adapter integrated with the existing Browser Runner and verified profile targets.
- [ ] REST/SOAP API adapter with contracts, schemas, auth references and redirect/host protections.
- [ ] Read-only SQL adapter with allowlisted parameterized queries and database-side read-only role.
- [ ] Message/event adapter when test infrastructure exposes a supported interface.
- [ ] DAG branches, loops, explicit data handoff, checkpoints and safe compensation.
- [ ] Idempotency keys and execution deduplication.
- [ ] Evidence object storage, masking, retention and access controls.
- [ ] Cross-system boundary reconciliation and data lineage.

## WS5 — Quality intelligence
- [ ] Failure taxonomy: product, data, environment, test design, locator, timeout and flaky.
- [ ] Evidence-grounded AI root-cause suggestions with artifact references and confidence.
- [ ] Regression impact graph from requirement/system/module/profile changes.
- [ ] Flakiness analysis separate from genuine defects.
- [ ] Quality dashboards, exports and trends.
- [ ] Release gates driven by coverage and severity-weighted outcomes.

## Platform hardening and acceptance
- [ ] Migration tests against PostgreSQL and SQLite test databases.
- [ ] Adapter contract tests and non-production end-to-end fixtures.
- [ ] Queue throughput, worker memory and parallel-run load tests.
- [ ] Security tests for SSRF, redirects, secrets, tenant isolation, authorization and evidence masking.
- [ ] Backup/restore and worker crash/recovery drills.
- [ ] Multi-project isolation, multi-system workflow and cross-system data reconciliation pass.
- [ ] Existing legacy AutoTest test suites and live pilot data remain intact.
- [ ] CI compile, unit, adapter-contract, migration and integration suites pass.
