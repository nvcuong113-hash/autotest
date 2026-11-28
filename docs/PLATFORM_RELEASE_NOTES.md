# Platform Foundation Release Notes

## Added on feat/multi-system-e2e-platform
- Platform-level domain contracts for workflows, execution statuses and step results.
- Multi-system/module/environment topology validation.
- Dependency graph validation and topological execution layers.
- In-process workflow engine with bounded concurrency, data handoff, conditions and idempotent-only retry.
- REST API adapter with environment host allowlist and write-operation opt-in.
- Read-only database adapter limited to pre-reviewed named SELECT/CTE queries.
- Semantic Playwright UI adapter that requires an injected verified-target resolver.
- Requirement coverage reporting for uncovered requirements and orphan cases.
- Guarded Gemini workflow-draft function that validates system/module and approved UI target references.
- Additive Postgres schema for multi-system platform entities.

## Not yet complete
This branch is a platform foundation, not yet the full integrated product. The legacy Streamlit navigation is not yet wired to the new services. The Postgres migration has not been applied. Existing Browser Runner endpoints are not yet adapted to the new UI adapter. A durable distributed queue, worker leases, cancellation/resume, message broker adapter, evidence object storage, defect lifecycle, regression impact engine, and complete CRUD screens remain in the delivery backlog.

## Deployment boundary
Do not connect this branch to the live Render service until integrated UI/Runner work, migration review, security review and CI verification are complete. Existing Neon tables are not altered by the SQL file until it is explicitly applied.
