"""HTTP routes for P1 governance capabilities.

The module only parses parameters, applies authentication/authorization and maps
domain errors to HTTP statuses; business validation lives in the governance
service objects under ``robot_data_studio.governance``.
"""

from collections.abc import Callable
from typing import Annotated, Any

from fastapi import APIRouter, Body, Depends, HTTPException, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from robot_data_studio.governance.adapters import AdapterGovernanceService
from robot_data_studio.governance.annotation import AnnotationGovernanceService
from robot_data_studio.governance.batch import BatchGovernanceService
from robot_data_studio.governance.common import (
    GovernanceError,
    GovernanceValidationError,
    utc_now,
)
from robot_data_studio.governance.delivery import DeliveryGovernanceService
from robot_data_studio.governance.evidence import EvidenceGovernanceService
from robot_data_studio.governance.fields import FieldGovernanceService
from robot_data_studio.governance.model import ModelGovernanceService
from robot_data_studio.governance.review import ReviewGovernanceService
from robot_data_studio.identity import Actor
from robot_data_studio.projects.nestjs_client import set_project_authorization_grade
from robot_data_studio.labeling.operator_registry import (
    AnnotationOperatorRegistry,
    OperatorCapabilityError,
    OperatorManifestError,
    OperatorNotFound,
    OperatorResolveRequest,
    OperatorVersionConflict,
)
from robot_data_studio.labeling.prompt_registry import (
    PromptTemplateError,
    PromptTemplateNotFound,
    PromptTemplateRegistry,
    PromptVersionConflict,
)
from robot_data_studio.quality.review_arbitration import (
    ArbitrationStateError,
    InvalidReviewError,
    QueueStateError,
    ReviewArbitrationError,
    SamplingConfigConflictError,
    SamplingConfigError,
)
from robot_data_studio.quality.field_dictionary import FieldDictionaryConflictError


def _structured_content(payload: dict[str, Any]) -> dict[str, Any]:
    content = dict(payload)
    content["detail"] = dict(payload)
    return content


async def _governance_error_handler(_request: Request, error: Exception) -> JSONResponse:
    assert isinstance(error, GovernanceError)
    return JSONResponse(
        status_code=error.status_code,
        content=_structured_content(error.detail()),
    )


def _domain_error_response(error: Exception) -> JSONResponse | None:
    if isinstance(error, GovernanceError):
        return JSONResponse(
            status_code=error.status_code,
            content=_structured_content(error.detail()),
        )
    if isinstance(error, ReviewArbitrationError):
        if isinstance(
            error,
            (QueueStateError, ArbitrationStateError, SamplingConfigConflictError),
        ):
            status = 409
        else:
            status = 422
        code = "validation_error" if status == 422 else "conflict"
        if isinstance(error, InvalidReviewError):
            code = "invalid_review"
        elif isinstance(error, SamplingConfigError):
            code = "invalid_configuration"
        elif isinstance(
            error, (QueueStateError, ArbitrationStateError)
        ):
            code = "invalid_transition"
        return JSONResponse(
            status_code=status,
            content=_structured_content(
                {"error": code, "message": str(error) or error.__class__.__name__}
            ),
        )
    return None


async def _review_error_handler(request: Request, error: Exception) -> JSONResponse:
    response = _domain_error_response(error)
    if response is None:
        raise error
    return response


async def _request_validation_handler(
    _request: Request, error: Exception
) -> JSONResponse:
    assert isinstance(error, RequestValidationError)
    errors = error.errors()
    first = errors[0] if errors else {}
    field = ".".join(str(part) for part in first.get("loc", ())) or "body"
    message = f"{field}: {first.get('msg', 'invalid value')}"
    return JSONResponse(
        status_code=422,
        content={
            "error": "validation_error",
            "message": message,
            "field": field,
            "detail": jsonable_encoder(errors),
        },
    )


def install_governance_error_handlers(app: Any) -> None:
    """Install structured 422/409 handlers shared by all governance routes."""
    app.add_exception_handler(GovernanceError, _governance_error_handler)
    app.add_exception_handler(ReviewArbitrationError, _review_error_handler)
    app.add_exception_handler(RequestValidationError, _request_validation_handler)


def register_governance_routes(
    app: Any,
    project_router: APIRouter,
    *,
    service: Any,
    require_login: Callable[[Request], Actor],
    require_admin: Callable[[Request], Actor],
    delivery_service: DeliveryGovernanceService | None = None,
    annotation_service: AnnotationGovernanceService | None = None,
) -> None:
    """Register all governance endpoints on the project-scoped router and app."""
    install_governance_error_handlers(app)
    review = ReviewGovernanceService(service)
    delivery = delivery_service or DeliveryGovernanceService(service)
    model = ModelGovernanceService(service)
    batch = BatchGovernanceService(service)
    fields = FieldGovernanceService(service)
    evidence = EvidenceGovernanceService(service)
    adapters = AdapterGovernanceService()
    annotation = annotation_service or AnnotationGovernanceService(service)

    def operator_registry(project_id: str) -> AnnotationOperatorRegistry:
        return AnnotationOperatorRegistry(service.project_artifact_dir(project_id))

    def prompt_registry(project_id: str) -> PromptTemplateRegistry:
        return PromptTemplateRegistry(service.project_artifact_dir(project_id))

    @project_router.get("/api/projects/{project_id}/prompt-templates")
    def list_prompt_templates(project_id: str) -> dict[str, Any]:
        return prompt_registry(project_id).list()

    @project_router.post("/api/projects/{project_id}/prompt-templates", status_code=201)
    def register_prompt_template(
        project_id: str,
        payload: Annotated[dict[str, Any], Body(...)],
        actor: Annotated[Actor, Depends(require_admin)],
    ) -> dict[str, Any]:
        registry = prompt_registry(project_id)
        try:
            return registry.register(
                template_id=payload.get("template_id"),
                version=payload.get("version"),
                content=payload.get("content"),
                created_by=actor.label,
                created_at=utc_now(),
            )
        except PromptVersionConflict as error:
            raise HTTPException(status_code=409, detail=str(error)) from error
        except PromptTemplateError as error:
            raise HTTPException(status_code=400, detail=str(error)) from error

    @project_router.get(
        "/api/projects/{project_id}/prompt-templates/{template_id}/versions/{version}"
    )
    def get_prompt_template(
        project_id: str, template_id: str, version: str
    ) -> dict[str, Any]:
        try:
            return prompt_registry(project_id).get(template_id, version)
        except PromptTemplateNotFound as error:
            raise HTTPException(status_code=404, detail=str(error)) from error

    @project_router.post(
        "/api/projects/{project_id}/prompt-templates/{template_id}/versions/{version}/activate"
    )
    def activate_prompt_template(
        project_id: str,
        template_id: str,
        version: str,
        actor: Annotated[Actor, Depends(require_admin)],
    ) -> dict[str, Any]:
        try:
            model.require_gate_verdict(project_id, version)
            return prompt_registry(project_id).set_active(
                template_id, version, active=True, actor=actor.label, at=utc_now()
            )
        except PromptTemplateNotFound as error:
            raise HTTPException(status_code=404, detail=str(error)) from error

    @project_router.post(
        "/api/projects/{project_id}/prompt-templates/{template_id}/versions/{version}/deactivate"
    )
    def deactivate_prompt_template(
        project_id: str,
        template_id: str,
        version: str,
        actor: Annotated[Actor, Depends(require_admin)],
    ) -> dict[str, Any]:
        try:
            return prompt_registry(project_id).set_active(
                template_id, version, active=False, actor=actor.label, at=utc_now()
            )
        except PromptTemplateNotFound as error:
            raise HTTPException(status_code=404, detail=str(error)) from error

    @project_router.get("/api/projects/{project_id}/annotation-operators")
    def list_annotation_operators(project_id: str) -> dict[str, Any]:
        return operator_registry(project_id).list()

    @project_router.post(
        "/api/projects/{project_id}/annotation-operators", status_code=201
    )
    def register_annotation_operator(
        project_id: str, payload: Annotated[dict[str, Any], Body(...) ]
    ) -> dict[str, Any]:
        registry = operator_registry(project_id)
        operator_id = str(payload.get("operator_id", "unknown"))
        version = str(payload.get("version", "unknown"))
        try:
            return registry.register(payload)
        except OperatorManifestError as error:
            registry.record_refusal(operator_id, version, str(error))
            raise HTTPException(status_code=400, detail=str(error)) from error
        except OperatorVersionConflict as error:
            registry.record_refusal(operator_id, version, str(error))
            raise HTTPException(status_code=409, detail=str(error)) from error

    @project_router.get(
        "/api/projects/{project_id}/annotation-operators/{operator_id}/versions/{version}"
    )
    def get_annotation_operator(
        project_id: str, operator_id: str, version: str
    ) -> dict[str, Any]:
        try:
            return operator_registry(project_id).get(operator_id, version)
        except OperatorNotFound as error:
            raise HTTPException(status_code=404, detail=str(error)) from error

    @project_router.post(
        "/api/projects/{project_id}/annotation-operators/{operator_id}/versions/{version}/resolve"
    )
    def resolve_annotation_operator(
        project_id: str,
        operator_id: str,
        version: str,
        payload: Annotated[OperatorResolveRequest, Body(...)],
    ) -> dict[str, Any]:
        try:
            return operator_registry(project_id).resolve(
                operator_id,
                version,
                input_types=payload.input_types,
                windowed=payload.windowed,
                multi_frame=payload.multi_frame,
                gpu=payload.gpu,
            )
        except OperatorNotFound as error:
            raise HTTPException(status_code=404, detail=str(error)) from error
        except OperatorCapabilityError as error:
            raise HTTPException(status_code=400, detail=str(error)) from error

    @project_router.post(
        "/api/projects/{project_id}/annotation-operators/{operator_id}/versions/{version}/activate"
    )
    def activate_annotation_operator(
        project_id: str, operator_id: str, version: str
    ) -> dict[str, Any]:
        try:
            return operator_registry(project_id).set_active(operator_id, version, True)
        except OperatorNotFound as error:
            operator_registry(project_id).record_refusal(operator_id, version, str(error))
            raise HTTPException(status_code=404, detail=str(error)) from error
        except OperatorVersionConflict as error:
            operator_registry(project_id).record_refusal(operator_id, version, str(error))
            raise HTTPException(status_code=409, detail=str(error)) from error

    @project_router.post(
        "/api/projects/{project_id}/annotation-operators/{operator_id}/versions/{version}/deactivate"
    )
    def deactivate_annotation_operator(
        project_id: str, operator_id: str, version: str
    ) -> dict[str, Any]:
        try:
            return operator_registry(project_id).set_active(operator_id, version, False)
        except OperatorNotFound as error:
            operator_registry(project_id).record_refusal(operator_id, version, str(error))
            raise HTTPException(status_code=404, detail=str(error)) from error
        except OperatorVersionConflict as error:
            operator_registry(project_id).record_refusal(operator_id, version, str(error))
            raise HTTPException(status_code=409, detail=str(error)) from error

    @project_router.get("/api/projects/{project_id}/episodes/{episode_index}/arbitration")
    def get_arbitration(
        project_id: str,
        episode_index: int,
        actor: Annotated[Actor, Depends(require_login)],
    ) -> dict[str, Any]:
        return review.get_arbitration(project_id, episode_index)

    @project_router.post(
        "/api/projects/{project_id}/episodes/{episode_index}/arbitration",
        status_code=201,
    )
    def post_arbitration(
        project_id: str,
        episode_index: int,
        payload: Annotated[Any, Body(...)],
        actor: Annotated[Actor, Depends(require_login)],
    ) -> dict[str, Any]:
        return review.open_arbitration(project_id, episode_index, payload, actor)

    @project_router.post(
        "/api/projects/{project_id}/episodes/{episode_index}/arbitration/conclude"
    )
    def post_arbitration_conclude(
        project_id: str,
        episode_index: int,
        payload: Annotated[Any, Body(...)],
        actor: Annotated[Actor, Depends(require_login)],
    ) -> dict[str, Any]:
        return review.conclude_arbitration(project_id, episode_index, payload, actor)

    @project_router.get("/api/projects/{project_id}/review-queue")
    def get_review_queue(
        project_id: str,
        actor: Annotated[Actor, Depends(require_login)],
        status: str | None = None,
        assignee: str | None = None,
    ) -> dict[str, Any]:
        return review.get_queue(project_id, status=status, assignee=assignee)

    @project_router.post("/api/projects/{project_id}/review-queue", status_code=201)
    def post_review_queue(
        project_id: str,
        payload: Annotated[Any, Body(...)],
        actor: Annotated[Actor, Depends(require_login)],
    ) -> dict[str, Any]:
        return review.create_queue_item(project_id, payload, actor)

    @project_router.post(
        "/api/projects/{project_id}/review-queue/{item_id}/transitions"
    )
    def post_review_queue_transition(
        project_id: str,
        item_id: str,
        payload: Annotated[Any, Body(...)],
        actor: Annotated[Actor, Depends(require_login)],
    ) -> dict[str, Any]:
        return review.transition_queue_item(project_id, item_id, payload, actor)

    @project_router.get("/api/projects/{project_id}/review-sampling/config")
    def get_sampling_config(
        project_id: str,
        actor: Annotated[Actor, Depends(require_login)],
    ) -> dict[str, Any]:
        return review.get_sampling_config(project_id)

    @project_router.post(
        "/api/projects/{project_id}/review-sampling/config/versions",
        status_code=201,
    )
    def post_sampling_version(
        project_id: str,
        payload: Annotated[Any, Body(...)],
        actor: Annotated[Actor, Depends(require_login)],
    ) -> dict[str, Any]:
        return review.create_sampling_version(project_id, payload, actor)

    @project_router.post("/api/projects/{project_id}/review-sampling/config/rollback")
    def post_sampling_rollback(
        project_id: str,
        payload: Annotated[Any, Body(...)],
        actor: Annotated[Actor, Depends(require_login)],
    ) -> dict[str, Any]:
        return review.rollback_sampling_config(project_id, payload, actor)

    @project_router.get("/api/projects/{project_id}/review-sampling/report")
    def get_sampling_report(
        project_id: str,
        actor: Annotated[Actor, Depends(require_login)],
        month: str = "",
    ) -> dict[str, Any]:
        return review.sampling_report(project_id, month)

    @project_router.get("/api/projects/{project_id}/delivery/audit-dashboard")
    def get_delivery_audit_dashboard(
        project_id: str,
        actor: Annotated[Actor, Depends(require_login)],
        source: str | None = None,
        task: str | None = None,
        scene: str | None = None,
        severity: str | None = None,
    ) -> dict[str, Any]:
        return delivery.audit_dashboard(
            project_id, source=source, task=task, scene=scene, severity=severity
        )

    @project_router.get("/api/projects/{project_id}/delivery/data-card")
    def get_delivery_data_card(
        project_id: str,
        actor: Annotated[Actor, Depends(require_login)],
    ) -> dict[str, Any]:
        return delivery.data_card(project_id)

    @project_router.get("/api/projects/{project_id}/delivery/self-check")
    def get_delivery_self_check(
        project_id: str,
        actor: Annotated[Actor, Depends(require_login)],
    ) -> dict[str, Any]:
        return delivery.self_check(project_id)

    @project_router.get("/api/projects/{project_id}/delivery/authorization")
    def get_delivery_authorization(
        project_id: str,
        actor: Annotated[Actor, Depends(require_login)],
    ) -> dict[str, Any]:
        return delivery.get_authorization(project_id, actor)

    @project_router.put("/api/projects/{project_id}/delivery/authorization")
    def put_delivery_authorization(
        project_id: str,
        payload: Annotated[Any, Body(...)],
        actor: Annotated[Actor, Depends(require_login)],
        request: Request,
    ) -> dict[str, Any]:
        project_uuid = delivery.projects.project_uuid(project_id)
        sync_main_site = None
        if project_uuid:
            cookie_header = request.headers.get("cookie", "")

            def sync_main_site(grade: str) -> None:
                set_project_authorization_grade(
                    project_uuid,
                    grade,
                    cookie_header,
                )

        return delivery.update_authorization(
            project_id,
            payload,
            actor,
            sync_main_site=sync_main_site,
        )

    @project_router.get("/api/projects/{project_id}/delivery/grading-basis")
    def get_delivery_grading_basis(
        project_id: str,
        actor: Annotated[Actor, Depends(require_login)],
    ) -> dict[str, Any]:
        return delivery.grading_basis(project_id)

    @project_router.get("/api/projects/{project_id}/delivery/package")
    def get_delivery_package(
        project_id: str,
        actor: Annotated[Actor, Depends(require_login)],
    ) -> dict[str, Any]:
        return delivery.package_status(project_id)

    @project_router.post(
        "/api/projects/{project_id}/delivery/package", status_code=201
    )
    def post_delivery_package(
        project_id: str,
        payload: Annotated[Any, Body(...)],
        actor: Annotated[Actor, Depends(require_login)],
    ) -> dict[str, Any]:
        return delivery.assemble_package(project_id, payload, actor)

    # ── model governance ────────────────────────────────────────────────
    @project_router.get("/api/projects/{project_id}/model-governance/runs")
    def get_model_runs(
        project_id: str,
        actor: Annotated[Actor, Depends(require_login)],
    ) -> dict[str, Any]:
        return model.list_runs(project_id)

    @project_router.get("/api/projects/{project_id}/model-governance/comparisons")
    def get_model_comparisons(
        project_id: str,
        actor: Annotated[Actor, Depends(require_login)],
        run_ids: str | None = None,
    ) -> dict[str, Any]:
        return model.compare_runs(project_id, run_ids)

    @project_router.get("/api/projects/{project_id}/model-governance/diff")
    def get_model_diff(
        project_id: str,
        actor: Annotated[Actor, Depends(require_login)],
        from_run: str | None = None,
        to_run: str | None = None,
    ) -> dict[str, Any]:
        return model.diff_runs(project_id, from_run=from_run, to_run=to_run)

    @project_router.post(
        "/api/projects/{project_id}/model-governance/reruns", status_code=201
    )
    def post_model_rerun(
        project_id: str,
        payload: Annotated[Any, Body(...)],
        actor: Annotated[Actor, Depends(require_login)],
    ) -> dict[str, Any]:
        return model.rerun(project_id, payload, actor)

    @project_router.post(
        "/api/projects/{project_id}/model-governance/multi-model-runs",
        status_code=201,
    )
    def post_multi_model_run(
        project_id: str,
        payload: Annotated[Any, Body(...)],
        actor: Annotated[Actor, Depends(require_login)],
    ) -> dict[str, Any]:
        return model.run_multi_model_batch(project_id, payload, actor)

    @project_router.get("/api/projects/{project_id}/model-governance/models")
    def get_models(
        project_id: str,
        actor: Annotated[Actor, Depends(require_login)],
    ) -> dict[str, Any]:
        return model.list_models(project_id)

    @project_router.post(
        "/api/projects/{project_id}/model-governance/models", status_code=201
    )
    def post_model_version(
        project_id: str,
        payload: Annotated[Any, Body(...)],
        actor: Annotated[Actor, Depends(require_login)],
    ) -> dict[str, Any]:
        return model.register_model_version(project_id, payload, actor)

    @project_router.post(
        "/api/projects/{project_id}/model-governance/models/{model_id}"
        "/versions/{version}/deprecate"
    )
    def post_model_deprecate(
        project_id: str,
        model_id: str,
        version: str,
        payload: Annotated[Any, Body(...)],
        actor: Annotated[Actor, Depends(require_login)],
    ) -> dict[str, Any]:
        return model.deprecate_model_version(
            project_id, model_id, version, payload, actor
        )

    @project_router.post(
        "/api/projects/{project_id}/model-governance/models/{model_id}/rollback"
    )
    def post_model_rollback(
        project_id: str,
        model_id: str,
        payload: Annotated[Any, Body(...)],
        actor: Annotated[Actor, Depends(require_login)],
    ) -> dict[str, Any]:
        return model.rollback_model(project_id, model_id, payload, actor)

    @project_router.post("/api/projects/{project_id}/model-governance/gate")
    def post_model_gate(
        project_id: str,
        payload: Annotated[Any, Body(...)],
        actor: Annotated[Actor, Depends(require_login)],
    ) -> dict[str, Any]:
        return model.evaluate_gate(project_id, payload, actor)

    @project_router.get("/api/projects/{project_id}/model-governance/gate-config")
    def get_gate_config(
        project_id: str,
        actor: Annotated[Actor, Depends(require_login)],
    ) -> dict[str, Any]:
        return model.get_gate_config(project_id)

    @project_router.post(
        "/api/projects/{project_id}/model-governance/gate-config/versions",
        status_code=201,
    )
    def post_gate_config_version(
        project_id: str,
        payload: Annotated[Any, Body(...)],
        actor: Annotated[Actor, Depends(require_login)],
    ) -> dict[str, Any]:
        try:
            return model.create_gate_config_version(project_id, payload, actor)
        except GovernanceValidationError as error:
            if error.field == "review_types":
                raise HTTPException(status_code=400, detail=str(error)) from error
            raise

    @project_router.post(
        "/api/projects/{project_id}/model-governance/gate-config/rollback"
    )
    def post_gate_config_rollback(
        project_id: str,
        payload: Annotated[Any, Body(...)],
        actor: Annotated[Actor, Depends(require_login)],
    ) -> dict[str, Any]:
        return model.rollback_gate_config(project_id, payload, actor)

    # ── batch orchestration ─────────────────────────────────────────────
    @project_router.get("/api/projects/{project_id}/batch-jobs")
    def get_batch_jobs(
        project_id: str,
        actor: Annotated[Actor, Depends(require_login)],
    ) -> dict[str, Any]:
        return batch.list_jobs(project_id)

    @project_router.post("/api/projects/{project_id}/batch-jobs", status_code=201)
    def post_batch_job(
        project_id: str,
        payload: Annotated[Any, Body(...)],
        actor: Annotated[Actor, Depends(require_login)],
    ) -> dict[str, Any]:
        return batch.create_job(project_id, payload, actor)

    @project_router.get("/api/projects/{project_id}/batch-jobs/{job_id}")
    def get_batch_job(
        project_id: str,
        job_id: str,
        actor: Annotated[Actor, Depends(require_login)],
    ) -> dict[str, Any]:
        return batch.get_job(project_id, job_id)

    @project_router.post(
        "/api/projects/{project_id}/batch-jobs/{job_id}/resume"
    )
    def post_batch_resume(
        project_id: str,
        job_id: str,
        payload: Annotated[Any, Body(...)],
        actor: Annotated[Actor, Depends(require_login)],
    ) -> dict[str, Any]:
        return batch.resume_job(project_id, job_id, payload, actor)

    @project_router.post(
        "/api/projects/{project_id}/batch-jobs/{job_id}/continue"
    )
    def post_batch_continue(
        project_id: str,
        job_id: str,
        payload: Annotated[Any, Body(...)],
        actor: Annotated[Actor, Depends(require_login)],
    ) -> dict[str, Any]:
        return batch.continue_job(project_id, job_id, payload, actor)

    @project_router.post("/api/projects/{project_id}/batch-jobs/{job_id}/cancel")
    def post_batch_cancel(
        project_id: str,
        job_id: str,
        payload: Annotated[Any, Body(...)],
        actor: Annotated[Actor, Depends(require_login)],
    ) -> dict[str, Any]:
        return batch.cancel_job(project_id, job_id, payload, actor)

    # ── golden and multimodal evidence status ───────────────────────────
    @project_router.get("/api/projects/{project_id}/golden")
    def get_golden_status(
        project_id: str,
        actor: Annotated[Actor, Depends(require_login)],
        corpus_id: str | None = None,
        version: str | None = None,
    ) -> dict[str, Any]:
        return evidence.golden_status(
            project_id, corpus_id=corpus_id, version=version
        )

    @project_router.get(
        "/api/projects/{project_id}/episodes/{episode_index}/multimodal-evidence"
    )
    def get_multimodal_evidence(
        project_id: str,
        episode_index: int,
        actor: Annotated[Actor, Depends(require_login)],
        adapter_id: str | None = None,
        version: str | None = None,
    ) -> dict[str, Any]:
        return evidence.multimodal_status(
            project_id,
            episode_index,
            adapter_id=adapter_id,
            version=version,
        )

    # ── field dictionary and consistency ────────────────────────────────
    @project_router.get("/api/projects/{project_id}/field-dictionary")
    def get_field_dictionary(
        project_id: str,
        actor: Annotated[Actor, Depends(require_login)],
        dictionary_id: str | None = None,
        version: str | None = None,
    ) -> dict[str, Any]:
        return fields.get_dictionary(
            project_id, dictionary_id=dictionary_id, version=version
        )

    @project_router.post(
        "/api/projects/{project_id}/field-dictionary", status_code=201
    )
    def register_field_dictionary(
        project_id: str,
        actor: Annotated[Actor, Depends(require_login)],
        payload: Annotated[dict[str, Any], Body(...)],
    ) -> dict[str, Any]:
        try:
            registered = fields.register_dictionary(project_id, payload)
        except KeyError as error:
            raise HTTPException(status_code=404, detail=str(error)) from error
        except FieldDictionaryConflictError as error:
            raise HTTPException(status_code=409, detail=str(error)) from error
        except ValueError as error:
            raise HTTPException(status_code=422, detail=str(error)) from error
        return {
            "status": "recorded",
            "dictionary_id": registered.dictionary_id,
            "version": registered.version,
            "dictionary_digest": registered.content_digest(),
            "field_count": len(registered.fields),
        }

    @project_router.get("/api/projects/{project_id}/field-consistency")
    def get_field_consistency(
        project_id: str,
        actor: Annotated[Actor, Depends(require_login)],
        dictionary_id: str | None = None,
        version: str | None = None,
    ) -> dict[str, Any]:
        return fields.get_consistency(
            project_id, dictionary_id=dictionary_id, version=version
        )

    # ── dense annotation, windows and subgoal report ───────────────────
    @project_router.get(
        "/api/projects/{project_id}/episodes/{episode_index}/label-windows"
    )
    def get_label_windows(
        project_id: str,
        episode_index: int,
        actor: Annotated[Actor, Depends(require_login)],
        window_seconds: float | None = None,
        overlap_seconds: float | None = None,
    ) -> dict[str, Any]:
        return annotation.label_windows(
            project_id,
            episode_index,
            window_seconds=window_seconds,
            overlap_seconds=overlap_seconds,
        )

    @project_router.post(
        "/api/projects/{project_id}/episodes/{episode_index}/label-windows"
    )
    def execute_label_windows(
        project_id: str,
        episode_index: int,
        actor: Annotated[Actor, Depends(require_login)],
        window_seconds: float | None = None,
        overlap_seconds: float | None = None,
    ) -> dict[str, Any]:
        return annotation.execute_label_windows(
            project_id,
            episode_index,
            window_seconds=window_seconds,
            overlap_seconds=overlap_seconds,
        )

    @project_router.get(
        "/api/projects/{project_id}/episodes/{episode_index}/subgoal-report"
    )
    def get_subgoal_report(
        project_id: str,
        episode_index: int,
        actor: Annotated[Actor, Depends(require_login)],
    ) -> dict[str, Any]:
        return annotation.subgoal_report(project_id, episode_index)

    # ── adapter catalog (login required, no project scope) ──────────────
    @app.get("/api/adapters")
    def get_adapters(
        actor: Annotated[Actor, Depends(require_login)],
        format_id: str | None = None,
    ) -> dict[str, Any]:
        if format_id is not None:
            return adapters.get_adapter(format_id)
        return adapters.list_adapters()

    del require_admin  # admin checks that need denial audits happen in delivery service
