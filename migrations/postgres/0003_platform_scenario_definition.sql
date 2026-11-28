-- Persist full scenario design metadata while retaining the existing normalized links.
ALTER TABLE platform_scenarios
    ADD COLUMN IF NOT EXISTS definition JSONB NOT NULL DEFAULT '{}'::jsonb;

INSERT INTO platform_schema_migrations(version)
VALUES ('0003_platform_scenario_definition')
ON CONFLICT (version) DO NOTHING;
