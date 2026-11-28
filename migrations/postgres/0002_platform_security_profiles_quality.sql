-- AutoTest platform extension: membership, versioned profiles, mapping, data and defects.
-- Additive only. No legacy tables are changed.

CREATE TABLE IF NOT EXISTS platform_source_documents (
    document_id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES platform_projects(project_id),
    filename TEXT NOT NULL,
    content_type TEXT NOT NULL DEFAULT 'application/octet-stream',
    object_uri TEXT NOT NULL,
    sha256 TEXT NOT NULL,
    confidentiality TEXT NOT NULL DEFAULT 'INTERNAL',
    metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
    uploaded_by TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (project_id, document_id),
    UNIQUE (project_id, sha256)
);

ALTER TABLE platform_requirements
    ADD COLUMN IF NOT EXISTS requirement_key TEXT,
    ADD COLUMN IF NOT EXISTS status TEXT NOT NULL DEFAULT 'DRAFT',
    ADD COLUMN IF NOT EXISTS evidence JSONB NOT NULL DEFAULT '{}'::jsonb;

CREATE UNIQUE INDEX IF NOT EXISTS idx_platform_requirement_versions
    ON platform_requirements(project_id, requirement_key, version)
    WHERE requirement_key IS NOT NULL;

CREATE TABLE IF NOT EXISTS platform_requirement_documents (
    project_id TEXT NOT NULL REFERENCES platform_projects(project_id),
    requirement_id TEXT NOT NULL,
    document_id TEXT NOT NULL,
    source_ref TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (project_id, requirement_id, document_id),
    FOREIGN KEY (project_id, requirement_id) REFERENCES platform_requirements(project_id, requirement_id),
    FOREIGN KEY (project_id, document_id) REFERENCES platform_source_documents(project_id, document_id)
);

CREATE TABLE IF NOT EXISTS platform_workspace_memberships (
    workspace_id TEXT NOT NULL REFERENCES platform_workspaces(workspace_id),
    user_id TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('OWNER', 'ADMIN', 'MEMBER', 'VIEWER')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (workspace_id, user_id)
);

CREATE TABLE IF NOT EXISTS platform_project_memberships (
    project_id TEXT NOT NULL REFERENCES platform_projects(project_id),
    user_id TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('PROJECT_ADMIN', 'TEST_LEAD', 'TESTER', 'VIEWER')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (project_id, user_id)
);

CREATE TABLE IF NOT EXISTS platform_secret_references (
    secret_ref TEXT NOT NULL,
    project_id TEXT NOT NULL REFERENCES platform_projects(project_id),
    provider TEXT NOT NULL CHECK (provider IN ('render_env', 'vault', 'aws_secrets_manager', 'gcp_secret_manager', 'azure_key_vault')),
    external_key TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    created_by TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (project_id, secret_ref)
);

CREATE TABLE IF NOT EXISTS platform_application_profiles (
    profile_version_id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES platform_projects(project_id),
    system_id TEXT NOT NULL,
    profile_id TEXT NOT NULL,
    version INTEGER NOT NULL,
    status TEXT NOT NULL DEFAULT 'DRAFT' CHECK (status IN ('DRAFT', 'IN_REVIEW', 'APPROVED', 'RETIRED')),
    definition JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_by TEXT,
    approved_by TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    approved_at TIMESTAMPTZ,
    UNIQUE (project_id, profile_id, version),
    UNIQUE (project_id, profile_version_id),
    UNIQUE (project_id, profile_version_id, system_id),
    FOREIGN KEY (project_id, system_id) REFERENCES platform_systems(project_id, system_id)
);

CREATE TABLE IF NOT EXISTS platform_profile_pages (
    profile_version_id TEXT NOT NULL REFERENCES platform_application_profiles(profile_version_id),
    page_id TEXT NOT NULL,
    route TEXT NOT NULL DEFAULT '',
    name TEXT NOT NULL DEFAULT '',
    evidence JSONB NOT NULL DEFAULT '{}'::jsonb,
    PRIMARY KEY (profile_version_id, page_id)
);

CREATE TABLE IF NOT EXISTS platform_semantic_targets (
    mapping_id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES platform_projects(project_id),
    profile_version_id TEXT NOT NULL,
    system_id TEXT NOT NULL,
    module_id TEXT NOT NULL,
    page_id TEXT NOT NULL,
    target_id TEXT NOT NULL,
    version INTEGER NOT NULL DEFAULT 1,
    locator_strategy TEXT NOT NULL,
    locator_value TEXT NOT NULL,
    locator_name TEXT NOT NULL DEFAULT '',
    verified BOOLEAN NOT NULL DEFAULT FALSE,
    evidence JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_by TEXT,
    verified_by TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    verified_at TIMESTAMPTZ,
    UNIQUE (profile_version_id, page_id, target_id, version),
    FOREIGN KEY (project_id, profile_version_id, system_id)
        REFERENCES platform_application_profiles(project_id, profile_version_id, system_id),
    FOREIGN KEY (project_id, system_id) REFERENCES platform_systems(project_id, system_id),
    FOREIGN KEY (project_id, system_id, module_id) REFERENCES platform_modules(project_id, system_id, module_id),
    FOREIGN KEY (profile_version_id, page_id) REFERENCES platform_profile_pages(profile_version_id, page_id)
);

CREATE TABLE IF NOT EXISTS platform_test_data_sets (
    dataset_id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES platform_projects(project_id),
    name TEXT NOT NULL,
    seed TEXT NOT NULL,
    data_type TEXT NOT NULL DEFAULT 'SYNTHETIC' CHECK (data_type IN ('SYNTHETIC', 'MASKED', 'FIXTURE')),
    status TEXT NOT NULL DEFAULT 'DRAFT' CHECK (status IN ('DRAFT', 'APPROVED', 'RETIRED')),
    schema_definition JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_by TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (project_id, dataset_id)
);

CREATE TABLE IF NOT EXISTS platform_test_data_records (
    dataset_id TEXT NOT NULL REFERENCES platform_test_data_sets(dataset_id),
    record_key TEXT NOT NULL,
    record_data JSONB NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (dataset_id, record_key)
);

CREATE TABLE IF NOT EXISTS platform_defects (
    defect_id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES platform_projects(project_id),
    job_id TEXT,
    test_case_id TEXT,
    requirement_id TEXT,
    title TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    severity TEXT NOT NULL DEFAULT 'MEDIUM' CHECK (severity IN ('CRITICAL', 'HIGH', 'MEDIUM', 'LOW')),
    category TEXT NOT NULL DEFAULT 'APPLICATION' CHECK (category IN ('APPLICATION', 'DATA', 'ENVIRONMENT', 'TEST_DESIGN', 'LOCATOR', 'TIMEOUT', 'FLAKY', 'UNKNOWN')),
    status TEXT NOT NULL DEFAULT 'OPEN' CHECK (status IN ('OPEN', 'TRIAGED', 'IN_PROGRESS', 'FIXED', 'RETEST', 'CLOSED', 'REJECTED')),
    evidence JSONB NOT NULL DEFAULT '[]'::jsonb,
    ai_hypotheses JSONB NOT NULL DEFAULT '[]'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    FOREIGN KEY (job_id, project_id) REFERENCES platform_jobs(job_id, project_id),
    FOREIGN KEY (project_id, test_case_id) REFERENCES platform_test_cases(project_id, test_case_id),
    FOREIGN KEY (project_id, requirement_id) REFERENCES platform_requirements(project_id, requirement_id)
);

CREATE TABLE IF NOT EXISTS platform_regression_selections (
    selection_id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES platform_projects(project_id),
    change_type TEXT NOT NULL,
    changed_entity_id TEXT NOT NULL,
    selected_case_ids JSONB NOT NULL DEFAULT '[]'::jsonb,
    rationale JSONB NOT NULL DEFAULT '[]'::jsonb,
    status TEXT NOT NULL DEFAULT 'DRAFT' CHECK (status IN ('DRAFT', 'APPROVED', 'EXECUTED')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_platform_memberships_user ON platform_project_memberships(user_id, project_id);
CREATE INDEX IF NOT EXISTS idx_platform_profiles_system ON platform_application_profiles(project_id, system_id, status);
CREATE INDEX IF NOT EXISTS idx_platform_targets_lookup ON platform_semantic_targets(profile_version_id, page_id, target_id, verified);
CREATE INDEX IF NOT EXISTS idx_platform_data_project ON platform_test_data_sets(project_id, status);
CREATE INDEX IF NOT EXISTS idx_platform_defects_project ON platform_defects(project_id, status, severity);
CREATE INDEX IF NOT EXISTS idx_platform_regression_project ON platform_regression_selections(project_id, created_at);

INSERT INTO platform_schema_migrations(version)
VALUES ('0002_platform_security_profiles_quality')
ON CONFLICT (version) DO NOTHING;
