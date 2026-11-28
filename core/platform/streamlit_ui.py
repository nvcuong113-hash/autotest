from __future__ import annotations

import json
import os
import uuid
from dataclasses import replace
from typing import Any

import streamlit as st

from core.ai_provider import get_ai_status
from core.pg_db import connect
from core.platform.ai_planner import draft_workflow
from core.platform.contracts import PlatformValidationError, WorkflowSpec
from core.platform.job_queue import PostgresJobQueue
from core.platform.quality import summarize_quality
from core.platform.repository import PlatformRepository


def _platform_ready() -> tuple[bool, str]:
    if os.getenv("PLATFORM_UI_ENABLED", "false").strip().lower() not in {"1", "true", "yes"}:
        return False, "Tab đa hệ thống đang tắt. Chỉ bật sau khi cấu hình OIDC và áp dụng đủ migration."
    if not os.getenv("DATABASE_URL", "").strip():
        return False, "Chưa cấu hình DATABASE_URL."
    try:
        with connect() as conn:
            rows = conn.execute(
                "SELECT version FROM platform_schema_migrations"
            ).fetchall()
        versions = {str(row["version"]) for row in rows}
        required = {"0001_multi_system_platform", "0002_platform_security_profiles_quality"}
        if not required.issubset(versions):
            return False, "Schema đa hệ thống chưa được migrate đầy đủ trên database này."
    except Exception:
        return False, "Không đọc được trạng thái schema đa hệ thống. Chưa bật thao tác để tránh ghi nhầm database."
    return True, ""


def _authenticated_actor() -> str:
    try:
        user = st.user
        if not bool(getattr(user, "is_logged_in", False)):
            return ""
        email = str(getattr(user, "email", "") or "").strip().lower()
        return email
    except Exception:
        return ""


def _render_login_gate() -> str:
    actor = _authenticated_actor()
    if actor:
        return actor
    st.warning("Cần đăng nhập OIDC trước khi dùng không gian đa hệ thống. Không dùng actor ID dùng chung.")
    try:
        if "auth" in st.secrets and st.button("Đăng nhập bằng tài khoản tổ chức", type="primary"):
            st.login()
    except Exception:
        st.caption("Chưa cấu hình [auth] trong Streamlit secrets. Xem README_RENDER_SETUP.md.")
    return ""


def _render_bootstrap(repo: PlatformRepository, actor: str, legacy_project: dict[str, Any]) -> None:
    bootstrap_owner = os.getenv("PLATFORM_BOOTSTRAP_OWNER_EMAIL", "").strip().lower()
    if actor != bootstrap_owner or not bootstrap_owner:
        st.info("Tài khoản hiện tại chưa được cấp quyền vào Workspace nào. Liên hệ Workspace Owner để được cấp quyền.")
        return
    st.subheader("Khởi tạo Workspace và dự án QA")
    st.caption("Chỉ email bootstrap đã khai báo trên Render mới được tạo Workspace đầu tiên.")
    with st.form("platform_bootstrap_form"):
        workspace_name = st.text_input("Workspace", value="AutoTest QA Workspace")
        project_name = st.text_input("Dự án nền tảng", value=str(legacy_project.get("name") or "AutoTest Multi-System"))
        description = st.text_area("Mô tả", value=str(legacy_project.get("description") or ""))
        submitted = st.form_submit_button("Tạo Workspace và dự án", type="primary")
    if submitted:
        try:
            workspace_id = "ws-" + uuid.uuid5(uuid.NAMESPACE_URL, actor).hex[:20]
            project_id = str(uuid.uuid4())
            repo.bootstrap_workspace_project(
                workspace_id, workspace_name, project_id, project_name, actor, description
            )
            st.success("Đã khởi tạo Workspace và dự án. Tải lại trang để tiếp tục.")
            st.rerun()
        except Exception as exc:
            st.error(f"Không thể khởi tạo Workspace: {type(exc).__name__}: {exc}")


def _render_topology(repo: PlatformRepository, project_id: str, actor: str,
                     topology: dict[str, Any]) -> None:
    st.subheader("Đăng ký hệ thống và phân hệ")
    st.caption("Mỗi System/Module được định danh trong phạm vi Project. Không khai báo mật khẩu hoặc token tại đây.")
    with st.form("platform_register_system"):
        col1, col2, col3 = st.columns(3)
        system_id = col1.text_input("System ID", placeholder="erp")
        system_name = col2.text_input("Tên hệ thống", placeholder="ERP / Core Banking")
        system_type = col3.selectbox("Loại", ["WEB", "API", "DATABASE", "HYBRID"])
        modules_json = st.text_area(
            "Danh sách Module (JSON)",
            value='[{"module_id":"sales","name":"Bán hàng"},{"module_id":"invoice","name":"Hóa đơn"}]',
            height=110,
        )
        if st.form_submit_button("Lưu hệ thống", type="primary"):
            try:
                modules = json.loads(modules_json)
                if not isinstance(modules, list):
                    raise ValueError("Modules phải là một JSON array.")
                repo.register_system(project_id, actor, system_id.strip(), system_name.strip(), modules, system_type)
                st.success("Đã lưu hệ thống và danh sách phân hệ.")
                st.rerun()
            except Exception as exc:
                st.error(f"Không lưu được hệ thống: {type(exc).__name__}: {exc}")

    st.divider()
    st.subheader("Khai báo môi trường kiểm thử")
    with st.form("platform_register_environment"):
        col1, col2, col3 = st.columns(3)
        env_id = col1.text_input("Environment ID", placeholder="sit")
        env_name = col2.text_input("Tên môi trường", placeholder="SIT")
        env_type = col3.selectbox("Phân loại", ["SIT", "UAT", "STAGING", "DEV"])
        if st.form_submit_button("Lưu môi trường"):
            try:
                repo.register_environment(project_id, actor, env_id.strip(), env_name.strip(), env_type)
                st.success("Đã lưu môi trường.")
                st.rerun()
            except Exception as exc:
                st.error(f"Không lưu được môi trường: {type(exc).__name__}: {exc}")

    systems = topology.get("systems") or []
    environments = topology.get("environments") or []
    if systems and environments:
        st.divider()
        st.subheader("Kết nối hệ thống theo môi trường")
        env_map = {item["environment_id"]: item for item in environments}
        env_choice = st.selectbox("Môi trường cấu hình", list(env_map))
        system_map = {item["system_id"]: item for item in systems}
        system_choice = st.selectbox(
            "Hệ thống cần kết nối", list(system_map),
            format_func=lambda sid: f'{system_map[sid]["name"]} ({sid})'
        )
        current = env_map[env_choice].get("systems", {}).get(system_choice, {})
        default_url = str(current.get("base_url") or "")
        with st.form("platform_connection_form"):
            base_url = st.text_input("Base URL", value=default_url, placeholder="https://sit.example.internal")
            allowed_hosts = st.text_input(
                "Allowed hosts (JSON array)",
                value=json.dumps(current.get("allowed_hosts") or [], ensure_ascii=False),
                help="Phải khai báo đúng hostname; hệ thống sẽ từ chối host không nằm trong allowlist.",
            )
            secret_ref = st.text_input(
                "Secret reference (không nhập giá trị secret)",
                value=str(current.get("secret_ref") or ""),
                placeholder="secret://sit/erp-api",
            )
            settings_json = st.text_area(
                "Settings không nhạy cảm (JSON)",
                value=json.dumps(current.get("settings") or {}, ensure_ascii=False, indent=2),
                height=120,
            )
            if st.form_submit_button("Lưu kết nối"):
                try:
                    hosts = json.loads(allowed_hosts)
                    settings = json.loads(settings_json)
                    if not isinstance(hosts, list) or not isinstance(settings, dict):
                        raise ValueError("Allowed hosts phải là array; settings phải là object.")
                    repo.configure_connection(
                        project_id, actor, env_choice, system_choice, base_url.strip(),
                        [str(host) for host in hosts], secret_ref.strip(), settings
                    )
                    st.success("Đã lưu kết nối. Secret value không được lưu trong database.")
                    st.rerun()
                except Exception as exc:
                    st.error(f"Không lưu được kết nối: {type(exc).__name__}: {exc}")

    st.divider()
    st.subheader("Khai báo Secret Reference")
    st.caption("Với provider render_env, External key là TÊN biến môi trường trên Worker, không phải giá trị bí mật.")
    with st.form("platform_secret_form"):
        col1, col2, col3 = st.columns(3)
        secret_ref = col1.text_input("Secret ref", placeholder="secret://sit/erp-api")
        provider = col2.selectbox("Provider", ["render_env"])
        external_key = col3.text_input("External key", placeholder="ERP_API_TOKEN")
        if st.form_submit_button("Đăng ký secret reference"):
            try:
                repo.register_secret_reference(project_id, actor, secret_ref.strip(), provider, external_key.strip())
                st.success("Đã đăng ký tham chiếu secret.")
                st.rerun()
            except Exception as exc:
                st.error(f"Không đăng ký được secret ref: {type(exc).__name__}: {exc}")

    if systems:
        st.divider()
        st.write("**Topology hiện tại**")
        st.dataframe([
            {"System": item["system_id"], "Tên": item["name"], "Loại": item["system_type"],
             "Modules": ", ".join(module["module_id"] for module in item.get("modules", [])),
             "Approved Profile": item.get("approved_profile_version_id") or "Chưa có"}
            for item in systems
        ], use_container_width=True, hide_index=True)
    if environments:
        st.write("**Môi trường và kết nối**")
        st.dataframe([
            {"Environment": env["environment_id"], "Tên": env["name"],
             "Loại": env["environment_type"], "Trạng thái": env["status"],
             "Systems connected": ", ".join(sorted(env.get("systems", {}).keys()))}
            for env in environments
        ], use_container_width=True, hide_index=True)


def _render_workflow_studio(repo: PlatformRepository, project_id: str, actor: str,
                            topology: dict[str, Any]) -> None:
    st.subheader("Workflow Studio")
    st.caption("AI chỉ tạo bản nháp. Mọi workflow phải được review/approve trước khi đưa vào queue.")
    ai_status = get_ai_status()
    request = st.text_area(
        "Mô tả luồng nghiệp vụ E2E",
        placeholder="Ví dụ: Tạo hồ sơ trên ERP, đồng bộ sang ngân hàng, kiểm tra trạng thái bảo lãnh và đối chiếu mã tham chiếu.",
        height=100,
    )
    if st.button("✨ AI thiết kế Workflow", type="primary", disabled=not ai_status.configured or not topology.get("systems") or not topology.get("environments")):
        try:
            with st.spinner("AI đang thiết kế DAG theo topology đã khai báo..."):
                spec = draft_workflow(
                    request, topology, repo.list_approved_targets(project_id, actor)
                )
                spec = replace(
                    spec,
                    workflow_id="wf-" + uuid.uuid4().hex[:12],
                    project_id=project_id,
                    version=1,
                )
                st.session_state["platform_workflow_json"] = json.dumps(
                    spec.to_dict(), ensure_ascii=False, indent=2
                )
        except Exception as exc:
            st.error(f"Không tạo được Workflow: {type(exc).__name__}: {exc}")
    if not ai_status.configured:
        st.info("AI chưa cấu hình. Có thể nhập JSON Workflow thủ công.")
    default_json = st.session_state.get("platform_workflow_json", json.dumps({
        "workflow_id":"wf-example","project_id":project_id,"name":"E2E sample",
        "steps":[
            {"step_id":"step_1","system_id":"erp","module_id":"sales","adapter":"assertion",
             "action":"assert","inputs":{"left":"READY","right":"READY","operation":"equals"},
             "depends_on":[],"assertions":[]}
        ],
        "max_concurrency":1,"fail_fast":True
    },ensure_ascii=False,indent=2))
    workflow_json = st.text_area("Workflow JSON (có thể chỉnh sửa)", value=default_json, height=420, key="platform_workflow_editor")
    if st.button("Lưu Workflow bản nháp"):
        try:
            raw=json.loads(workflow_json)
            raw["project_id"]=project_id
            if not raw.get("workflow_id"):
                raw["workflow_id"]="wf-"+uuid.uuid4().hex[:12]
            spec=WorkflowSpec.from_dict(raw)
            known_modules={
                item["system_id"]:{module["module_id"] for module in item.get("modules",[])}
                for item in topology.get("systems",[])
            }
            repo.save_workflow_draft(project_id,actor,spec,known_modules)
            st.success(f"Đã lưu bản nháp {spec.workflow_id} v{spec.version}.")
            st.rerun()
        except Exception as exc:
            st.error(f"Workflow chưa hợp lệ hoặc không lưu được: {type(exc).__name__}: {exc}")

    workflows=repo.list_workflows(project_id,actor)
    if workflows:
        st.divider()
        st.subheader("Review và phê duyệt")
        drafts=[item for item in workflows if item["status"]=="DRAFT"]
        if drafts:
            choices={f'{item["workflow_id"]} · v{item["version"]} · {item["name"]}':item for item in drafts}
            selected=st.selectbox("Workflow bản nháp",list(choices))
            chosen=choices[selected]
            try:
                st.json(chosen["definition"])
            except Exception:
                pass
            if st.button("Phê duyệt Workflow",type="primary"):
                try:
                    repo.approve_workflow(project_id,actor,str(chosen["workflow_id"]),int(chosen["version"]))
                    st.success("Workflow đã được phê duyệt.")
                    st.rerun()
                except Exception as exc:
                    st.error(f"Chưa thể phê duyệt: {type(exc).__name__}: {exc}")
        st.dataframe([
            {"Workflow":item["workflow_id"],"Tên":item["name"],"Version":item["version"],"Trạng thái":item["status"]}
            for item in workflows
        ],use_container_width=True,hide_index=True)


def _render_execution(repo: PlatformRepository, project_id: str, actor: str,
                      topology: dict[str, Any]) -> None:
    st.subheader("Điều phối thực thi E2E")
    workflows=[item for item in repo.list_workflows(project_id,actor) if item["status"]=="APPROVED"]
    environments=[item for item in topology.get("environments",[]) if item["status"]=="ACTIVE"]
    if not workflows or not environments:
        st.info("Cần có Workflow đã phê duyệt và Environment ACTIVE trước khi tạo job.")
        return
    options={f'{item["workflow_id"]} · v{item["version"]} · {item["name"]}':item for item in workflows}
    selected=st.selectbox("Workflow",list(options))
    workflow=options[selected]
    env_options={f'{item["environment_id"]} · {item["name"]} ({item["environment_type"]})':item for item in environments}
    env_label=st.selectbox("Môi trường",list(env_options))
    environment=env_options[env_label]
    context_json=st.text_area("Test context (JSON)",value="{}",height=100)
    st.warning("Chỉ chọn DEV/SIT/UAT/STAGING. UI/API write actions mặc định bị khóa ở Worker; chỉ bật riêng sau khi duyệt rủi ro và dùng dữ liệu test.")
    if st.button("Đưa vào hàng đợi",type="primary"):
        try:
            context=json.loads(context_json)
            if not isinstance(context,dict):
                raise ValueError("Test context phải là JSON object.")
            queue=PostgresJobQueue(connect)
            job=repo.enqueue_approved_workflow(
                project_id,actor,str(workflow["workflow_id"]),int(workflow["version"]),
                str(environment["environment_id"]),queue,context,
                idempotency_key="ui-"+uuid.uuid4().hex,
            )
            st.success(f'Đã tạo job {job["job_id"]} · trạng thái {job["status"]}.')
            st.rerun()
        except Exception as exc:
            st.error(f"Không tạo được job: {type(exc).__name__}: {exc}")


def _render_quality(repo: PlatformRepository, project_id: str, actor: str) -> None:
    st.subheader("Execution History & Quality Gate")
    jobs=repo.list_jobs(project_id,actor,limit=100)
    if not jobs:
        st.info("Chưa có job E2E nào.")
        return
    st.dataframe([
        {"Job":item["job_id"],"Workflow":item["workflow_id"],"Version":item["workflow_version"],
         "Environment":item["environment_id"],"Status":item["status"],"Attempts":item["attempts"],
         "Queued":str(item["queued_at"]),"Finished":str(item["finished_at"] or "")}
        for item in jobs
    ],use_container_width=True,hide_index=True)
    job_choices={f'{item["job_id"]} · {item["status"]}':item for item in jobs}
    chosen=st.selectbox("Chi tiết Job",list(job_choices))
    job=job_choices[chosen]
    steps=repo.list_step_executions(project_id,actor,str(job["job_id"]))
    if steps:
        st.dataframe([
            {"Step":item["step_id"],"System":item["system_id"],"Module":item["module_id"],
             "Status":item["status"],"Attempt":item["attempt"],"Duration (ms)":item["duration_ms"],
             "Message":item["message"]}
            for item in steps
        ],use_container_width=True,hide_index=True)
    else:
        st.info("Job chưa có lịch sử Step. Nếu job đang QUEUED, kiểm tra Worker service.")
    summary=job.get("summary") or {}
    if isinstance(summary,str):
        try: summary=json.loads(summary)
        except Exception: summary={}
    defects=repo.list_defects(project_id,actor)
    quality=summarize_quality(
        [{"status":item["status"]} for item in steps],
        defects,
        {"uncovered_requirement_ids":["coverage_not_loaded"]} if not steps else {},
    )
    st.write("**Release Gate của job đã chọn**")
    st.metric("Trạng thái",quality["release_status"])
    st.json({
        "step_counts":quality["step_counts"],
        "completion_percent":quality["completion_percent"],
        "pass_rate_completed":quality["pass_rate_completed"],
        "open_defect_count":quality["open_defect_count"],
        "worker_job_status":job["status"],
        "job_summary":summary,
    })


def render_platform_ui(legacy_project: dict[str, Any]) -> None:
    st.header("Multi-System E2E Platform")
    st.caption("Không gian kiểm thử đa dự án, đa hệ thống và điều phối Workflow E2E.")
    ready, reason = _platform_ready()
    if not ready:
        st.info(reason)
        return
    actor=_render_login_gate()
    if not actor:
        return
    repo=PlatformRepository(connect)
    projects=repo.list_accessible_projects(actor)
    if not projects:
        _render_bootstrap(repo,actor,legacy_project)
        return
    project_map={f'{item["name"]} · {item["project_id"][:8]}':item for item in projects}
    selected=st.selectbox("Platform Project",list(project_map),key="platform_project_choice")
    project=project_map[selected]
    project_id=str(project["project_id"])
    st.caption(f'Workspace: {project["workspace_id"]} · Role: authenticated membership · Project ID: {project_id}')
    topology=repo.list_project_topology(project_id,actor)
    tabs=st.tabs(["Topology & Environments","Workflow Studio","Execution Queue","Quality & History"])
    with tabs[0]:
        _render_topology(repo,project_id,actor,topology)
    with tabs[1]:
        _render_workflow_studio(repo,project_id,actor,topology)
    with tabs[2]:
        _render_execution(repo,project_id,actor,topology)
    with tabs[3]:
        _render_quality(repo,project_id,actor)
