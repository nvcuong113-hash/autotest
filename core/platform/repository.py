from __future__ import annotations
import json
import uuid
from typing import Any
from urllib.parse import urlparse

from core.platform.contracts import PlatformValidationError, WorkflowSpec, assert_no_embedded_secrets
from core.platform.workflow_engine import validate_workflow

PROJECT_ADMIN = {"PROJECT_ADMIN", "OWNER", "ADMIN"}
TEST_REVIEW = {"PROJECT_ADMIN", "TEST_LEAD", "OWNER", "ADMIN"}
TEST_DESIGN = TEST_REVIEW | {"TESTER"}
EXECUTE = TEST_DESIGN

def _authorize(conn: Any, project_id: str, actor_id: str, roles: set[str]) -> str:
    row = conn.execute(
        """
        SELECT role FROM platform_project_memberships
        WHERE project_id=%s AND user_id=%s
        UNION ALL
        SELECT wm.role FROM platform_projects p
        JOIN platform_workspace_memberships wm ON wm.workspace_id=p.workspace_id
        WHERE p.project_id=%s AND wm.user_id=%s
        LIMIT 1
        """, (project_id, actor_id, project_id, actor_id)
    ).fetchone()
    role = str(row["role"]) if row else ""
    if role not in roles and not (role in {"OWNER", "ADMIN"} and "PROJECT_ADMIN" in roles):
        raise PermissionError("User is not authorized for this project operation.")
    return role

def _resolve_requirement_ids(conn: Any, project_id: str,
                             references: list[str]) -> list[str]:
    resolved = []
    for reference in dict.fromkeys(map(str, references)):
        row = conn.execute(
            "SELECT requirement_id FROM platform_requirements WHERE project_id=%s AND requirement_id=%s AND status='APPROVED'",
            (project_id, reference),
        ).fetchone()
        if not row:
            row = conn.execute(
                """
                SELECT requirement_id FROM platform_requirements
                WHERE project_id=%s AND requirement_key=%s AND status='APPROVED'
                ORDER BY version DESC LIMIT 1
                """,
                (project_id, reference),
            ).fetchone()
        if not row:
            raise PlatformValidationError(
                f"Approved requirement reference not found in this project: {reference}."
            )
        resolved.append(str(row["requirement_id"]))
    return resolved


def validate_environment_url(base_url: str, allowed_hosts: list[str]) -> str:
    parsed = urlparse(str(base_url or "").strip())
    if parsed.username or parsed.password or parsed.scheme not in {"https", "http"} or not parsed.hostname:
        raise PlatformValidationError("Invalid environment URL or embedded credentials.")
    if parsed.scheme != "https" and parsed.hostname not in {"localhost", "127.0.0.1"}:
        raise PlatformValidationError("Remote environments must use HTTPS.")
    if parsed.hostname not in set(allowed_hosts or []):
        raise PlatformValidationError("Environment host is not explicitly allowlisted.")
    return f"{parsed.scheme}://{parsed.netloc}{parsed.path}".rstrip("/")

class PlatformRepository:
    """Project-scoped PostgreSQL operations; caller must authenticate actor_id."""
    def __init__(self, connection_factory):
        self.connection_factory = connection_factory

    def create_workspace(self, workspace_id: str, name: str, owner_user_id: str) -> None:
        if not all(str(value).strip() for value in (workspace_id, name, owner_user_id)):
            raise ValueError("workspace_id, name and owner_user_id are required.")
        with self.connection_factory() as conn:
            conn.execute(
                "INSERT INTO platform_workspaces(workspace_id,name) VALUES (%s,%s)",
                (workspace_id, name.strip()),
            )
            conn.execute(
                "INSERT INTO platform_workspace_memberships(workspace_id,user_id,role) VALUES (%s,%s,'OWNER')",
                (workspace_id, owner_user_id),
            )

    def create_project(self, project_id: str, workspace_id: str, name: str,
                       actor_id: str, description: str = "") -> None:
        with self.connection_factory() as conn:
            membership = conn.execute(
                "SELECT role FROM platform_workspace_memberships WHERE workspace_id=%s AND user_id=%s",
                (workspace_id, actor_id),
            ).fetchone()
            if not membership or membership["role"] not in {"OWNER", "ADMIN"}:
                raise PermissionError("Workspace owner/admin role is required.")
            conn.execute(
                "INSERT INTO platform_projects(project_id,workspace_id,name,description) VALUES (%s,%s,%s,%s)",
                (project_id, workspace_id, name.strip(), description.strip()),
            )
            conn.execute(
                "INSERT INTO platform_project_memberships(project_id,user_id,role) VALUES (%s,%s,'PROJECT_ADMIN')",
                (project_id, actor_id),
            )

    def grant_project_membership(self, project_id: str, actor_id: str,
                                 user_id: str, role: str) -> None:
        role = role.upper()
        if role not in {"PROJECT_ADMIN", "TEST_LEAD", "TESTER", "VIEWER"}:
            raise ValueError("Unsupported project role.")
        with self.connection_factory() as conn:
            _authorize(conn, project_id, actor_id, PROJECT_ADMIN)
            conn.execute(
                """
                INSERT INTO platform_project_memberships(project_id,user_id,role)
                VALUES (%s,%s,%s)
                ON CONFLICT(project_id,user_id) DO UPDATE SET role=EXCLUDED.role
                """,
                (project_id, user_id, role),
            )

    def register_system(self, project_id: str, actor_id: str, system_id: str,
                        name: str, modules: list[dict[str, str]], system_type: str = "WEB") -> None:
        with self.connection_factory() as conn:
            _authorize(conn, project_id, actor_id, TEST_DESIGN)
            conn.execute(
                "INSERT INTO platform_systems(project_id,system_id,name,system_type) VALUES (%s,%s,%s,%s) "
                "ON CONFLICT(project_id,system_id) DO UPDATE SET name=EXCLUDED.name,system_type=EXCLUDED.system_type",
                (project_id, system_id, name, system_type.upper()),
            )
            for module in modules:
                module_id = str(module.get("module_id") or "").strip()
                if not module_id:
                    raise ValueError("Every module requires module_id.")
                conn.execute(
                    "INSERT INTO platform_modules(project_id,system_id,module_id,name,description) VALUES (%s,%s,%s,%s,%s) "
                    "ON CONFLICT(project_id,system_id,module_id) DO UPDATE SET name=EXCLUDED.name,description=EXCLUDED.description",
                    (project_id, system_id, module_id, str(module.get("name") or module_id),
                     str(module.get("description") or "")),
                )

    def register_environment(self, project_id: str, actor_id: str,
                             environment_id: str, name: str, environment_type: str) -> None:
        kind = environment_type.upper()
        if kind not in {"DEV", "SIT", "UAT", "STAGING"}:
            raise PermissionError("Production and unknown environments cannot be enabled by this operation.")
        with self.connection_factory() as conn:
            _authorize(conn, project_id, actor_id, TEST_DESIGN)
            conn.execute(
                "INSERT INTO platform_environments(environment_id,project_id,name,environment_type) VALUES (%s,%s,%s,%s) "
                "ON CONFLICT(project_id,environment_id) DO UPDATE SET name=EXCLUDED.name,environment_type=EXCLUDED.environment_type",
                (environment_id, project_id, name, kind),
            )

    def configure_connection(self, project_id: str, actor_id: str,
                             environment_id: str, system_id: str, base_url: str,
                             allowed_hosts: list[str], secret_ref: str = "",
                             settings: dict[str, Any] | None = None) -> None:
        safe_url = validate_environment_url(base_url, allowed_hosts)
        assert_no_embedded_secrets(settings or {})
        with self.connection_factory() as conn:
            _authorize(conn, project_id, actor_id, TEST_DESIGN)
            if secret_ref and not conn.execute(
                "SELECT 1 FROM platform_secret_references WHERE project_id=%s AND secret_ref=%s",
                (project_id, secret_ref)
            ).fetchone():
                raise PlatformValidationError("Secret reference is not registered in this project.")
            conn.execute(
                """
                INSERT INTO platform_system_connections
                    (project_id,environment_id,system_id,base_url,secret_ref,allowed_hosts,settings)
                VALUES (%s,%s,%s,%s,%s,%s::jsonb,%s::jsonb)
                ON CONFLICT(project_id,environment_id,system_id) DO UPDATE SET
                    base_url=EXCLUDED.base_url,secret_ref=EXCLUDED.secret_ref,
                    allowed_hosts=EXCLUDED.allowed_hosts,settings=EXCLUDED.settings
                WHERE platform_system_connections.project_id=EXCLUDED.project_id
                """,
                (project_id, environment_id, system_id, safe_url, secret_ref or None,
                 json.dumps(sorted(set(allowed_hosts))), json.dumps(settings or {})),
            )

    def register_secret_reference(self, project_id: str, actor_id: str,
                                   secret_ref: str, provider: str, external_key: str) -> None:
        allowed = {"render_env", "vault", "aws_secrets_manager", "gcp_secret_manager", "azure_key_vault"}
        if provider not in allowed or not secret_ref.startswith("secret://") or not external_key.strip():
            raise ValueError("Invalid secret provider, reference or external key.")
        with self.connection_factory() as conn:
            _authorize(conn, project_id, actor_id, PROJECT_ADMIN)
            conn.execute(
                "INSERT INTO platform_secret_references(secret_ref,project_id,provider,external_key,created_by) VALUES (%s,%s,%s,%s,%s)",
                (secret_ref, project_id, provider, external_key, actor_id),
            )

    def save_profile_draft(self, project_id: str, actor_id: str, system_id: str,
                           profile_id: str, definition: dict[str, Any]) -> str:
        profile_version_id = str(uuid.uuid4())
        with self.connection_factory() as conn:
            _authorize(conn, project_id, actor_id, TEST_DESIGN)
            latest = conn.execute(
                "SELECT COALESCE(MAX(version),0) AS version FROM platform_application_profiles WHERE project_id=%s AND profile_id=%s",
                (project_id, profile_id)
            ).fetchone()
            version = int(latest["version"]) + 1
            conn.execute(
                """
                INSERT INTO platform_application_profiles
                    (profile_version_id,project_id,system_id,profile_id,version,status,definition,created_by)
                VALUES (%s,%s,%s,%s,%s,'DRAFT',%s::jsonb,%s)
                """,
                (profile_version_id, project_id, system_id, profile_id, version,
                 json.dumps(definition, ensure_ascii=False), actor_id),
            )
        return profile_version_id

    def add_profile_page(self, project_id: str, actor_id: str, profile_version_id: str,
                         page_id: str, route: str, name: str, evidence: dict[str, Any] | None = None) -> None:
        if not route.startswith("/") or route.startswith("//"):
            raise PlatformValidationError("Page route must be relative.")
        with self.connection_factory() as conn:
            _authorize(conn, project_id, actor_id, TEST_DESIGN)
            if not conn.execute(
                "SELECT 1 FROM platform_application_profiles WHERE project_id=%s AND profile_version_id=%s AND status='DRAFT'",
                (project_id, profile_version_id)
            ).fetchone():
                raise PlatformValidationError("Only a draft profile in this project can be changed.")
            conn.execute(
                """
                INSERT INTO platform_profile_pages(profile_version_id,page_id,route,name,evidence)
                VALUES (%s,%s,%s,%s,%s::jsonb)
                ON CONFLICT(profile_version_id,page_id) DO UPDATE SET
                    route=EXCLUDED.route,name=EXCLUDED.name,evidence=EXCLUDED.evidence
                """,
                (profile_version_id, page_id, route, name, json.dumps(evidence or {})),
            )

    def save_semantic_target(self, project_id: str, actor_id: str, profile_version_id: str,
                             system_id: str, module_id: str, page_id: str, target_id: str,
                             strategy: str, value: str, evidence: dict[str, Any],
                             verified: bool = False) -> str:
        if strategy.lower() not in {"css", "role", "label", "placeholder", "text"} or not value.strip() or not evidence:
            raise PlatformValidationError("A supported locator and observation evidence are required.")
        mapping_id = str(uuid.uuid4())
        with self.connection_factory() as conn:
            _authorize(conn, project_id, actor_id, TEST_REVIEW if verified else TEST_DESIGN)
            if not conn.execute(
                "SELECT 1 FROM platform_application_profiles WHERE project_id=%s AND profile_version_id=%s AND status='DRAFT'",
                (project_id, profile_version_id)
            ).fetchone():
                raise PlatformValidationError("Mapping must belong to a draft profile in this project.")
            conn.execute(
                """
                INSERT INTO platform_semantic_targets
                    (mapping_id,project_id,profile_version_id,system_id,module_id,page_id,target_id,
                     locator_strategy,locator_value,verified,evidence,created_by,verified_by,verified_at)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s::jsonb,%s,%s,
                        CASE WHEN %s THEN NOW() ELSE NULL END)
                """,
                (mapping_id, project_id, profile_version_id, system_id, module_id, page_id, target_id,
                 strategy.lower(), value, verified, json.dumps(evidence, ensure_ascii=False),
                 actor_id, actor_id if verified else None, verified),
            )
        return mapping_id

    def save_workflow_draft(self, project_id: str, actor_id: str,
                            workflow: WorkflowSpec, known_modules: dict[str, set[str]]) -> None:
        if workflow.project_id != project_id:
            raise PlatformValidationError("Workflow project mismatch.")
        validate_workflow(workflow, set(known_modules), known_modules)
        with self.connection_factory() as conn:
            _authorize(conn, project_id, actor_id, EXECUTE)
            conn.execute(
                """
                INSERT INTO platform_workflows(workflow_id,project_id,name,version,definition,status)
                VALUES (%s,%s,%s,%s,%s::jsonb,'DRAFT')
                ON CONFLICT(project_id,workflow_id,version) DO UPDATE SET
                    name=EXCLUDED.name,definition=EXCLUDED.definition,status='DRAFT',updated_at=NOW()
                """,
                (workflow.workflow_id, project_id, workflow.name, workflow.version,
                 json.dumps(workflow.to_dict(), ensure_ascii=False)),
            )

    def approve_profile(self, project_id: str, actor_id: str,
                       profile_version_id: str) -> None:
        with self.connection_factory() as conn:
            _authorize(conn, project_id, actor_id, TEST_REVIEW)
            profile = conn.execute(
                "SELECT 1 FROM platform_application_profiles WHERE project_id=%s AND profile_version_id=%s AND status='DRAFT'",
                (project_id, profile_version_id)
            ).fetchone()
            if not profile:
                raise PlatformValidationError("Draft Application Profile not found.")
            pages = conn.execute(
                """
                SELECT COUNT(*) AS count,
                       COUNT(*) FILTER (WHERE evidence='{}'::jsonb) AS missing_evidence
                FROM platform_profile_pages WHERE profile_version_id=%s
                """,
                (profile_version_id,)
            ).fetchone()
            if int(pages["count"]) < 1:
                raise PlatformValidationError("Application Profile requires at least one observed page.")
            if int(pages["missing_evidence"]) > 0:
                raise PlatformValidationError("Every page requires observation evidence before profile approval.")
            unverified = conn.execute(
                "SELECT COUNT(*) AS count FROM platform_semantic_targets WHERE project_id=%s AND profile_version_id=%s AND verified=FALSE",
                (project_id, profile_version_id)
            ).fetchone()
            if int(unverified["count"]) > 0:
                raise PlatformValidationError("Every saved semantic target must be explicitly verified or removed before profile approval.")
            conn.execute(
                """
                UPDATE platform_application_profiles
                SET status='APPROVED',approved_by=%s,approved_at=NOW()
                WHERE project_id=%s AND profile_version_id=%s AND status='DRAFT'
                """,
                (actor_id, project_id, profile_version_id)
            )

    def approve_workflow(self, project_id: str, actor_id: str, workflow_id: str,
                         version: int = 1) -> None:
        with self.connection_factory() as conn:
            _authorize(conn, project_id, actor_id, TEST_REVIEW)
            row = conn.execute(
                "SELECT definition FROM platform_workflows WHERE project_id=%s AND workflow_id=%s AND version=%s AND status='DRAFT'",
                (project_id, workflow_id, version)
            ).fetchone()
            if not row:
                raise PlatformValidationError("Draft workflow not found.")
            definition = json.loads(row["definition"]) if isinstance(row["definition"], str) else row["definition"]
            workflow = WorkflowSpec.from_dict(definition)
            for step in workflow.steps:
                if step.adapter == "ui":
                    profile_version_id = workflow.profile_versions.get(step.system_id)
                    if not profile_version_id:
                        raise PlatformValidationError(
                            f"Workflow does not pin an Application Profile version for UI system {step.system_id}."
                        )
                    approved_profile = conn.execute(
                        """
                        SELECT 1 FROM platform_application_profiles
                        WHERE project_id=%s AND system_id=%s AND profile_version_id=%s AND status='APPROVED'
                        """,
                        (project_id, step.system_id, profile_version_id)
                    ).fetchone()
                    if not approved_profile:
                        raise PlatformValidationError(
                            f"Application Profile version is not approved for {step.system_id}: {profile_version_id}."
                        )
                    if step.target:
                        page_id = str(step.inputs.get("page_id") or step.inputs.get("page") or "")
                        verified = conn.execute(
                            """
                            SELECT 1 FROM platform_semantic_targets
                            WHERE project_id=%s AND profile_version_id=%s AND system_id=%s
                              AND page_id=%s AND target_id=%s AND verified=TRUE
                            LIMIT 1
                            """,
                            (project_id, profile_version_id, step.system_id, page_id, step.target)
                        ).fetchone()
                        if not verified:
                            raise PlatformValidationError(
                                f"Unverified UI target: {step.system_id}.{page_id}.{step.target}."
                            )
            conn.execute(
                "UPDATE platform_workflows SET status='APPROVED',updated_at=NOW() WHERE project_id=%s AND workflow_id=%s AND version=%s",
                (project_id, workflow_id, version)
            )

    def enqueue_approved_workflow(self, project_id: str, actor_id: str, workflow_id: str,
                                  version: int, environment_id: str, queue: Any,
                                  context: dict[str, Any] | None = None,
                                  idempotency_key: str | None = None, priority: int = 100) -> dict[str, Any]:
        with self.connection_factory() as conn:
            _authorize(conn, project_id, actor_id, EXECUTE)
            row = conn.execute(
                "SELECT definition FROM platform_workflows WHERE project_id=%s AND workflow_id=%s AND version=%s AND status='APPROVED'",
                (project_id, workflow_id, version)
            ).fetchone()
            environment = conn.execute(
                "SELECT 1 FROM platform_environments WHERE project_id=%s AND environment_id=%s AND status='ACTIVE'",
                (project_id, environment_id)
            ).fetchone()
            if not row or not environment:
                raise PlatformValidationError("Approved workflow or active environment not found.")
            definition = json.loads(row["definition"]) if isinstance(row["definition"], str) else row["definition"]
            workflow = WorkflowSpec.from_dict(definition)
            connection_rows = conn.execute(
                """
                SELECT system_id,base_url,secret_ref,allowed_hosts,settings
                FROM platform_system_connections
                WHERE project_id=%s AND environment_id=%s
                """,
                (project_id, environment_id)
            ).fetchall()
            by_system = {str(item["system_id"]): item for item in connection_rows}
            missing_systems = set(workflow.system_ids) - set(by_system)
            if missing_systems:
                raise PlatformValidationError(
                    f"Environment {environment_id} has no connection for systems: {sorted(missing_systems)}."
                )
            environment_snapshot = {}
            for system_id in workflow.system_ids:
                item = by_system[system_id]
                hosts = item["allowed_hosts"]
                if isinstance(hosts, str):
                    hosts = json.loads(hosts)
                settings = item["settings"]
                if isinstance(settings, str):
                    settings = json.loads(settings)
                environment_snapshot[system_id] = {
                    "base_url": item["base_url"],
                    "secret_ref": item["secret_ref"],
                    "allowed_hosts": hosts,
                    "settings": settings,
                }
        return queue.enqueue(
            job_id=str(uuid.uuid4()), project_id=project_id, environment_id=environment_id,
            workflow_id=workflow_id, workflow_version=version,
            payload={
                "workflow": definition,
                "context": context or {},
                "environment_snapshot": environment_snapshot,
            },
            priority=priority, idempotency_key=idempotency_key, requested_by=actor_id,
        )


    def save_source_document(self, project_id: str, actor_id: str, document_id: str,
                             filename: str, content_type: str, object_uri: str,
                             sha256: str, confidentiality: str = "INTERNAL",
                             metadata: dict[str, Any] | None = None) -> None:
        import re
        if not re.fullmatch(r"[0-9a-fA-F]{64}", sha256):
            raise ValueError("sha256 must be a 64-character hexadecimal digest.")
        if not object_uri.strip() or not filename.strip():
            raise ValueError("Source document needs filename and object_uri.")
        classification = confidentiality.upper()
        if classification not in {"PUBLIC", "INTERNAL", "CONFIDENTIAL", "RESTRICTED"}:
            raise ValueError("Unsupported document confidentiality.")
        with self.connection_factory() as conn:
            _authorize(conn, project_id, actor_id, EXECUTE)
            conn.execute(
                """
                INSERT INTO platform_source_documents(
                    document_id,project_id,filename,content_type,object_uri,sha256,
                    confidentiality,metadata,uploaded_by
                ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s::jsonb,%s)
                """,
                (document_id, project_id, filename, content_type or "application/octet-stream",
                 object_uri, sha256.lower(), classification,
                 json.dumps(metadata or {}, ensure_ascii=False), actor_id),
            )

    def save_requirement_version(self, project_id: str, actor_id: str,
                                 requirement_key: str, title: str, description: str,
                                 source_document_id: str = "", source_ref: str = "",
                                 actor: str = "", business_rules: list[str] | None = None,
                                 acceptance_criteria: list[str] | None = None,
                                 evidence: dict[str, Any] | None = None) -> str:
        requirement_id = str(uuid.uuid4())
        with self.connection_factory() as conn:
            _authorize(conn, project_id, actor_id, TEST_DESIGN)
            if source_document_id and not conn.execute(
                "SELECT 1 FROM platform_source_documents WHERE project_id=%s AND document_id=%s",
                (project_id, source_document_id)
            ).fetchone():
                raise PlatformValidationError("Source document does not belong to this project.")
            latest = conn.execute(
                "SELECT COALESCE(MAX(version),0) AS version FROM platform_requirements WHERE project_id=%s AND requirement_key=%s",
                (project_id, requirement_key)
            ).fetchone()
            version = int(latest["version"]) + 1
            conn.execute(
                """
                INSERT INTO platform_requirements(
                    requirement_id,project_id,source_document_id,source_ref,title,description,
                    actor,business_rules,acceptance_criteria,version,requirement_key,status,evidence
                ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s::jsonb,%s::jsonb,%s,%s,'DRAFT',%s::jsonb)
                """,
                (requirement_id, project_id, source_document_id or None, source_ref,
                 title, description, actor,
                 json.dumps(business_rules or [], ensure_ascii=False),
                 json.dumps(acceptance_criteria or [], ensure_ascii=False),
                 version, requirement_key,
                 json.dumps(evidence or {}, ensure_ascii=False)),
            )
            if source_document_id:
                conn.execute(
                    """
                    INSERT INTO platform_requirement_documents(project_id,requirement_id,document_id,source_ref)
                    VALUES (%s,%s,%s,%s)
                    """,
                    (project_id, requirement_id, source_document_id, source_ref),
                )
        return requirement_id

    def approve_requirement(self, project_id: str, actor_id: str, requirement_id: str) -> None:
        with self.connection_factory() as conn:
            _authorize(conn, project_id, actor_id, TEST_REVIEW)
            row = conn.execute(
                """
                UPDATE platform_requirements SET status='APPROVED'
                WHERE project_id=%s AND requirement_id=%s AND status='DRAFT'
                RETURNING requirement_id
                """,
                (project_id, requirement_id),
            ).fetchone()
            if not row:
                raise PlatformValidationError("Draft requirement not found in this project.")

    def save_scenario(self, project_id: str, actor_id: str, scenario: dict[str, Any]) -> str:
        scenario_id = str(scenario.get("scenario_id") or uuid.uuid4())
        requirement_refs = list(dict.fromkeys(map(str, scenario.get("requirement_ids") or [])))
        if not requirement_refs:
            raise PlatformValidationError("Scenario must reference at least one requirement.")
        with self.connection_factory() as conn:
            _authorize(conn, project_id, actor_id, TEST_DESIGN)
            requirement_ids = _resolve_requirement_ids(conn, project_id, requirement_refs)
            conn.execute(
                """
                INSERT INTO platform_scenarios(
                    scenario_id,project_id,name,objective,scenario_type,version,definition
                ) VALUES (%s,%s,%s,%s,%s,%s,%s::jsonb)
                """,
                (scenario_id, project_id, str(scenario.get("title") or scenario.get("name") or ""),
                 str(scenario.get("objective") or ""), str(scenario.get("scenario_type") or "functional"),
                 int(scenario.get("version", 1)),
                 json.dumps(scenario, ensure_ascii=False)),
            )
            for requirement_id in requirement_ids:
                conn.execute(
                    """
                    INSERT INTO platform_scenario_requirements(project_id,scenario_id,requirement_id)
                    VALUES (%s,%s,%s)
                    """,
                    (project_id, scenario_id, requirement_id),
                )
        return scenario_id

    def save_test_case(self, project_id: str, actor_id: str, case: dict[str, Any],
                       version: int = 1) -> str:
        test_case_id = str(uuid.uuid4())
        requirement_refs = list(dict.fromkeys(map(str, case.get("requirement_ids") or (
            [case["req_key"]] if case.get("req_key") else []
        ))))
        with self.connection_factory() as conn:
            _authorize(conn, project_id, actor_id, TEST_DESIGN)
            scenario_id = str(case.get("scenario_id") or "") or None
            if scenario_id and not conn.execute(
                "SELECT 1 FROM platform_scenarios WHERE project_id=%s AND scenario_id=%s",
                (project_id, scenario_id)
            ).fetchone():
                raise PlatformValidationError("Scenario does not belong to this project.")
            requirement_ids = _resolve_requirement_ids(conn, project_id, requirement_refs) if requirement_refs else []
            case_key = str(case.get("case_key") or "").strip()
            title = str(case.get("title") or "").strip()
            if not case_key or not title:
                raise ValueError("Test case requires case_key and title.")
            definition = {key: value for key, value in case.items()
                          if key not in {"case_key", "title", "test_type", "priority"}}
            conn.execute(
                """
                INSERT INTO platform_test_cases(
                    test_case_id,project_id,scenario_id,case_key,title,test_type,priority,version,definition
                ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s::jsonb)
                """,
                (test_case_id, project_id, scenario_id, case_key, title,
                 str(case.get("test_type") or "FUNCTIONAL"),
                 str(case.get("priority") or "MEDIUM").upper(), int(version),
                 json.dumps(definition, ensure_ascii=False)),
            )
            for requirement_id in requirement_ids:
                conn.execute(
                    """
                    INSERT INTO platform_test_case_requirements(project_id,test_case_id,requirement_id)
                    VALUES (%s,%s,%s)
                    """,
                    (project_id, test_case_id, requirement_id),
                )
        return test_case_id

    def save_synthetic_dataset(self, project_id: str, actor_id: str, name: str,
                                seed: str, fields: list[dict[str, Any]],
                                record_count: int = 1) -> str:
        from core.platform.test_data import generate_test_data
        if not 1 <= int(record_count) <= 1000:
            raise ValueError("record_count must be between 1 and 1000.")
        dataset_id = str(uuid.uuid4())
        records = [
            generate_test_data(fields, f"{seed}:{index}")
            for index in range(record_count)
        ]
        schema = {"fields": fields, "generator": "deterministic_synthetic_v1"}
        with self.connection_factory() as conn:
            _authorize(conn, project_id, actor_id, TEST_DESIGN)
            conn.execute(
                """
                INSERT INTO platform_test_data_sets(
                    dataset_id,project_id,name,seed,data_type,status,schema_definition,created_by
                ) VALUES (%s,%s,%s,%s,'SYNTHETIC','DRAFT',%s::jsonb,%s)
                """,
                (dataset_id, project_id, name, seed,
                 json.dumps(schema, ensure_ascii=False), actor_id),
            )
            for index, record in enumerate(records, start=1):
                conn.execute(
                    """
                    INSERT INTO platform_test_data_records(dataset_id,record_key,record_data)
                    VALUES (%s,%s,%s::jsonb)
                    """,
                    (dataset_id, f"DATA-{index:04d}", json.dumps(record, ensure_ascii=False)),
                )
        return dataset_id

    def create_defect(self, project_id: str, actor_id: str, defect: dict[str, Any]) -> str:
        defect_id = str(uuid.uuid4())
        severity = str(defect.get("severity") or "MEDIUM").upper()
        category = str(defect.get("category") or "UNKNOWN").upper()
        if severity not in {"CRITICAL", "HIGH", "MEDIUM", "LOW"}:
            raise ValueError("Unsupported defect severity.")
        if category not in {"APPLICATION", "DATA", "ENVIRONMENT", "TEST_DESIGN", "LOCATOR", "TIMEOUT", "FLAKY", "UNKNOWN"}:
            raise ValueError("Unsupported defect category.")
        with self.connection_factory() as conn:
            _authorize(conn, project_id, actor_id, EXECUTE)
            conn.execute(
                """
                INSERT INTO platform_defects(
                    defect_id,project_id,job_id,test_case_id,requirement_id,title,description,
                    severity,category,evidence,ai_hypotheses
                ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s::jsonb,%s::jsonb)
                """,
                (defect_id, project_id, defect.get("job_id"), defect.get("test_case_id"),
                 defect.get("requirement_id"), str(defect.get("title") or ""),
                 str(defect.get("description") or ""), severity, category,
                 json.dumps(defect.get("evidence") or [], ensure_ascii=False),
                 json.dumps(defect.get("ai_hypotheses") or [], ensure_ascii=False)),
            )
        return defect_id

    def update_defect_status(self, project_id: str, actor_id: str,
                             defect_id: str, status: str) -> None:
        new_status = status.upper()
        if new_status not in {"OPEN", "TRIAGED", "IN_PROGRESS", "FIXED", "RETEST", "CLOSED", "REJECTED"}:
            raise ValueError("Unsupported defect status.")
        with self.connection_factory() as conn:
            required_roles = TEST_REVIEW if new_status in {"CLOSED", "REJECTED"} else TEST_DESIGN
            _authorize(conn, project_id, actor_id, required_roles)
            row = conn.execute(
                """
                UPDATE platform_defects SET status=%s,updated_at=NOW()
                WHERE project_id=%s AND defect_id=%s RETURNING defect_id
                """,
                (new_status, project_id, defect_id),
            ).fetchone()
            if not row:
                raise PlatformValidationError("Defect not found in this project.")


    def bootstrap_workspace_project(self, workspace_id: str, workspace_name: str,
                                    project_id: str, project_name: str,
                                    actor_id: str, description: str = "") -> None:
        if not all(str(value).strip() for value in (
            workspace_id, workspace_name, project_id, project_name, actor_id
        )):
            raise ValueError("Workspace, project and authenticated actor are required.")
        with self.connection_factory() as conn:
            conn.execute(
                "INSERT INTO platform_workspaces(workspace_id,name) VALUES (%s,%s) ON CONFLICT(workspace_id) DO NOTHING",
                (workspace_id, workspace_name.strip()),
            )
            conn.execute(
                """
                INSERT INTO platform_workspace_memberships(workspace_id,user_id,role)
                VALUES (%s,%s,'OWNER')
                ON CONFLICT(workspace_id,user_id) DO NOTHING
                """,
                (workspace_id, actor_id),
            )
            membership = conn.execute(
                "SELECT role FROM platform_workspace_memberships WHERE workspace_id=%s AND user_id=%s",
                (workspace_id, actor_id),
            ).fetchone()
            if not membership or membership["role"] not in {"OWNER", "ADMIN"}:
                raise PermissionError("Only the workspace owner/admin can bootstrap a project.")
            conn.execute(
                """
                INSERT INTO platform_projects(project_id,workspace_id,name,description)
                VALUES (%s,%s,%s,%s)
                ON CONFLICT(project_id) DO NOTHING
                """,
                (project_id, workspace_id, project_name.strip(), description.strip()),
            )
            conn.execute(
                """
                INSERT INTO platform_project_memberships(project_id,user_id,role)
                VALUES (%s,%s,'PROJECT_ADMIN')
                ON CONFLICT(project_id,user_id) DO NOTHING
                """,
                (project_id, actor_id),
            )

    def list_accessible_projects(self, actor_id: str) -> list[dict[str, Any]]:
        with self.connection_factory() as conn:
            return list(conn.execute(
                """
                SELECT DISTINCT p.project_id,p.workspace_id,p.name,p.description,p.status
                FROM platform_projects p
                LEFT JOIN platform_project_memberships pm
                  ON pm.project_id=p.project_id AND pm.user_id=%s
                LEFT JOIN platform_workspace_memberships wm
                  ON wm.workspace_id=p.workspace_id AND wm.user_id=%s
                WHERE pm.user_id IS NOT NULL OR wm.user_id IS NOT NULL
                ORDER BY p.name,p.project_id
                """,
                (actor_id, actor_id),
            ).fetchall())

    def list_project_topology(self, project_id: str, actor_id: str) -> dict[str, Any]:
        with self.connection_factory() as conn:
            _authorize(conn, project_id, actor_id, {"PROJECT_ADMIN","TEST_LEAD","TESTER","VIEWER","OWNER","ADMIN"})
            systems = conn.execute(
                """
                SELECT s.system_id,s.name,s.system_type,m.module_id,m.name AS module_name,
                       m.description AS module_description,
                       ap.profile_version_id,ap.profile_id,ap.version AS profile_version
                FROM platform_systems s
                LEFT JOIN platform_modules m
                  ON m.project_id=s.project_id AND m.system_id=s.system_id
                LEFT JOIN LATERAL (
                    SELECT profile_version_id,profile_id,version
                    FROM platform_application_profiles
                    WHERE project_id=s.project_id AND system_id=s.system_id AND status='APPROVED'
                    ORDER BY version DESC LIMIT 1
                ) ap ON TRUE
                WHERE s.project_id=%s
                ORDER BY s.system_id,m.module_id
                """,
                (project_id,project_id),
            ).fetchall()
            environments = conn.execute(
                """
                SELECT environment_id,name,environment_type,status
                FROM platform_environments WHERE project_id=%s
                ORDER BY environment_id
                """,
                (project_id,),
            ).fetchall()
            connections = conn.execute(
                """
                SELECT environment_id,system_id,base_url,secret_ref,allowed_hosts,settings
                FROM platform_system_connections WHERE project_id=%s
                ORDER BY environment_id,system_id
                """,
                (project_id,),
            ).fetchall()
        by_system: dict[str, dict[str, Any]] = {}
        for row in systems:
            sid = str(row["system_id"])
            item = by_system.setdefault(sid,{
                "system_id":sid,"name":row["name"],"system_type":row["system_type"],
                "modules":[],"approved_profile_version_id":row["profile_version_id"] or "",
                "profile_id":row["profile_id"] or "",
            })
            if row["module_id"]:
                item["modules"].append({
                    "module_id":row["module_id"],"name":row["module_name"],
                    "description":row["module_description"] or "",
                })
        env_index: dict[str, dict[str, Any]] = {}
        for row in environments:
            env_index[str(row["environment_id"])] = {
                "environment_id":str(row["environment_id"]),
                "name":row["name"],"environment_type":row["environment_type"],
                "status":row["status"],"systems":{},
            }
        for row in connections:
            hosts=row["allowed_hosts"]
            settings=row["settings"]
            if isinstance(hosts,str): hosts=json.loads(hosts)
            if isinstance(settings,str): settings=json.loads(settings)
            env_index[str(row["environment_id"])]["systems"][str(row["system_id"])]={
                "base_url":row["base_url"],"secret_ref":row["secret_ref"] or "",
                "allowed_hosts":hosts or [],"settings":settings or {},
            }
        return {"systems":list(by_system.values()),"environments":list(env_index.values())}

    def list_approved_targets(self, project_id: str, actor_id: str) -> dict[str, list[str]]:
        with self.connection_factory() as conn:
            _authorize(conn, project_id, actor_id, {"PROJECT_ADMIN","TEST_LEAD","TESTER","VIEWER","OWNER","ADMIN"})
            rows=conn.execute(
                """
                SELECT DISTINCT t.system_id,t.target_id
                FROM platform_semantic_targets t
                JOIN platform_application_profiles p
                  ON p.project_id=t.project_id AND p.profile_version_id=t.profile_version_id
                WHERE t.project_id=%s AND t.verified=TRUE AND p.status='APPROVED'
                ORDER BY t.system_id,t.target_id
                """,(project_id,)
            ).fetchall()
        result: dict[str,list[str]]={}
        for row in rows:
            result.setdefault(str(row["system_id"]),[]).append(str(row["target_id"]))
        return result

    def list_workflows(self, project_id: str, actor_id: str) -> list[dict[str, Any]]:
        with self.connection_factory() as conn:
            _authorize(conn, project_id, actor_id, {"PROJECT_ADMIN","TEST_LEAD","TESTER","VIEWER","OWNER","ADMIN"})
            return list(conn.execute(
                """
                SELECT workflow_id,name,version,status,definition,created_at,updated_at
                FROM platform_workflows WHERE project_id=%s
                ORDER BY workflow_id,version DESC
                """,(project_id,)
            ).fetchall())

    def list_jobs(self, project_id: str, actor_id: str, limit: int = 100) -> list[dict[str, Any]]:
        with self.connection_factory() as conn:
            _authorize(conn, project_id, actor_id, {"PROJECT_ADMIN","TEST_LEAD","TESTER","VIEWER","OWNER","ADMIN"})
            return list(conn.execute(
                """
                SELECT job_id,workflow_id,workflow_version,environment_id,status,priority,
                       attempts,queued_at,started_at,finished_at,summary
                FROM platform_jobs WHERE project_id=%s
                ORDER BY queued_at DESC LIMIT %s
                """,(project_id,max(1,min(int(limit),500)))
            ).fetchall())

    def list_step_executions(self, project_id: str, actor_id: str,
                             job_id: str) -> list[dict[str, Any]]:
        with self.connection_factory() as conn:
            _authorize(conn, project_id, actor_id, {"PROJECT_ADMIN","TEST_LEAD","TESTER","VIEWER","OWNER","ADMIN"})
            if not conn.execute(
                "SELECT 1 FROM platform_jobs WHERE project_id=%s AND job_id=%s",
                (project_id,job_id)
            ).fetchone():
                raise PlatformValidationError("Job does not belong to this project.")
            return list(conn.execute(
                """
                SELECT step_id,system_id,module_id,status,attempt,started_at,finished_at,
                       duration_ms,message,outputs
                FROM platform_step_executions
                WHERE project_id=%s AND job_id=%s
                ORDER BY started_at,step_id,attempt
                """,(project_id,job_id)
            ).fetchall())

    def list_defects(self, project_id: str, actor_id: str) -> list[dict[str, Any]]:
        with self.connection_factory() as conn:
            _authorize(conn, project_id, actor_id, {"PROJECT_ADMIN","TEST_LEAD","TESTER","VIEWER","OWNER","ADMIN"})
            return list(conn.execute(
                """
                SELECT defect_id,title,severity,category,status,created_at,updated_at
                FROM platform_defects WHERE project_id=%s
                ORDER BY created_at DESC LIMIT 500
                """,(project_id,)
            ).fetchall())


    def list_platform_requirements(self, project_id: str, actor_id: str) -> list[dict[str, Any]]:
        with self.connection_factory() as conn:
            _authorize(conn, project_id, actor_id, {"PROJECT_ADMIN","TEST_LEAD","TESTER","VIEWER","OWNER","ADMIN"})
            return list(conn.execute(
                """
                SELECT requirement_id,requirement_key AS req_key,title,description,actor,
                       business_rules,acceptance_criteria,version,status,source_ref,evidence
                FROM platform_requirements WHERE project_id=%s
                ORDER BY requirement_key,version DESC
                """,(project_id,)
            ).fetchall())

    def list_platform_scenarios(self, project_id: str, actor_id: str) -> list[dict[str, Any]]:
        with self.connection_factory() as conn:
            _authorize(conn, project_id, actor_id, {"PROJECT_ADMIN","TEST_LEAD","TESTER","VIEWER","OWNER","ADMIN"})
            return list(conn.execute(
                """
                SELECT scenario_id,name,objective,scenario_type,version,definition,created_at
                FROM platform_scenarios WHERE project_id=%s ORDER BY created_at DESC
                """,(project_id,)
            ).fetchall())

    def list_profile_versions(self, project_id: str, actor_id: str) -> list[dict[str, Any]]:
        with self.connection_factory() as conn:
            _authorize(conn, project_id, actor_id, {"PROJECT_ADMIN","TEST_LEAD","TESTER","VIEWER","OWNER","ADMIN"})
            return list(conn.execute(
                """
                SELECT p.profile_version_id,p.system_id,p.profile_id,p.version,p.status,
                       p.created_at,p.approved_at,
                       (SELECT COUNT(*) FROM platform_profile_pages pg
                        WHERE pg.profile_version_id=p.profile_version_id) AS page_count,
                       (SELECT COUNT(*) FROM platform_semantic_targets t
                        WHERE t.profile_version_id=p.profile_version_id AND t.verified=TRUE) AS verified_target_count
                FROM platform_application_profiles p
                WHERE p.project_id=%s ORDER BY p.system_id,p.version DESC
                """,(project_id,)
            ).fetchall())

    def list_profile_pages(self, project_id: str, actor_id: str,
                           profile_version_id: str) -> list[dict[str, Any]]:
        with self.connection_factory() as conn:
            _authorize(conn, project_id, actor_id, {"PROJECT_ADMIN","TEST_LEAD","TESTER","VIEWER","OWNER","ADMIN"})
            if not conn.execute(
                "SELECT 1 FROM platform_application_profiles WHERE project_id=%s AND profile_version_id=%s",
                (project_id,profile_version_id)
            ).fetchone():
                raise PlatformValidationError("Profile version does not belong to this project.")
            return list(conn.execute(
                "SELECT page_id,route,name,evidence FROM platform_profile_pages WHERE profile_version_id=%s ORDER BY page_id",
                (profile_version_id,)
            ).fetchall())
