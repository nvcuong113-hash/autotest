-- AutoTest multi-system platform schema (additive migration).
-- Existing legacy tables are not altered or dropped. Take a Neon backup first.

CREATE TABLE IF NOT EXISTS platform_schema_migrations (
    version TEXT PRIMARY KEY,
    applied_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS platform_workspaces (
    workspace_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS platform_projects (
    project_id TEXT PRIMARY KEY,
    workspace_id TEXT NOT NULL REFERENCES platform_workspaces(workspace_id),
    name TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'ACTIVE',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS platform_systems (
    project_id TEXT NOT NULL REFERENCES platform_projects(project_id),
    system_id TEXT NOT NULL,
    name TEXT NOT NULL,
    system_type TEXT NOT NULL DEFAULT 'WEB',
    profile_id TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (project_id, system_id)
);

CREATE TABLE IF NOT EXISTS platform_modules (
    project_id TEXT NOT NULL REFERENCES platform_projects(project_id),
    system_id TEXT NOT NULL,
    module_id TEXT NOT NULL,
    name TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (project_id, system_id, module_id),
    FOREIGN KEY (project_id, system_id) REFERENCES platform_systems(project_id, system_id)
);

CREATE TABLE IF NOT EXISTS platform_environments (
    project_id TEXT NOT NULL REFERENCES platform_projects(project_id),
    environment_id TEXT NOT NULL,
    name TEXT NOT NULL,
    environment_type TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'ACTIVE',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (project_id, environment_id)
);

CREATE TABLE IF NOT EXISTS platform_system_connections (
    project_id TEXT NOT NULL REFERENCES platform_projects(project_id),
    environment_id TEXT NOT NULL,
    system_id TEXT NOT NULL,
    base_url TEXT NOT NULL,
    secret_ref TEXT,
    allowed_hosts JSONB NOT NULL DEFAULT '[]'::jsonb,
    settings JSONB NOT NULL DEFAULT '{}'::jsonb,
    PRIMARY KEY (project_id, environment_id, system_id),
    FOREIGN KEY (project_id, environment_id) REFERENCES platform_environments(project_id, environment_id),
    FOREIGN KEY (project_id, system_id) REFERENCES platform_systems(project_id, system_id)
);

CREATE TABLE IF NOT EXISTS platform_requirements (
    requirement_id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES platform_projects(project_id),
    source_document_id TEXT,
    source_ref TEXT NOT NULL DEFAULT '',
    title TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    actor TEXT NOT NULL DEFAULT '',
    business_rules JSONB NOT NULL DEFAULT '[]'::jsonb,
    acceptance_criteria JSONB NOT NULL DEFAULT '[]'::jsonb,
    version INTEGER NOT NULL DEFAULT 1,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (project_id, requirement_id)
);

CREATE TABLE IF NOT EXISTS platform_scenarios (
    project_id TEXT NOT NULL REFERENCES platform_projects(project_id),
    scenario_id TEXT NOT NULL,
    name TEXT NOT NULL,
    objective TEXT NOT NULL DEFAULT '',
    scenario_type TEXT NOT NULL DEFAULT 'FUNCTIONAL',
    version INTEGER NOT NULL DEFAULT 1,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (project_id, scenario_id)
);

CREATE TABLE IF NOT EXISTS platform_scenario_requirements (
    project_id TEXT NOT NULL REFERENCES platform_projects(project_id),
    scenario_id TEXT NOT NULL,
    requirement_id TEXT NOT NULL,
    PRIMARY KEY (project_id, scenario_id, requirement_id),
    FOREIGN KEY (project_id, scenario_id) REFERENCES platform_scenarios(project_id, scenario_id),
    FOREIGN KEY (project_id, requirement_id) REFERENCES platform_requirements(project_id, requirement_id)
);

CREATE TABLE IF NOT EXISTS platform_test_cases (
    test_case_id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES platform_projects(project_id),
    scenario_id TEXT,
    case_key TEXT NOT NULL,
    title TEXT NOT NULL,
    test_type TEXT NOT NULL DEFAULT 'FUNCTIONAL',
    priority TEXT NOT NULL DEFAULT 'MEDIUM',
    version INTEGER NOT NULL DEFAULT 1,
    definition JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (project_id, case_key, version),
    UNIQUE (project_id, test_case_id),
    FOREIGN KEY (project_id, scenario_id) REFERENCES platform_scenarios(project_id, scenario_id)
);

CREATE TABLE IF NOT EXISTS platform_test_case_requirements (
    project_id TEXT NOT NULL REFERENCES platform_projects(project_id),
    test_case_id TEXT NOT NULL,
    requirement_id TEXT NOT NULL,
    PRIMARY KEY (test_case_id, requirement_id),
    FOREIGN KEY (project_id, test_case_id) REFERENCES platform_test_cases(project_id, test_case_id),
    FOREIGN KEY (project_id, requirement_id) REFERENCES platform_requirements(project_id, requirement_id)
);

CREATE TABLE IF NOT EXISTS platform_workflows (
    project_id TEXT NOT NULL REFERENCES platform_projects(project_id),
    workflow_id TEXT NOT NULL,
    name TEXT NOT NULL,
    version INTEGER NOT NULL DEFAULT 1,
    definition JSONB NOT NULL,
    status TEXT NOT NULL DEFAULT 'DRAFT',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (project_id, workflow_id, version)
);

CREATE TABLE IF NOT EXISTS platform_test_plans (
    plan_id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES platform_projects(project_id),
    name TEXT NOT NULL,
    environment_id TEXT NOT NULL,
    definition JSONB NOT NULL DEFAULT '{}'::jsonb,
    status TEXT NOT NULL DEFAULT 'DRAFT',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (project_id, plan_id),
    FOREIGN KEY (project_id, environment_id) REFERENCES platform_environments(project_id, environment_id)
);

CREATE TABLE IF NOT EXISTS platform_jobs (
    job_id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES platform_projects(project_id),
    plan_id TEXT,
    workflow_id TEXT,
    workflow_version INTEGER,
    environment_id TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'QUEUED'
        CHECK (status IN ('QUEUED', 'RUNNING', 'PASSED', 'FAILED', 'CANCELLED', 'INTERRUPTED')),
    priority INTEGER NOT NULL DEFAULT 100,
    idempotency_key TEXT,
    requested_by TEXT,
    payload JSONB NOT NULL DEFAULT '{}'::jsonb,
    attempts INTEGER NOT NULL DEFAULT 0 CHECK (attempts >= 0),
    max_attempts INTEGER NOT NULL DEFAULT 1 CHECK (max_attempts BETWEEN 1 AND 10),
    worker_id TEXT,
    heartbeat_at TIMESTAMPTZ,
    lease_expires_at TIMESTAMPTZ,
    queued_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    started_at TIMESTAMPTZ,
    finished_at TIMESTAMPTZ,
    summary JSONB NOT NULL DEFAULT '{}'::jsonb,
    UNIQUE (project_id, idempotency_key),
    UNIQUE (job_id, project_id),
    CHECK ((workflow_id IS NULL AND workflow_version IS NULL) OR
           (workflow_id IS NOT NULL AND workflow_version IS NOT NULL)),
    FOREIGN KEY (project_id, plan_id) REFERENCES platform_test_plans(project_id, plan_id),
    FOREIGN KEY (project_id, workflow_id, workflow_version)
        REFERENCES platform_workflows(project_id, workflow_id, version),
    FOREIGN KEY (project_id, environment_id) REFERENCES platform_environments(project_id, environment_id)
);


CREATE TABLE IF NOT EXISTS platform_job_events (
    event_id BIGSERIAL PRIMARY KEY,
    job_id TEXT NOT NULL REFERENCES platform_jobs(job_id),
    event_type TEXT NOT NULL,
    detail JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS platform_step_executions (
    execution_id TEXT PRIMARY KEY,
    job_id TEXT NOT NULL,
    project_id TEXT NOT NULL REFERENCES platform_projects(project_id),
    step_id TEXT NOT NULL,
    system_id TEXT NOT NULL,
    module_id TEXT NOT NULL,
    status TEXT NOT NULL,
    attempt INTEGER NOT NULL DEFAULT 1,
    started_at TIMESTAMPTZ,
    finished_at TIMESTAMPTZ,
    duration_ms BIGINT,
    message TEXT NOT NULL DEFAULT '',
    outputs JSONB NOT NULL DEFAULT '{}'::jsonb,
    UNIQUE (job_id, step_id, attempt),
    UNIQUE (job_id, execution_id),
    FOREIGN KEY (job_id, project_id) REFERENCES platform_jobs(job_id, project_id),
    FOREIGN KEY (project_id, system_id) REFERENCES platform_systems(project_id, system_id),
    FOREIGN KEY (project_id, system_id, module_id) REFERENCES platform_modules(project_id, system_id, module_id)
);

CREATE TABLE IF NOT EXISTS platform_evidence (
    evidence_id TEXT PRIMARY KEY,
    job_id TEXT NOT NULL REFERENCES platform_jobs(job_id),
    execution_id TEXT,
    evidence_type TEXT NOT NULL,
    object_uri TEXT NOT NULL,
    checksum TEXT,
    metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    FOREIGN KEY (job_id, execution_id) REFERENCES platform_step_executions(job_id, execution_id)
);

CREATE TABLE IF NOT EXISTS platform_audit_events (
    event_id BIGSERIAL PRIMARY KEY,
    workspace_id TEXT,
    project_id TEXT,
    actor_id TEXT,
    event_type TEXT NOT NULL,
    entity_type TEXT NOT NULL,
    entity_id TEXT NOT NULL,
    detail JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_platform_projects_workspace ON platform_projects(workspace_id);
CREATE INDEX IF NOT EXISTS idx_platform_systems_project ON platform_systems(project_id);
CREATE INDEX IF NOT EXISTS idx_platform_modules_project_system ON platform_modules(project_id, system_id);
CREATE INDEX IF NOT EXISTS idx_platform_jobs_queue ON platform_jobs(status, priority, queued_at);
CREATE INDEX IF NOT EXISTS idx_platform_jobs_lease ON platform_jobs(status, lease_expires_at);
CREATE INDEX IF NOT EXISTS idx_platform_job_events_job ON platform_job_events(job_id, created_at);
CREATE INDEX IF NOT EXISTS idx_platform_steps_job ON platform_step_executions(job_id, step_id);
CREATE INDEX IF NOT EXISTS idx_platform_evidence_job ON platform_evidence(job_id, created_at);
CREATE INDEX IF NOT EXISTS idx_platform_requirements_project ON platform_requirements(project_id);

INSERT INTO platform_schema_migrations(version)
VALUES ('0001_multi_system_platform')
ON CONFLICT (version) DO NOTHING;
