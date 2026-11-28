# AutoTest Multi-System E2E Platform

AutoTest is a reusable QA platform for many projects, systems, modules and environments. OAP Meta / CCM is the first pilot, not a special case.

## Test levels
1. Test Case: one verifiable behavior.
2. Scenario: related test cases.
3. Business Workflow: dependent steps, roles, states and branches.
4. Cross-system E2E: one workflow across multiple systems with boundary data reconciliation.

## Architecture
- Requirement Intelligence: document parsing, source evidence, rules and acceptance criteria.
- Test Design: scenarios, test cases, risk-based coverage and test data.
- Application Intelligence: systems, modules, environments, pages, components and verified semantic targets.
- Workflow Orchestration: dependency graph, conditional steps, concurrency, checkpoint events and idempotent retries.
- Execution Adapters: Playwright UI, REST/SOAP API, read-only database validation and message/event inspection.
- Quality Intelligence: evidence, defects, root-cause hypotheses and regression impact.
- Shared services: PostgreSQL metadata, object storage, secrets provider, worker queue, audit and versioning.

## Safety invariants
- AI workflow output is a draft until reviewed.
- AI may only reference declared systems/modules and approved semantic UI targets.
- Never embed secrets in workflow definitions or logs.
- Remote environments require HTTPS and explicit allowed-host validation.
- Automatic retry is permitted only for explicitly idempotent operations.
- A skipped dependent step is not a pass.
- Cross-system PASS requires mandatory assertions and data comparisons.
- Browser execution uses authorized non-production environments and dedicated test identities.

## Current implementation boundary
The new platform package introduces reusable domain contracts, topology validation, workflow DAG execution, requirement traceability and guarded AI workflow drafting. The legacy UI, Browser Runner and existing Neon tables remain untouched until integration and migration tests pass.

The PostgreSQL migration is additive and uses platform_* tables. Apply it only after backup and explicit review.

## Delivery workstreams
1. Tenancy, systems/modules/environments, permissions, secret references and audit.
2. Requirement versioning, scenarios, test plans, test data and traceability.
3. Application Explorer, verified mapping, page/component inventory and change detection.
4. UI/API/database/message adapters, durable queue, worker leases, evidence and cross-system reconciliation.
5. Defect analytics, regression selection, dashboards and release gates.

## Production hardening
The initial in-process workflow engine is not a durable distributed queue. Production rollout requires persisted job events, worker leases/heartbeat, cancellation/resume, per-system concurrency, evidence masking/retention, SSRF controls and security review.
