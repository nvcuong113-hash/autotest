# Platform Foundation Release Notes

## Implemented on feat/multi-system-e2e-platform

### Domain and tenancy
- Multi-system, module and environment topology contracts, with project-scoped composite keys to isolate identical system/module/environment IDs across projects.
- PostgreSQL workspace/project membership repository with project roles and scoped operations.
- System/module/environment registry writes with HTTPS and allowlisted-host checks.
- External secret references only; raw credentials are not accepted in topology.
- Additive schema for workspace, project, system, module, environment, profile and mapping version records.

### Requirement and test design
- Source-document metadata and immutable object reference storage.
- Versioned requirement keys with source-reference links.
- AI scenario design constrained to supplied requirement IDs and declared system/module pairs.
- Persistence methods for scenarios and versioned test cases with project-scoped traceability.
- Deterministic synthetic test-data generation and dataset persistence.
- Requirement coverage, uncovered requirement and orphan-case reporting.

### Application intelligence
- Application Profile draft/version persistence and approval gates.
- Page inventory with required observation evidence.
- Versioned semantic targets with explicit verification evidence.
- Workflow approval checks referenced UI targets against verified targets in approved profiles.

### Workflow and execution
- Workflow domain contracts, DAG validation and topological execution.
- Cross-system workflow execution with bounded concurrency, conditions, explicit test-data/step-output handoff and idempotent-only retry.
- Immutable workflow/profile version pinning and per-job environment connection snapshots.
- Durable per-step execution history (status, attempt, duration, message and output-key metadata); output values are deliberately not copied into execution logs.
- Asynchronous Playwright sessions with isolated browser contexts per system; UI adapter reuses the existing verified semantic target registry.
- REST API adapter with host allowlist, redirect blocking, secret references, response assertions and data-minimized outputs.
- Cross-system reconciliation adapter for exact, normalized, set and explicit numeric-tolerance comparisons.
- Pluggable message/event adapter for registered event readers (connector implementation is injected).
- Read-only database adapter with named query catalog, transaction read-only guard, statement timeout and explicit output-column projection.
- PostgreSQL durable job queue with SKIP LOCKED claiming, worker leases, heartbeat and job events.
- Worker and workflow-job handler with async adapter lifecycle cleanup.
- Defect creation/status persistence and evidence-referenced AI failure hypotheses.
- Traceability-driven regression selection and conservative QA release summary.

### Database and tests
- Additive migrations 0001 and 0002; existing legacy tables are not dropped or rewritten.
- Explicit opt-in versioned migration runner. Dry-run is the default.
- Tests cover topology, DAG, data handoff, retries, API/DB/UI guardrails, queue worker, scenario design, test data, quality gates, regression selection and AI evidence references.
- GitHub Actions on the latest branch head: CI PASS (compile + pytest).

## Not yet complete — do not treat this branch as production-ready

- The current Streamlit navigation and screens have not yet been connected to the new repository and workflow services.
- No live project, workspace, system or environment configuration has been migrated from the current pilot into platform_* records.
- Migrations have **not** been applied to Neon. No live database was modified.
- The queue and worker classes exist, but the separate Render worker service/bootstrap, worker deployment, health monitoring and per-system concurrency limits are not wired.
- Step executions are not yet durably materialized into platform_step_executions; job lifecycle and event records are persisted, while full step checkpoint/resume is outstanding.
- The async multi-system UI adapter is not yet wired into the existing synchronous Browser Runner HTTP endpoints.
- API adapter is REST only; SOAP and message/event broker adapters are outstanding.
- Evidence writer is injected; object-storage implementation, masking, retention and access controls are outstanding.
- Full CRUD/read screens, authenticated user identity integration, permission UI, test-plan UI, defect dashboard and quality dashboard are outstanding.
- Live SIT integration, real cross-system reconciliation fixtures, load tests, migration execution tests and security review remain required.

## Deployment boundary

Do not point the live Render UI at this branch yet. Do not apply the SQL migrations until a current Neon backup has been created and verified, schema review is complete, and the migration is tested against a disposable PostgreSQL database. Keep the existing feat/srs-autotest-mvp branch and live deployment unchanged until the integrated release passes its acceptance suite.
