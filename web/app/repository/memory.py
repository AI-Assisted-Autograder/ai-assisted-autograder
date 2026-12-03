"""In-memory IGradingRepository, so the API and its callers test offline.

Not thread-safe, and holds only the columns the implemented methods use.
"""

import uuid
from copy import deepcopy
from dataclasses import dataclass, field
from datetime import datetime, timezone
from decimal import Decimal

from app.assignment_context import check_context
from app.feedback_config import RubricInput
from app.models import AI_STATUSES, GRADING_MODES, TEST_STATUSES
from app.repository.base import (
    Action,
    ActionResult,
    AssignmentConfig,
    AssignmentResults,
    AssignmentSummary,
    ConflictError,
    ContextFile,
    FailedTestFeedback,
    FeedbackDetail,
    FeedbackPackage,
    FeedbackResult,
    FeedbackReview,
    IGradingRepository,
    NotFoundError,
    PittCredential,
    PittSettings,
    ProviderConfig,
    ResultCell,
    ResultColumn,
    ResultRow,
    RubricConfig,
    SelectedFeedback,
    SubmissionDetail,
    SubmissionLocator,
    SubmissionRef,
    SubmissionSummary,
    SubmissionTargetRef,
    TargetConfig,
    TargetDetail,
    TargetFeedback,
    TargetSubmission,
    TargetSubmissions,
    TargetSummary,
    TargetTestOutcome,
    TestResultRecord,
    UnknownTargetError,
    assignment_sort_key,
    check_ai_mode,
    check_assignment_fields,
    check_gradable,
    check_review,
    check_target_analysis,
    check_test_outcomes,
    check_target_fields,
    clean,
    derive_action,
    feedback_history_only,
    feedback_sort_key,
    is_deduction,
    required,
    result_sort_key,
    sort_key,
    student_sort_key,
    summarize,
    summarize_target,
    target_status,
    to_decimal,
)
from app.pitt_settings import PITT_MODELS, validate_pitt_model


@dataclass
class _Course:
    id: uuid.UUID
    name: str
    term: str | None


@dataclass
class _Assignment:
    id: uuid.UUID
    grading_mode: str
    platform: str
    platform_assignment_id: str
    language: str
    name: str | None
    is_active: bool = True
    course_id: uuid.UUID | None = None
    context_notes: str | None = None
    ai_mode: str | None = None
    assignment_token: uuid.UUID = field(default_factory=uuid.uuid4, repr=False)


@dataclass
class _GradingTarget:
    id: uuid.UUID
    assignment_id: uuid.UUID
    identifier: str
    display_order: int | None
    kind: str
    max_score: Decimal | None
    analysis_config: dict = field(default_factory=dict)


@dataclass
class _Rubric:
    id: uuid.UUID
    grading_target_id: uuid.UUID
    version: int
    criteria_text: str | None
    feedback_guidance: str | None
    is_current: bool


@dataclass
class _LlmProviderConfig:
    provider: str
    model_name: str
    is_enabled: bool
    is_primary: bool
    engine: str = "vertex"


@dataclass
class _Submission:
    id: uuid.UUID
    assignment_id: uuid.UUID
    platform_submission_id: str
    submitted_at: datetime
    student_identifier: str | None
    ai_authorized_at: datetime | None = None
    ai_graded_submitted_at: datetime | None = None
    ai_status: str | None = None
    is_active_attempt: bool | None = None


@dataclass
class _SubmissionTarget:
    id: uuid.UUID
    submission_id: uuid.UUID
    grading_target_id: uuid.UUID
    ai_needed: bool = True
    completed_at: datetime | None = None
    last_error: str | None = None
    agreement_score: Decimal | None = None
    score_spread: Decimal | None = None
    selection_reason: str | None = None


@dataclass
class _TestResult:
    submission_target_id: uuid.UUID
    status: str
    functional_test_feedback: str | None
    recorded_at: datetime
    run_id: str | None = None


@dataclass
class _AiFeedback:
    submission_target_id: uuid.UUID
    rubric_id: uuid.UUID
    provider: str
    model_name: str
    prompt_version: str | None
    body: str
    suggested_score: Decimal | None
    confidence: Decimal | None
    is_selected: bool
    input_tokens: int | None
    output_tokens: int | None
    cache_digest: str | None
    cached_result: dict | None
    failed_tests: tuple[FailedTestFeedback, ...] = ()
    id: uuid.UUID = field(default_factory=uuid.uuid4)
    generated_at: datetime = field(default_factory=lambda: _now())


def _now() -> datetime:
    return datetime.now(timezone.utc)


class InMemoryRepository(IGradingRepository):
    def __init__(self):
        self.courses: dict[uuid.UUID, _Course] = {}
        self.assignments: dict[uuid.UUID, _Assignment] = {}
        self.grading_targets: dict[uuid.UUID, _GradingTarget] = {}
        self.rubrics: dict[uuid.UUID, _Rubric] = {}
        self.submissions: dict[uuid.UUID, _Submission] = {}
        self.submission_targets: dict[uuid.UUID, _SubmissionTarget] = {}
        self.test_results: list[_TestResult] = []
        self.ai_feedback: list[_AiFeedback] = []
        # ai_feedback_id -> its reviews, oldest first.
        self.reviews: dict[uuid.UUID, list[FeedbackReview]] = {}
        self.providers: list[_LlmProviderConfig] = []
        self._pitt_credential = PittCredential(None, 0)
        self.context_files: list[ContextFile] = []
        self._context_owner: dict[uuid.UUID, uuid.UUID] = {}

    # Seeding, standing in for the instructor's web UI.
    def add_assignment(
        self,
        grading_mode: str,
        *,
        platform_assignment_id: str | None = None,
        language: str = "PYTHON",
        name: str | None = None,
        is_active: bool = True,
    ) -> uuid.UUID:
        a = _Assignment(
            uuid.uuid4(),
            grading_mode,
            "GRADESCOPE",
            platform_assignment_id or str(uuid.uuid4()),
            language,
            name,
            is_active,
        )
        self.assignments[a.id] = a
        return a.id

    def add_grading_target(
        self,
        assignment_id: uuid.UUID,
        identifier: str,
        display_order: int | None = None,
        *,
        kind: str = "METHOD",
        max_score: Decimal | None = None,
        analysis_config: dict | None = None,
    ) -> uuid.UUID:
        gt = _GradingTarget(uuid.uuid4(), assignment_id, identifier, display_order, kind, max_score,
                            dict(analysis_config or {}))
        self.grading_targets[gt.id] = gt
        return gt.id

    def add_rubric(
        self,
        grading_target_id: uuid.UUID,
        *,
        version: int = 1,
        criteria_text: str | None = "Correct and readable.",
        feedback_guidance: str | None = None,
        is_current: bool = True,
    ) -> uuid.UUID:
        # At most one current rubric per target, as the SQL partial index enforces.
        if is_current:
            for r in self.rubrics.values():
                if r.grading_target_id == grading_target_id:
                    r.is_current = False
        r = _Rubric(uuid.uuid4(), grading_target_id, version, criteria_text, feedback_guidance, is_current)
        self.rubrics[r.id] = r
        return r.id

    def add_provider(
        self, provider: str, model_name: str, *, is_enabled: bool = True,
        is_primary: bool = False, engine: str = "vertex",
    ) -> None:
        self.providers.append(_LlmProviderConfig(provider, model_name, is_enabled, is_primary, engine))

    def upsert_submission(self, ref: SubmissionRef) -> uuid.UUID:
        if ref.assignment_id not in self.assignments:
            raise NotFoundError(f"Assignment {ref.assignment_id} not found")
        for sub in self.submissions.values():
            if (sub.assignment_id, sub.platform_submission_id) == (
                ref.assignment_id,
                ref.platform_submission_id,
            ):
                return sub.id
        sub = _Submission(
            uuid.uuid4(),
            ref.assignment_id,
            ref.platform_submission_id,
            ref.submitted_at,
            ref.student_identifier,
        )
        self.submissions[sub.id] = sub
        return sub.id

    def sync_active_submissions(
        self, assignment_id: uuid.UUID, platform_submission_ids: list[str],
    ) -> list[str]:
        if assignment_id not in self.assignments:
            raise NotFoundError(f"Assignment {assignment_id} not found")
        rows = [sub for sub in self.submissions.values() if sub.assignment_id == assignment_id]
        selected = set(platform_submission_ids)
        missing = sorted(selected - {sub.platform_submission_id for sub in rows})
        if missing:
            return missing
        for sub in rows:
            sub.is_active_attempt = sub.platform_submission_id in selected
        return []

    def create_targets_default_needed(self, submission_id: uuid.UUID) -> list[SubmissionTargetRef]:
        sub = self._submission(submission_id)
        for gt in self._registered(sub.assignment_id):
            self._submission_target(submission_id, gt)
        return self._refs(submission_id, lambda st: True)

    def set_ai_not_needed(self, submission_id: uuid.UUID, target: str) -> bool:
        st = self._target(submission_id, target)
        was_needed = st.ai_needed
        st.ai_needed = False
        return was_needed

    def add_test_result(
        self,
        submission_id: uuid.UUID,
        target: str,
        status: str,
        functional_test_feedback: str | None,
    ) -> None:
        if status not in TEST_STATUSES:
            raise ValueError(f"status must be one of {', '.join(TEST_STATUSES)}, not {status!r}")
        st = self._target(submission_id, target)
        self.test_results.append(
            _TestResult(st.id, status, functional_test_feedback, _now())
        )

    def decide_action(self, submission_id: uuid.UUID) -> ActionResult:
        sub = self._submission(submission_id)
        mode = self.assignments[sub.assignment_id].grading_mode
        action = derive_action(mode, sub.submitted_at, sub.ai_authorized_at, sub.ai_graded_submitted_at)
        if action is not Action.GRADE:
            return ActionResult(action)
        pending = self._refs(submission_id, lambda st: st.ai_needed and st.completed_at is None)
        return ActionResult(action, tuple(pending))

    def get_ai_execution_action(self, submission_id: uuid.UUID) -> str:
        sub = self._submission(submission_id)
        if self.assignments[sub.assignment_id].grading_mode == "IMMEDIATE":
            return "execute"
        if sub.ai_authorized_at is None:
            return "deferred"
        return "execute" if sub.is_active_attempt else "inactive"

    def defer_submission_target(self, submission_id: uuid.UUID, target: str) -> str:
        action = self.get_ai_execution_action(submission_id)
        if action != "deferred":
            return action
        st = self._target(submission_id, target)
        check_gradable(target, st.ai_needed)
        st.completed_at = None
        self._submission(submission_id).ai_graded_submitted_at = None
        return "deferred"

    def authorize_for_grading(self, submission_id: uuid.UUID, trigger_source: str) -> bool:
        if trigger_source not in ("PENDING_NIGHTLY", "AI_FAILURES"):
            raise ValueError("trigger_source must be PENDING_NIGHTLY or AI_FAILURES")
        sub = self._submission(submission_id)
        assignment = self.assignments[sub.assignment_id]
        if not assignment.is_active or not sub.is_active_attempt:
            raise ConflictError("Submission is not active")
        if trigger_source == "AI_FAILURES":
            if sub.ai_status != "FAILED" or (
                assignment.grading_mode == "NIGHTLY" and sub.ai_authorized_at is None
            ):
                raise ConflictError("Submission is not eligible for AI failure retry")
            return False
        unfinished = any(
            st.submission_id == submission_id and st.ai_needed and st.completed_at is None
            for st in self.submission_targets.values()
        )
        eligible = (
            sub.ai_authorized_at is None if sub.ai_status == "FAILED"
            else sub.ai_graded_submitted_at is None and unfinished
        )
        if assignment.grading_mode != "NIGHTLY" or not eligible:
            raise ConflictError("Submission is not eligible for nightly processing")
        if sub.ai_authorized_at is not None:
            return False
        sub.ai_authorized_at = _now()
        return True

    def get_test_results(self, submission_id: uuid.UUID, target: str) -> list[TestResultRecord]:
        st = self._target(submission_id, target)
        # Appended in recorded order already; sorted is stable on ties.
        rows = sorted(
            (r for r in self.test_results if r.submission_target_id == st.id),
            key=lambda r: r.recorded_at,
        )
        return [TestResultRecord(r.status, r.functional_test_feedback, r.recorded_at) for r in rows]

    def get_cached_feedback(self, submission_id: uuid.UUID, target: str, digest: str) -> dict | None:
        st = self._target(submission_id, target)
        if st.ai_needed and st.completed_at is not None and st.last_error is None:
            for feedback in self.ai_feedback:
                if feedback.submission_target_id == st.id and feedback.is_selected and feedback.cache_digest == digest:
                    return deepcopy(feedback.cached_result)
        return None

    def save_feedback(self, submission_id: uuid.UUID, target: str, result: FeedbackResult) -> None:
        st = self._target(submission_id, target)
        check_gradable(target, st.ai_needed)
        rubric = self.rubrics.get(result.rubric_id)
        if rubric is None or rubric.grading_target_id != st.grading_target_id:
            raise ValueError(f"Rubric {result.rubric_id} is not a rubric for target {target!r}")
        for previous in self.ai_feedback:
            if previous.submission_target_id == st.id:
                previous.is_selected = False
        for i, r in enumerate(result.responses):
            self.ai_feedback.append(
                _AiFeedback(
                    st.id,
                    result.rubric_id,
                    r.provider,
                    r.model_name,
                    r.prompt_version,
                    r.body,
                    to_decimal(r.suggested_score),
                    to_decimal(r.confidence),
                    i == result.selected_index,
                    r.input_tokens,
                    r.output_tokens,
                    r.cache_digest,
                    deepcopy(r.cached_result),
                    tuple(r.failed_tests),
                )
            )
        st.completed_at = _now()
        st.last_error = None
        st.selection_reason = result.selection_reason
        st.score_spread = to_decimal(result.score_spread)
        st.agreement_score = to_decimal(result.agreement_score)

    def mark_target_failed(self, submission_id: uuid.UUID, target: str, error: str) -> None:
        if not error or not error.strip():
            raise ValueError("error must be a non-empty message")
        st = self._target(submission_id, target)
        check_gradable(target, st.ai_needed)
        for previous in self.ai_feedback:
            if previous.submission_target_id == st.id:
                previous.is_selected = False
        st.completed_at = _now()
        st.last_error = error
        st.selection_reason = None
        st.score_spread = None
        st.agreement_score = None
        self.set_submission_ai_status(submission_id, "FAILED")

    def set_submission_ai_status(self, submission_id: uuid.UUID, status: str) -> None:
        if status not in AI_STATUSES:
            raise ValueError(f"status must be one of {', '.join(AI_STATUSES)}, not {status!r}")
        sub = self._submission(submission_id)
        sub.ai_status = status
        sub.ai_graded_submitted_at = sub.submitted_at if status == "SUCCEEDED" else None

    def mark_ai_complete_if_all_done(self, submission_id: uuid.UUID) -> bool:
        sub = self._submission(submission_id)
        unfinished = any(
            st.submission_id == submission_id and st.ai_needed
            and (st.completed_at is None or st.last_error is not None)
            for st in self.submission_targets.values()
        )
        if unfinished or sub.ai_status == "FAILED":
            return False
        sub.ai_graded_submitted_at = sub.submitted_at
        return True

    def get_assignment_token(self, assignment_id: uuid.UUID) -> str:
        assignment = self.assignments.get(assignment_id)
        if assignment is None:
            raise NotFoundError(f"Assignment {assignment_id} not found")
        return str(assignment.assignment_token)

    def get_assignment_config(self, assignment_id: uuid.UUID) -> AssignmentConfig:
        a = self.assignments.get(assignment_id)
        if a is None:
            raise NotFoundError(f"Assignment {assignment_id} not found")
        targets = sorted(self._registered(assignment_id), key=lambda gt: sort_key(gt.display_order, gt.identifier))
        providers = sorted(
            (p for p in self.providers if p.is_enabled),
            key=lambda p: (not p.is_primary, p.provider, p.model_name),
        )
        return AssignmentConfig(
            a.id,
            a.platform,
            a.platform_assignment_id,
            a.name,
            a.grading_mode,
            a.language,
            a.is_active,
            tuple(
                TargetConfig(gt.id, gt.identifier, gt.kind, gt.max_score, self._current_rubric(gt.id),
                             dict(gt.analysis_config))
                for gt in targets
            ),
            tuple(ProviderConfig(p.provider, p.model_name, p.is_primary, p.engine) for p in providers),
            a.context_notes,
            tuple(self._context_files(a.id)),
            "custom" if self._pitt_credential.encrypted_key is not None else "server",
            self._pitt_credential.key_version,
            a.ai_mode,
        )

    def get_pitt_settings(self) -> PittSettings:
        model = next((p.model_name for p in self.providers
                      if p.engine == "pitt" and p.is_enabled and p.is_primary), None)
        return PittSettings(model, self._pitt_credential.encrypted_key is not None,
                            self._pitt_credential.key_version)

    def get_pitt_credential(self) -> PittCredential:
        return self._pitt_credential

    def save_pitt_settings(self, model: str, encrypted_key: str | None) -> None:
        model = validate_pitt_model(model)
        vendor = PITT_MODELS[model]["provider"]
        selected = next((p for p in self.providers if p.engine == "pitt" and p.model_name == model), None)
        for provider in self.providers:
            provider.is_primary = False
        if selected is None:
            selected = _LlmProviderConfig(vendor, model, True, True, "pitt")
            self.providers.append(selected)
        selected.provider = vendor
        selected.is_enabled = True
        selected.is_primary = True
        self._pitt_credential = PittCredential(encrypted_key, self._pitt_credential.key_version + 1)

    def get_selected_feedback(self, submission_id: uuid.UUID) -> FeedbackPackage:
        self._submission(submission_id)
        pairs = [
            (st, self.grading_targets[st.grading_target_id])
            for st in self.submission_targets.values()
            if st.submission_id == submission_id and st.ai_needed
        ]
        pairs.sort(key=lambda p: sort_key(p[1].display_order, p[1].identifier))
        targets = []
        for st, gt in pairs:
            f = next((f for f in self.ai_feedback if f.submission_target_id == st.id and f.is_selected), None)
            selected = None if f is None else SelectedFeedback(f.provider, f.model_name, f.body, f.suggested_score)
            targets.append(TargetFeedback(gt.identifier, gt.max_score, selected, st.last_error))
        return FeedbackPackage(submission_id, tuple(targets))

    def list_submissions_pending_ai(self, mode: str) -> list[SubmissionLocator]:
        if mode not in GRADING_MODES:
            raise ValueError(f"mode must be one of {', '.join(GRADING_MODES)}, not {mode!r}")
        found = []
        for sub in self.submissions.values():
            a = self.assignments[sub.assignment_id]
            pending = any(
                st.submission_id == sub.id and st.ai_needed and st.completed_at is None
                for st in self.submission_targets.values()
            )
            eligible = (
                sub.ai_authorized_at is None if sub.ai_status == "FAILED"
                else sub.ai_graded_submitted_at is None and pending
            )
            if a.grading_mode == mode and a.is_active and sub.is_active_attempt and eligible:
                found.append((sub, a))
        found.sort(key=lambda p: (p[0].submitted_at, p[0].id))
        return [
            SubmissionLocator(
                sub.id, a.platform, a.platform_assignment_id, sub.platform_submission_id, sub.student_identifier
            )
            for sub, a in found
        ]

    def list_submissions_failed_ai(self, retry_eligible: bool = False) -> list[SubmissionLocator]:
        found = [
            (sub, self.assignments[sub.assignment_id])
            for sub in self.submissions.values()
            if sub.ai_status == "FAILED" and sub.is_active_attempt
            and self.assignments[sub.assignment_id].is_active
            and (not retry_eligible or self.assignments[sub.assignment_id].grading_mode == "IMMEDIATE"
                 or sub.ai_authorized_at is not None)
        ]
        found.sort(key=lambda p: (p[0].submitted_at, p[0].id))
        return [
            SubmissionLocator(
                sub.id, a.platform, a.platform_assignment_id, sub.platform_submission_id, sub.student_identifier
            )
            for sub, a in found
        ]

    def list_assignments(self) -> list[AssignmentSummary]:
        found = [
            AssignmentSummary(
                a.id,
                a.platform,
                a.platform_assignment_id,
                a.name,
                a.grading_mode,
                a.language,
                a.is_active,
                len(self._registered(a.id)),
                sum(1 for sub in self.submissions.values() if sub.assignment_id == a.id),
                a.ai_mode,
            )
            for a in self.assignments.values()
        ]
        return sorted(found, key=assignment_sort_key)

    def list_submissions(self, assignment_id: uuid.UUID, *, include_superseded: bool = True) -> list[SubmissionSummary]:
        a = self.assignments.get(assignment_id)
        if a is None:
            raise NotFoundError(f"Assignment {assignment_id} not found")
        subs = sorted(
            (sub for sub in self.submissions.values()
             if sub.assignment_id == assignment_id and (include_superseded or sub.is_active_attempt is not False)),
            key=lambda sub: (sub.submitted_at, sub.platform_submission_id),
            reverse=True,
        )
        return [
            summarize(
                sub.id,
                sub.platform_submission_id,
                sub.student_identifier,
                sub.submitted_at,
                sub.is_active_attempt,
                derive_action(a.grading_mode, sub.submitted_at, sub.ai_authorized_at, sub.ai_graded_submitted_at),
                [
                    target_status(st.ai_needed, st.completed_at, st.last_error)
                    for st in self.submission_targets.values()
                    if st.submission_id == sub.id
                ],
                ai_status=sub.ai_status,
            )
            for sub in subs
        ]

    def get_submission_detail(self, submission_id: uuid.UUID) -> SubmissionDetail:
        sub = self._submission(submission_id)
        a = self.assignments[sub.assignment_id]
        pairs = [
            (st, self.grading_targets[st.grading_target_id])
            for st in self.submission_targets.values()
            if st.submission_id == submission_id
        ]
        pairs.sort(key=lambda p: sort_key(p[1].display_order, p[1].identifier))
        targets = []
        for st, gt in pairs:
            tests = sorted(
                (r for r in self.test_results if r.submission_target_id == st.id),
                key=lambda r: r.recorded_at,
            )
            feedback = sorted(
                (
                    FeedbackDetail(
                        f.id,
                        f.provider,
                        f.model_name,
                        f.prompt_version,
                        f.body,
                        f.suggested_score,
                        f.confidence,
                        f.is_selected,
                        self.rubrics[f.rubric_id].version,
                        f.input_tokens,
                        f.output_tokens,
                        f.generated_at,
                        (self.reviews.get(f.id) or [None])[-1],
                        f.failed_tests,
                    )
                    for f in self.ai_feedback
                    if f.submission_target_id == st.id
                ),
                key=feedback_sort_key,
            )
            targets.append(
                TargetDetail(
                    gt.identifier,
                    gt.kind,
                    gt.max_score,
                    target_status(st.ai_needed, st.completed_at, st.last_error),
                    st.completed_at,
                    st.last_error,
                    st.selection_reason,
                    st.score_spread,
                    st.agreement_score,
                    tuple(TestResultRecord(r.status, r.functional_test_feedback, r.recorded_at) for r in tests),
                    tuple(feedback),
                    feedback_history_only=feedback_history_only(st.ai_needed, gt.analysis_config),
                )
            )
        return SubmissionDetail(
            sub.id,
            a.id,
            a.name,
            a.grading_mode,
            sub.platform_submission_id,
            sub.student_identifier,
            sub.submitted_at,
            sub.ai_authorized_at,
            sub.ai_graded_submitted_at,
            sub.is_active_attempt,
            derive_action(a.grading_mode, sub.submitted_at, sub.ai_authorized_at, sub.ai_graded_submitted_at),
            tuple(targets),
        )

    def record_test_run(
        self, submission_id: uuid.UUID, run_id: str, outcomes: list[TargetTestOutcome]
    ) -> int:
        check_test_outcomes(outcomes)
        self._submission(submission_id)
        targets = {
            self.grading_targets[st.grading_target_id].identifier: st
            for st in self.submission_targets.values()
            if st.submission_id == submission_id
        }
        ids = {st.id for st in targets.values()}
        if any(r.run_id == run_id and r.submission_target_id in ids for r in self.test_results):
            return 0
        added = 0
        for o in outcomes:
            st = targets.get(o.target)
            if st is None:
                continue
            if o.status is not None:
                self.test_results.append(_TestResult(st.id, o.status, o.message, _now(), run_id))
                added += 1
            if o.ai_needed is not None:
                st.ai_needed = o.ai_needed
        return added

    def create_review(
        self, ai_feedback_id: uuid.UUID, *, rating: int, comment: str | None, reviewer: str | None
    ) -> uuid.UUID:
        comment = check_review(rating, comment)
        f = next((f for f in self.ai_feedback if f.id == ai_feedback_id), None)
        if f is None:
            raise NotFoundError(f"AI feedback {ai_feedback_id} not found")
        self.reviews.setdefault(f.id, []).append(FeedbackReview(rating, comment, clean(reviewer), _now()))
        return self.submission_targets[f.submission_target_id].submission_id

    def _latest_test(self, submission_target_id: uuid.UUID) -> TestResultRecord | None:
        r = max(
            (r for r in self.test_results if r.submission_target_id == submission_target_id),
            key=lambda r: r.recorded_at,
            default=None,
        )
        return None if r is None else TestResultRecord(r.status, r.functional_test_feedback, r.recorded_at)

    def _target_attempts(self, gt: _GradingTarget) -> list[TargetSubmission]:
        grading = self.assignments[gt.assignment_id].ai_mode == "GRADING"
        found = []
        for st in self.submission_targets.values():
            if st.grading_target_id != gt.id:
                continue
            sub = self.submissions[st.submission_id]
            if sub.is_active_attempt is False:
                continue
            latest = self._latest_test(st.id)
            selected = next((f for f in self.ai_feedback if f.submission_target_id == st.id and f.is_selected), None)
            has_ai_result = st.completed_at is not None or st.last_error is not None or selected is not None
            if latest is not None or (grading and has_ai_result):
                found.append(TargetSubmission(
                    sub.id, sub.platform_submission_id, sub.student_identifier, sub.submitted_at,
                    target_status(st.ai_needed, st.completed_at, st.last_error),
                    latest, selected.suggested_score if selected else None,
                ))
        return found

    def list_target_summaries(self, assignment_id: uuid.UUID) -> list[TargetSummary]:
        if assignment_id not in self.assignments:
            raise NotFoundError(f"Assignment {assignment_id} not found")
        return [
            summarize_target(
                gt.id,
                gt.identifier,
                gt.kind,
                gt.max_score,
                [attempt.status for attempt in self._target_attempts(gt)],
            )
            for gt in sorted(self._registered(assignment_id), key=lambda gt: sort_key(gt.display_order, gt.identifier))
        ]

    def get_target_submissions(self, assignment_id: uuid.UUID, target_id: uuid.UUID) -> TargetSubmissions:
        a = self.assignments.get(assignment_id)
        gt = self.grading_targets.get(target_id)
        if a is None or gt is None or gt.assignment_id != a.id:
            raise NotFoundError(f"Target {target_id} not found on assignment {assignment_id}")
        return TargetSubmissions(
            a.id,
            a.name,
            a.grading_mode,
            gt.id,
            gt.identifier,
            gt.kind,
            gt.max_score,
            tuple(sorted(self._target_attempts(gt), key=student_sort_key)),
            ai_mode=a.ai_mode,
        )

    def list_results(self, assignment_id: uuid.UUID) -> AssignmentResults:
        a = self.assignments.get(assignment_id)
        if a is None:
            raise NotFoundError(f"Assignment {assignment_id} not found")
        targets = sorted(self._registered(assignment_id), key=lambda gt: sort_key(gt.display_order, gt.identifier))

        def cell(sub: _Submission, gt: _GradingTarget) -> ResultCell | None:
            st = next(
                (st for st in self.submission_targets.values()
                 if (st.submission_id, st.grading_target_id) == (sub.id, gt.id)),
                None,
            )
            if st is None:
                return None
            latest = self._latest_test(st.id)
            test = None if latest is None else latest.status
            chosen = next(
                (f for f in self.ai_feedback if f.submission_target_id == st.id and f.is_selected),
                None,
            )
            score = None if chosen is None else chosen.suggested_score
            body = chosen.body if chosen and not feedback_history_only(st.ai_needed, gt.analysis_config) else None
            return ResultCell(
                target_status(st.ai_needed, st.completed_at, st.last_error),
                test, score, is_deduction(test, score, gt.max_score),
                body, st.last_error,
            )

        rows = [
            ResultRow(
                sub.id,
                sub.platform_submission_id,
                sub.student_identifier,
                sub.submitted_at,
                derive_action(a.grading_mode, sub.submitted_at, sub.ai_authorized_at, sub.ai_graded_submitted_at),
                sub.ai_status,
                tuple(cell(sub, gt) for gt in targets),
            )
            for sub in self.submissions.values()
            if sub.assignment_id == assignment_id and sub.is_active_attempt is not False
        ]
        return AssignmentResults(
            a.id,
            a.name,
            a.grading_mode,
            tuple(ResultColumn(gt.id, gt.identifier, gt.kind, gt.max_score) for gt in targets),
            tuple(sorted(rows, key=result_sort_key)),
            ai_mode=a.ai_mode,
        )

    def create_assignment(
        self,
        *,
        course_name: str,
        term: str | None,
        platform_assignment_id: str,
        name: str | None,
        grading_mode: str,
        language: str,
        ai_mode: str | None = None,
    ) -> uuid.UUID:
        course_name = required(course_name, "Course")
        term = clean(term)
        platform_assignment_id = required(platform_assignment_id, "Gradescope assignment id")
        grading_mode, language = check_assignment_fields(grading_mode, language, ai_mode)
        if any(a.platform_assignment_id == platform_assignment_id for a in self.assignments.values()):
            raise ConflictError(f"Gradescope assignment {platform_assignment_id!r} is already registered")
        course = next((c for c in self.courses.values() if (c.name, c.term) == (course_name, term)), None)
        if course is None:
            course = _Course(uuid.uuid4(), course_name, term)
            self.courses[course.id] = course
        a = _Assignment(
            uuid.uuid4(), grading_mode, "GRADESCOPE", platform_assignment_id, language, clean(name),
            course_id=course.id, ai_mode=ai_mode,
        )
        self.assignments[a.id] = a
        return a.id

    def set_ai_mode(self, assignment_id: uuid.UUID, ai_mode: str) -> None:
        check_ai_mode(ai_mode)
        assignment = self.assignments.get(assignment_id)
        if assignment is None:
            raise NotFoundError(f"Assignment {assignment_id} not found")
        if assignment.ai_mode != ai_mode and self._registered(assignment_id):
            raise ConflictError("The AI mode is locked while this assignment has targets")
        assignment.ai_mode = ai_mode

    def create_target(
        self,
        assignment_id: uuid.UUID,
        *,
        identifier: str,
        kind: str,
        max_score: Decimal | None,
        analysis_config: dict | None = None,
        rubric: RubricInput | None = None,
    ) -> uuid.UUID:
        identifier = check_target_fields(identifier, kind, max_score)
        assignment = self.assignments.get(assignment_id)
        if assignment is None:
            raise NotFoundError(f"Assignment {assignment_id} not found")
        if analysis_config or rubric or assignment.ai_mode:
            analysis_config, max_score = check_target_analysis(
                identifier, kind, assignment.language, analysis_config or {}, max_score,
                ai_mode=assignment.ai_mode, rubric=rubric, draft=rubric is None,
            )
        if rubric and analysis_config.get("behavior") == "functional_test_feedback":
            self._check_feedback_target(assignment)
        registered = self._registered(assignment_id)
        if any(gt.identifier == identifier for gt in registered):
            raise ConflictError(f"Target {identifier!r} is already registered on this assignment")
        last = max((gt.display_order or 0 for gt in registered), default=0)
        target_id = self.add_grading_target(assignment_id, identifier, last + 1, kind=kind, max_score=max_score,
                                            analysis_config=analysis_config)
        if rubric:
            self.add_rubric(target_id, criteria_text=rubric.criteria_text.strip(),
                            feedback_guidance=clean(rubric.feedback_guidance))
        return target_id

    def delete_target(self, assignment_id: uuid.UUID, target_id: uuid.UUID) -> None:
        gt = self.grading_targets.get(target_id)
        if gt is None or gt.assignment_id != assignment_id:
            raise NotFoundError(f"Grading target {target_id} not found")
        links = {link.id: link for link in self.submission_targets.values() if link.grading_target_id == target_id}
        rubrics = {rubric.id: rubric for rubric in self.rubrics.values() if rubric.grading_target_id == target_id}
        has_processing_state = any(
            not link.ai_needed or any(value is not None for value in (
                link.completed_at, link.last_error, link.agreement_score, link.score_spread, link.selection_reason,
            ))
            for link in links.values()
        )
        if (has_processing_state or any(result.submission_target_id in links for result in self.test_results)
                or any(feedback.submission_target_id in links or feedback.rubric_id in rubrics
                       for feedback in self.ai_feedback)):
            raise ConflictError(f"Target {gt.identifier!r} has grading history and cannot be deleted")
        if links and any(rubric.is_current for rubric in rubrics.values()):
            raise ConflictError(f"Target {gt.identifier!r} has a current rubric and submission links and cannot be deleted")
        for link_id in links:
            del self.submission_targets[link_id]
        for rubric_id in rubrics:
            del self.rubrics[rubric_id]
        del self.grading_targets[target_id]

    def delete_assignment(self, assignment_id: uuid.UUID) -> None:
        if assignment_id not in self.assignments:
            raise NotFoundError(f"Assignment {assignment_id} not found")
        submissions = {sid for sid, s in self.submissions.items() if s.assignment_id == assignment_id}
        targets = {tid for tid, gt in self.grading_targets.items() if gt.assignment_id == assignment_id}
        links = {lid for lid, link in self.submission_targets.items() if link.submission_id in submissions}
        removed_feedback = {f.id for f in self.ai_feedback if f.submission_target_id in links}
        self.ai_feedback = [f for f in self.ai_feedback if f.id not in removed_feedback]
        for feedback_id in removed_feedback:
            self.reviews.pop(feedback_id, None)
        self.test_results = [r for r in self.test_results if r.submission_target_id not in links]
        for link_id in links:
            del self.submission_targets[link_id]
        for submission_id in submissions:
            del self.submissions[submission_id]
        for rubric_id in [rid for rid, r in self.rubrics.items() if r.grading_target_id in targets]:
            del self.rubrics[rubric_id]
        for target_id in targets:
            del self.grading_targets[target_id]
        for f in self._context_files(assignment_id):
            del self._context_owner[f.id]
        self.context_files = [f for f in self.context_files if f.id in self._context_owner]
        del self.assignments[assignment_id]

    def set_context_notes(self, assignment_id: uuid.UUID, notes: str | None) -> None:
        a = self.assignments.get(assignment_id)
        if a is None:
            raise NotFoundError(f"Assignment {assignment_id} not found")
        notes = clean(notes)
        check_context(notes, [f.content for f in self._context_files(a.id)])
        a.context_notes = notes

    def add_context_files(self, assignment_id: uuid.UUID, files: list[tuple[str, str]]) -> list[uuid.UUID]:
        a = self.assignments.get(assignment_id)
        if a is None:
            raise NotFoundError(f"Assignment {assignment_id} not found")
        existing = [f.content for f in self._context_files(a.id)]
        check_context(a.context_notes, existing + [content for _, content in files])
        now = datetime.now(timezone.utc)
        added = [ContextFile(uuid.uuid4(), name, content, now) for name, content in files]
        self._context_owner.update({f.id: a.id for f in added})
        self.context_files.extend(added)
        return [f.id for f in added]

    def delete_context_file(self, assignment_id: uuid.UUID, file_id: uuid.UUID) -> None:
        if self._context_owner.get(file_id) != assignment_id:
            raise NotFoundError(f"Context file {file_id} not found")
        self.context_files = [f for f in self.context_files if f.id != file_id]
        del self._context_owner[file_id]

    def _context_files(self, assignment_id: uuid.UUID) -> list[ContextFile]:
        return [f for f in self.context_files if self._context_owner.get(f.id) == assignment_id]

    def _check_feedback_target(self, assignment: _Assignment, editing: uuid.UUID | None = None) -> None:
        for other in self._registered(assignment.id):
            if other.id == editing:
                continue
            if assignment.ai_mode == "FEEDBACK" or (
                other.analysis_config.get("behavior") == "functional_test_feedback" and self._current_rubric(other.id)
            ):
                raise ConflictError("An assignment supports only one active Functional-test feedback target")

    def upsert_rubric(
        self,
        grading_target_id: uuid.UUID,
        *,
        criteria_text: str,
        feedback_guidance: str | None,
        analysis_config: dict | None = None,
        max_score: Decimal | None = None,
    ) -> RubricConfig:
        criteria_text = required(criteria_text, "Criteria")
        feedback_guidance = clean(feedback_guidance)
        rubric_input = RubricInput(criteria_text=criteria_text, feedback_guidance=feedback_guidance or "")
        if grading_target_id not in self.grading_targets:
            raise NotFoundError(f"Grading target {grading_target_id} not found")
        target = self.grading_targets[grading_target_id]
        assignment = self.assignments[target.assignment_id]
        if analysis_config is None:
            analysis_config, max_score = target.analysis_config, target.max_score
        check_target_fields(target.identifier, target.kind, max_score)
        analysis_config, max_score = check_target_analysis(
            target.identifier, target.kind, assignment.language,
            analysis_config, max_score, rubric=rubric_input, ai_mode=assignment.ai_mode,
        )
        if analysis_config.get("behavior") == "functional_test_feedback":
            self._check_feedback_target(assignment, editing=target.id)
        target.analysis_config = analysis_config
        target.max_score = max_score
        current = self._current_rubric(grading_target_id)
        if current is not None and (current.criteria_text, current.feedback_guidance) == (
            criteria_text,
            feedback_guidance,
        ):
            return current
        last = max((r.version for r in self.rubrics.values() if r.grading_target_id == grading_target_id), default=0)
        self.add_rubric(
            grading_target_id, version=last + 1, criteria_text=criteria_text, feedback_guidance=feedback_guidance
        )
        return self._current_rubric(grading_target_id)

    def _current_rubric(self, grading_target_id: uuid.UUID) -> RubricConfig | None:
        for r in self.rubrics.values():
            if r.grading_target_id == grading_target_id and r.is_current:
                return RubricConfig(r.id, r.version, r.criteria_text, r.feedback_guidance)
        return None

    def _submission(self, submission_id: uuid.UUID) -> _Submission:
        sub = self.submissions.get(submission_id)
        if sub is None:
            raise NotFoundError(f"Submission {submission_id} not found")
        return sub

    def _registered(self, assignment_id: uuid.UUID) -> list[_GradingTarget]:
        return [gt for gt in self.grading_targets.values() if gt.assignment_id == assignment_id]

    def _submission_target(self, submission_id: uuid.UUID, gt: _GradingTarget) -> _SubmissionTarget:
        for st in self.submission_targets.values():
            if (st.submission_id, st.grading_target_id) == (submission_id, gt.id):
                return st
        st = _SubmissionTarget(uuid.uuid4(), submission_id, gt.id)
        self.submission_targets[st.id] = st
        return st

    def _target(self, submission_id: uuid.UUID, identifier: str) -> _SubmissionTarget:
        sub = self._submission(submission_id)
        registered = self._registered(sub.assignment_id)
        for gt in registered:
            if gt.identifier == identifier:
                return self._submission_target(submission_id, gt)
        raise UnknownTargetError(identifier, sorted(gt.identifier for gt in registered))

    def _refs(self, submission_id: uuid.UUID, keep) -> list[SubmissionTargetRef]:
        pairs = [
            (st, self.grading_targets[st.grading_target_id])
            for st in self.submission_targets.values()
            if st.submission_id == submission_id and keep(st)
        ]
        pairs.sort(key=lambda p: sort_key(p[1].display_order, p[1].identifier))
        return [SubmissionTargetRef(st.id, gt.identifier, st.ai_needed, st.completed_at) for st, gt in pairs]
