# Platform Foundation Release Notes

## Implemented on feat/multi-system-e2e-platform

### Domain and tenancy
- Multi-system, module and environment topology contracts, with project-scoped composite keys to isolate identical system/module/environment IDs across projects.
- PostgreSQL workspace/project membership repository with project roles and scoped operations.
- System/module/environment registry writes with HTTPS and allowlisted-host checks.
- External secret references only; raw credentials are not accepted in topology.
- Additive schema for workspace, project, system, module, environment, profile and mapping version records.
- Authenticated Streamlit workspace with OIDC actor identity, bootstrap owner, project membership management and project-scoped read/write operations.

### Requirement and test design
- Source-document metadata and immutable object reference storage.
- Versioned requirement keys with source-reference links.
- AI scenario design constrained to supplied requirement IDs and declared system/module pairs.
- Persistence methods for scenarios and versioned test cases with project-scoped traceability.
- Streamlit screens to import legacy Requirements as drafts, approve them, generate/save AI Scenario drafts and create linked Test Cases.
- Deterministic synthetic test-data generation and dataset persistence.
- Requirement coverage, uncovered requirement and orphan-case reporting.

### Application intelligence
- Application Profile draft/version persistence and approval gates.
- Page inventory with required observation evidence.
- Versioned semantic targets with explicit verification evidence.
- Workflow approval checks referenced UI targets against verified targets in approved profiles.
- Streamlit Application Profile management for page evidence, semantic locator drafts, reviewer verification and approval.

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
- Separate Render platform-worker Web Service, health endpoint, queue poller, lease reaper and dedicated Playwright container; per-system UI actions are serialized to avoid shared-page races.
- Streamlit Workflow Studio, approved workflow queueing, job/step history and a conservative quality view.
- Defect creation/status persistence and evidence-referenced AI failure hypotheses.
- Traceability-driven regression selection and conservative QA release summary.

### Database and tests
- Additive migrations 0001, 0002 and 0003; existing legacy tables are not dropped or rewritten.
- Explicit opt-in versioned migration runner. Dry-run is the default.
- Tests cover topology, DAG, data handoff, retries, API/DB/UI guardrails, queue worker, scenario design, test data, quality gates, regression selection and AI evidence references.
- GitHub Actions on head bda73915186e7e10a224b0e2ef0a532c5e013778: compile PASS and 109 pytest tests PASS.

## Not yet complete — do not treat this branch as production-ready

- No platform migration has been applied to Neon. The migration runner is opt-in; live data has not been changed.
- The Render UI staging service and platform worker service have not been created/deployed. A Render worker Blueprint and step-by-step rollout guide are included.
- OIDC provider credentials, redirect URI and the bootstrap owner email must be configured in Render before the platform tab can be enabled.
- Existing live projects, OAP Meta application profiles, environment connections and secrets have not been migrated into platform_* records.
- The new platform worker uses its own isolated Playwright runtime; the existing synchronous Browser Runner HTTP endpoints remain dedicated to the legacy MVP and are not called by the new workflow worker.
- Message/Event adapter is an extension point only; no Kafka/RabbitMQ or bank event connector is configured, so message steps remain BLOCKED.
- API adapter is REST only; SOAP and broker-specific adapters remain outstanding.
- Object-storage evidence writer, masking, retention and evidence access controls are not implemented.
- Quality history intentionally reports INCOMPLETE until requirement coverage is loaded into its release-gate calculation. Defect CRUD/dashboard, dataset UI, test-plan UI and complete coverage dashboard remain outstanding.
- No live SIT cross-system fixture, disposable-PostgreSQL migration test, load test or independent security review has been completed.

## Deployment boundary

Do not point the live Render UI at this branch yet. Do not apply the SQL migrations until a current Neon backup has been created and verified, schema review is complete, and the migration is tested against a disposable PostgreSQL database. Keep the existing feat/srs-autotest-mvp branch and live deployment unchanged until the integrated release passes its acceptance suite.
