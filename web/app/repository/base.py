"""The repository interface and the types that cross it.

See IGradingRepository in docs/architecture/07-interfaces.puml. Adding an
abstract method means adding it to InMemoryRepository in the same commit
(note N4).

Methods that act on one target take the submission id and the target's
identifier, rather than a submission_target id as the diagram has it, so
the AD-3 unregistered-name check covers every one of them.
"""

import uuid
from abc import ABC, abstractmethod
from dataclasses import asdict, dataclass, field
from datetime import datetime
from decimal import Decimal
from enum import Enum

from pydantic import TypeAdapter

from app.feedback_config import Analysis, RubricInput, TargetSettings, analysis_for_ai_mode, resolve_target_analysis
from app.models import AI_MODES, GRADING_MODES, TARGET_KINDS, TEST_STATUSES


class Action(str, Enum):
    GRADE = "GRADE"
    DEFER = "DEFER"
    REEMIT = "REEMIT"


@dataclass(frozen=True)
class SubmissionRef:
    """What the container knows about a submission when it first reports in.

    The assignment comes from the caller's per-assignment token, not from
    the container, so it is resolved before this is built.
    """

    assignment_id: uuid.UUID
    platform_submission_id: str
    submitted_at: datetime
    student_identifier: str | None = None


@dataclass(frozen=True)
class SubmissionTargetRef:
    id: uuid.UUID
    identifier: str
    ai_needed: bool
    completed_at: datetime | None


@dataclass(frozen=True)
class ActionResult:
    action: Action
    # Targets still wanting feedback. Filled only for GRADE.
    targets: tuple[SubmissionTargetRef, ...] = field(default=())


@dataclass(frozen=True)
class TestResultRecord:
    __test__ = False  # Not a pytest test class, despite the name.

    status: str
    functional_test_feedback: str | None
    recorded_at: datetime


@dataclass(frozen=True)
class FailedTestFeedback:
    """The AI's explanation of one failed test, stored as its own ai_feedback_item row."""

    test_name: str | None
    feedback: str
    test_message: str | None = None
    evidence_id: str | None = None


@dataclass(frozen=True)
class ProviderFeedback:
    """One provider's response. Mirrors ai_grading's FeedbackResponse."""

    provider: str
    model_name: str
    body: str
    prompt_version: str | None = None
    suggested_score: Decimal | float | None = None
    confidence: Decimal | float | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None
    cache_digest: str | None = None
    cached_result: dict | None = None
    # One entry per failed test, in display order; empty for other behaviors.
    failed_tests: tuple[FailedTestFeedback, ...] = ()


@dataclass(frozen=True)
class FeedbackResult:
    """Every provider's response for one target, and which one was chosen.

    Mirrors ai_grading's GradingResult. All providers were prompted with
    the same rubric, so it is recorded once.
    """

    rubric_id: uuid.UUID
    responses: tuple[ProviderFeedback, ...]
    selected_index: int
    selection_reason: str | None = None
    score_spread: Decimal | float | None = None
    agreement_score: Decimal | float | None = None

    def __post_init__(self):
        if not self.responses:
            raise ValueError("a feedback result needs at least one response")
        if not 0 <= self.selected_index < len(self.responses):
            raise ValueError("selected_index must point at one of the responses")


@dataclass(frozen=True)
class RubricConfig:
    id: uuid.UUID
    version: int
    criteria_text: str | None
    feedback_guidance: str | None


@dataclass(frozen=True)
class TargetConfig:
    id: uuid.UUID
    identifier: str
    kind: str
    max_score: Decimal | None
    # The current rubric, or None if the instructor has not written one.
    rubric: RubricConfig | None
    analysis_config: dict = field(default_factory=dict)


@dataclass(frozen=True)
class ProviderConfig:
    provider: str
    model_name: str
    is_primary: bool
    engine: str = "vertex"


@dataclass(frozen=True)
class PittSettings:
    model: str | None
    has_custom_key: bool
    key_version: int


@dataclass(frozen=True)
class PittCredential:
    encrypted_key: str | None = field(repr=False)
    key_version: int


@dataclass(frozen=True)
class ContextFile:
    """An instructor-uploaded document's extracted text (app.assignment_context)."""

    id: uuid.UUID
    filename: str
    content: str
    uploaded_at: datetime


@dataclass(frozen=True)
class AssignmentConfig:
    """What the AI phase needs to grade any submission of an assignment."""

    id: uuid.UUID
    platform: str
    platform_assignment_id: str
    name: str | None
    grading_mode: str
    language: str
    is_active: bool
    targets: tuple[TargetConfig, ...]
    # Enabled providers, the primary first. llm_provider_config is global
    # for now, as drawn, so this is the same for every assignment.
    providers: tuple[ProviderConfig, ...]
    # Added to every target's prompt background. Files in upload order.
    context_notes: str | None = None
    context_files: tuple[ContextFile, ...] = ()
    pitt_key_source: str = "server"
    pitt_key_version: int = 0
    ai_mode: str | None = None


@dataclass(frozen=True)
class SelectedFeedback:
    provider: str
    model_name: str
    body: str | None
    suggested_score: Decimal | None


@dataclass(frozen=True)
class TargetFeedback:
    """One ai_needed target's outcome. At most one of feedback and error is set;
    neither means the target has not been attempted yet."""

    identifier: str
    max_score: Decimal | None
    feedback: SelectedFeedback | None
    error: str | None


@dataclass(frozen=True)
class FeedbackPackage:
    """What REEMIT splices back into results.json."""

    submission_id: uuid.UUID
    targets: tuple[TargetFeedback, ...]


@dataclass(frozen=True)
class SubmissionLocator:
    """Enough for the nightly trigger to find the submission on the platform."""

    submission_id: uuid.UUID
    platform: str
    platform_assignment_id: str
    platform_submission_id: str
    student_identifier: str | None


class TargetStatus(str, Enum):
    """Where one submission target stands (06-submission-target-state)."""

    OPTED_OUT = "OPTED_OUT"
    WAITING = "WAITING"
    FAILED = "FAILED"
    DONE = "DONE"


@dataclass(frozen=True)
class AssignmentSummary:
    """One row of the instructor's assignment list."""

    id: uuid.UUID
    platform: str
    platform_assignment_id: str
    name: str | None
    grading_mode: str
    language: str
    is_active: bool
    target_count: int
    submission_count: int
    ai_mode: str | None = None


@dataclass(frozen=True)
class SubmissionSummary:
    """One submission's AI outcome and targets counted by status."""

    id: uuid.UUID
    platform_submission_id: str
    student_identifier: str | None
    submitted_at: datetime
    is_active_attempt: bool | None
    action: Action
    done: int
    failed: int
    waiting: int
    opted_out: int
    ai_status: str | None


@dataclass(frozen=True)
class TargetTestOutcome:
    """One target's result from one autograder run (app.run_results)."""

    target: str
    # PASS, FAIL, ERROR or SKIP; None when the run's tests don't map to this target.
    status: str | None
    message: str | None = None
    # False opts the target out, True opts it back in, None leaves it alone.
    ai_needed: bool | None = None


@dataclass(frozen=True)
class FeedbackReview:
    """An instructor's rating of one provider's response (FR-11)."""

    rating: int
    comment: str | None
    reviewer: str | None
    reviewed_at: datetime


@dataclass(frozen=True)
class FeedbackDetail:
    """One provider's response, as the instructor reviews it."""

    id: uuid.UUID
    provider: str
    model_name: str
    prompt_version: str | None
    body: str | None
    suggested_score: Decimal | None
    confidence: Decimal | None
    is_selected: bool
    rubric_version: int
    input_tokens: int | None
    output_tokens: int | None
    generated_at: datetime
    # The latest rating. Re-rating adds a row, so older ones stay in ai_feedback_review.
    review: FeedbackReview | None = None
    # Per-failed-test explanations; empty for older rows and other behaviors.
    failed_tests: tuple[FailedTestFeedback, ...] = ()


@dataclass(frozen=True)
class TargetDetail:
    identifier: str
    kind: str
    max_score: Decimal | None
    status: TargetStatus
    completed_at: datetime | None
    last_error: str | None
    selection_reason: str | None
    score_spread: Decimal | None
    agreement_score: Decimal | None
    # Oldest first.
    test_results: tuple[TestResultRecord, ...]
    # The selected response first, then by provider.
    feedback: tuple[FeedbackDetail, ...]
    feedback_history_only: bool = False


@dataclass(frozen=True)
class SubmissionDetail:
    """Everything the instructor's submission page shows (05-sequence-instructor)."""

    id: uuid.UUID
    assignment_id: uuid.UUID
    assignment_name: str | None
    grading_mode: str
    platform_submission_id: str
    student_identifier: str | None
    submitted_at: datetime
    ai_authorized_at: datetime | None
    ai_graded_submitted_at: datetime | None
    is_active_attempt: bool | None
    action: Action
    # Display order.
    targets: tuple[TargetDetail, ...]


@dataclass(frozen=True)
class TargetSummary:
    """One row of an assignment's by-target view.

    Counts active attempts with a test result. Grading assignments also count
    attempts with a recorded AI outcome for the target.
    """

    id: uuid.UUID
    identifier: str
    kind: str
    max_score: Decimal | None
    done: int
    failed: int
    waiting: int
    opted_out: int

    @property
    def submission_count(self) -> int:
        return self.done + self.failed + self.waiting + self.opted_out


@dataclass(frozen=True)
class TargetSubmission:
    """One student's active attempt at a target."""

    submission_id: uuid.UUID
    platform_submission_id: str
    student_identifier: str | None
    submitted_at: datetime
    status: TargetStatus
    # The most recently recorded one.
    latest_test: TestResultRecord | None
    # The selected provider's, once feedback is given.
    suggested_score: Decimal | None


@dataclass(frozen=True)
class TargetSubmissions:
    """Everything the instructor's target page shows."""

    assignment_id: uuid.UUID
    assignment_name: str | None
    grading_mode: str
    id: uuid.UUID
    identifier: str
    kind: str
    max_score: Decimal | None
    # By student, unknown students last.
    submissions: tuple[TargetSubmission, ...]
    ai_mode: str | None = None


@dataclass(frozen=True)
class ResultColumn:
    """One target, as a column of the results dashboard."""

    id: uuid.UUID
    identifier: str
    kind: str
    max_score: Decimal | None


@dataclass(frozen=True)
class ResultCell:
    """One student's outcome on one target."""

    status: TargetStatus
    # The most recently recorded test status, or None if none was recorded.
    test_status: str | None
    # The selected provider's, once feedback is given.
    suggested_score: Decimal | None
    deduction: bool
    # The selected provider's feedback text, as sent to the student.
    feedback: str | None = None
    # Why feedback generation failed, when it did.
    last_error: str | None = None


@dataclass(frozen=True)
class ResultRow:
    """One student's active attempt across every target."""

    submission_id: uuid.UUID
    platform_submission_id: str
    student_identifier: str | None
    submitted_at: datetime
    action: Action
    ai_status: str | None
    # Aligned with AssignmentResults.columns. None where the submission has
    # no row for that target, e.g. a target registered after it was graded.
    cells: tuple[ResultCell | None, ...]

    @property
    def has_deduction(self) -> bool:
        return any(c is not None and c.deduction for c in self.cells)

    @property
    def deduction_count(self) -> int:
        return sum(1 for c in self.cells if c is not None and c.deduction)


@dataclass(frozen=True)
class AssignmentResults:
    """Everything the results dashboard shows (FR-8, FR-9, FR-10)."""

    assignment_id: uuid.UUID
    assignment_name: str | None
    grading_mode: str
    # Display order.
    columns: tuple[ResultColumn, ...]
    # Active attempts only (AD-14), by student, unknown students last.
    rows: tuple[ResultRow, ...]
    ai_mode: str | None = None


# A failing test is a deduction; SKIP is not.
DEDUCTION_TEST_STATUSES = ("FAIL", "ERROR")


def is_deduction(test_status: str | None, suggested_score: Decimal | None, max_score: Decimal | None) -> bool:
    """OQ-1, as the instructor answered it: a failing latest test result, or a
    selected AI score below the target's max score. Either one counts.

    Only the latest test result is considered, so a target that failed and
    then passed on a rerun is not flagged.
    """
    if test_status in DEDUCTION_TEST_STATUSES:
        return True
    return suggested_score is not None and max_score is not None and suggested_score < max_score


def result_sort_key(r: ResultRow) -> tuple:
    return (r.student_identifier is None, r.student_identifier or "", r.platform_submission_id)


class RepositoryError(Exception):
    pass


class NotFoundError(RepositoryError):
    pass


class ConflictError(RepositoryError):
    """The request is valid but the row is not in a state that allows it."""


class UnknownTargetError(RepositoryError):
    """A target name not registered on the assignment (AD-3).

    Carries the registered names so the API's 4xx can list them.
    """

    def __init__(self, target: str, registered: list[str]):
        listed = ", ".join(registered) if registered else "(none)"
        super().__init__(f"Unknown target {target!r}. Registered targets: {listed}")
        self.target = target
        self.registered = registered


def derive_action(
    grading_mode: str,
    submitted_at: datetime,
    ai_authorized_at: datetime | None,
    ai_graded_submitted_at: datetime | None,
) -> Action:
    """The AD-11 table. Kept pure so both repositories share one rule."""
    # AD-9 guard first: a graded submission is never graded again.
    if ai_graded_submitted_at is not None and ai_graded_submitted_at == submitted_at:
        return Action.REEMIT
    if grading_mode == "IMMEDIATE":
        return Action.GRADE
    if ai_authorized_at is None:
        return Action.DEFER
    return Action.GRADE


def to_decimal(value: Decimal | float | None) -> Decimal | None:
    # Through str, so 0.1 is stored as 0.1 and not its binary expansion.
    return None if value is None else Decimal(str(value))


def check_gradable(identifier: str, ai_needed: bool) -> None:
    """Allow reruns for targets that have not opted out of AI feedback."""
    if not ai_needed:
        raise ConflictError(f"Target {identifier!r} was opted out of AI feedback")


def sort_key(display_order: int | None, identifier: str) -> tuple[bool, int, str]:
    """Targets in display order, unordered ones last, then by name."""
    return (display_order is None, display_order or 0, identifier)


def target_status(ai_needed: bool, completed_at: datetime | None, last_error: str | None) -> TargetStatus:
    if not ai_needed:
        return TargetStatus.OPTED_OUT
    if completed_at is None:
        return TargetStatus.WAITING
    return TargetStatus.FAILED if last_error is not None else TargetStatus.DONE


def feedback_history_only(ai_needed: bool, analysis_config: dict) -> bool:
    return not ai_needed and analysis_config.get("behavior") == "functional_test_feedback"


def assignment_sort_key(a: AssignmentSummary) -> tuple:
    """Active assignments first, then by name, unnamed ones last.

    Sorted in Python by both repositories, so Postgres collation cannot
    make them disagree.
    """
    return (not a.is_active, a.name is None, a.name or "", a.platform_assignment_id)


def summarize(
    sub_id: uuid.UUID,
    platform_submission_id: str,
    student_identifier: str | None,
    submitted_at: datetime,
    is_active_attempt: bool | None,
    action: Action,
    statuses: list[TargetStatus],
    ai_status: str | None,
) -> SubmissionSummary:
    return SubmissionSummary(
        sub_id,
        platform_submission_id,
        student_identifier,
        submitted_at,
        is_active_attempt,
        action,
        statuses.count(TargetStatus.DONE),
        statuses.count(TargetStatus.FAILED),
        statuses.count(TargetStatus.WAITING),
        statuses.count(TargetStatus.OPTED_OUT),
        ai_status,
    )


def summarize_target(
    target_id: uuid.UUID,
    identifier: str,
    kind: str,
    max_score: Decimal | None,
    statuses: list[TargetStatus],
) -> TargetSummary:
    return TargetSummary(
        target_id,
        identifier,
        kind,
        max_score,
        statuses.count(TargetStatus.DONE),
        statuses.count(TargetStatus.FAILED),
        statuses.count(TargetStatus.WAITING),
        statuses.count(TargetStatus.OPTED_OUT),
    )


def student_sort_key(s: TargetSubmission) -> tuple:
    """By student, unknown students last, then by platform id so ties are stable."""
    return (s.student_identifier is None, s.student_identifier or "", s.platform_submission_id)


def feedback_sort_key(f: FeedbackDetail) -> tuple:
    return (not f.is_selected, f.provider, f.model_name)


def clean(value: str | None) -> str | None:
    """Strip a form value, treating blank as absent."""
    if value is None:
        return None
    return value.strip() or None


def required(value: str | None, label: str) -> str:
    cleaned = clean(value)
    if cleaned is None:
        raise ValueError(f"{label} is required")
    return cleaned


REVIEW_RATINGS = range(1, 6)
REVIEW_COMMENT_LIMIT = 4000


def check_review(rating: int, comment: str | None) -> str | None:
    """Validate an FR-11 rating and return the cleaned comment."""
    if rating not in REVIEW_RATINGS:
        raise ValueError("Rating must be a whole number from 1 to 5")
    comment = clean(comment)
    if comment is not None and len(comment) > REVIEW_COMMENT_LIMIT:
        raise ValueError(f"Comment must be at most {REVIEW_COMMENT_LIMIT} characters")
    return comment


def check_test_outcomes(outcomes: list["TargetTestOutcome"]) -> None:
    for o in outcomes:
        if o.status is not None and o.status not in TEST_STATUSES:
            raise ValueError(f"status must be one of {', '.join(TEST_STATUSES)}, not {o.status!r}")


def check_ai_mode(ai_mode: str) -> None:
    if ai_mode not in AI_MODES:
        raise ValueError("Select Grading or Feedback for the assignment")


def check_assignment_fields(grading_mode: str, language: str, ai_mode: str | None = None) -> tuple[str, str]:
    if grading_mode not in GRADING_MODES:
        raise ValueError(f"grading mode must be one of {', '.join(GRADING_MODES)}, not {grading_mode!r}")
    if ai_mode is not None:
        check_ai_mode(ai_mode)
    return grading_mode, required(language, "Language").upper()


def check_target_fields(identifier: str, kind: str, max_score: Decimal | None) -> str:
    if kind not in TARGET_KINDS:
        raise ValueError(f"kind must be one of {', '.join(TARGET_KINDS)}, not {kind!r}")
    if max_score is not None and max_score < 0:
        raise ValueError("max score cannot be negative")
    return required(identifier, "Identifier")


def check_target_analysis(identifier: str, kind: str, language: str, analysis: dict,
                          max_score: Decimal | None, *, draft: bool = False,
                          rubric: RubricInput | None = None, ai_mode: str | None = None) -> tuple[dict, Decimal | None]:
    if ai_mode is not None:
        if draft:
            raise ValueError("Save the target and its rubric together")
        analysis = analysis_for_ai_mode(ai_mode, analysis)
    value = TypeAdapter(Analysis).validate_python(analysis)
    if draft:
        incomplete = (value.behavior == "ai_grading" and not value.grading_items
                      or value.behavior == "functional_test_feedback" and not value.functional_result_source)
        if incomplete:
            if max_score is not None:
                raise ValueError("Configure grading items before setting a maximum score")
            return asdict(value), None
    else:
        value = resolve_target_analysis(identifier, kind, language, value)
    settings = TargetSettings(
        identifier=identifier, kind=kind, max_score=max_score,
        analysis=value,
    )
    if rubric is not None:
        settings.validate_rubric(rubric)
    return asdict(settings.analysis), to_decimal(settings.max_score)


class IGradingRepository(ABC):
    @abstractmethod
    def upsert_submission(self, ref: SubmissionRef) -> uuid.UUID:
        """Return the submission's id, creating it on first report.

        New rows have unknown selection until Gradescope's active selections are synced.
        A rerun reports the same platform_submission_id and gets the same
        row back unchanged.
        """

    @abstractmethod
    def sync_active_submissions(
        self, assignment_id: uuid.UUID, platform_submission_ids: list[str],
    ) -> list[str]:
        """Replace an assignment's active selection with a complete platform snapshot.

        Return missing platform submission IDs without changing any rows.
        """

    @abstractmethod
    def create_targets_default_needed(self, submission_id: uuid.UUID) -> list[SubmissionTargetRef]:
        """One submission_target per registered target, ai_needed TRUE (AD-7).

        Idempotent: rows that already exist keep their state, so a rerun
        does not undo an opt-out or reopen a completed target.
        """

    @abstractmethod
    def set_ai_not_needed(self, submission_id: uuid.UUID, target: str) -> bool:
        """Opt a target out. Returns whether it was previously needed.

        Raises UnknownTargetError for a name not registered (AD-3).
        """

    @abstractmethod
    def add_test_result(
        self,
        submission_id: uuid.UUID,
        target: str,
        status: str,
        functional_test_feedback: str | None,
    ) -> None:
        """Record a test outcome against a target (AD-10).

        Takes the target name rather than a submission_target id, unlike
        the diagram, so the AD-3 check lives here for both calls.
        """

    @abstractmethod
    def decide_action(self, submission_id: uuid.UUID) -> ActionResult:
        """GRADE, DEFER or REEMIT for this run (AD-11)."""

    @abstractmethod
    def get_ai_execution_action(self, submission_id: uuid.UUID) -> str:
        """Return execute, deferred, or inactive without changing prior outcomes."""

    @abstractmethod
    def defer_submission_target(self, submission_id: uuid.UUID, target: str) -> str:
        """Atomically recheck permission and queue only an unauthorized NIGHTLY target.

        Return the current execution action, retaining prior outcomes and feedback.
        """

    @abstractmethod
    def authorize_for_grading(self, submission_id: uuid.UUID, trigger_source: str) -> bool:
        """Check rerun eligibility and grant initial NIGHTLY permission when needed.

        AI_FAILURES only checks existing permission. Return whether a new
        authorization was granted; reject ineligible submissions with ConflictError.
        """

    @abstractmethod
    def get_test_results(self, submission_id: uuid.UUID, target: str) -> list[TestResultRecord]:
        """A target's test results in recorded_at order, for the prompt (AD-10)."""

    @abstractmethod
    def get_cached_feedback(self, submission_id: uuid.UUID, target: str, digest: str) -> dict | None:
        """Read the selected successful target response when its grading inputs match."""

    @abstractmethod
    def save_feedback(self, submission_id: uuid.UUID, target: str, result: FeedbackResult) -> None:
        """Store every provider's feedback and complete the target.

        A rerun replaces the selected feedback while retaining earlier rows.
        Raises ConflictError if the target was opted out, and ValueError if
        the rubric is not this target's. Does not mark the submission successful.
        """

    @abstractmethod
    def mark_target_failed(self, submission_id: uuid.UUID, target: str, error: str) -> None:
        """Record the target error and atomically mark its submission FAILED."""

    @abstractmethod
    def set_submission_ai_status(self, submission_id: uuid.UUID, status: str) -> None:
        """Record the whole execution's SUCCEEDED or FAILED outcome.

        Success sets the completion guard; failure clears it. Only the
        explicit outcome of a complete execution may mark a submission successful.
        """

    @abstractmethod
    def mark_ai_complete_if_all_done(self, submission_id: uuid.UUID) -> bool:
        """Set the legacy guard only if every ai_needed target succeeded.

        Never overrides an explicit FAILED outcome. New execution reports
        use set_submission_ai_status instead of inferring an outcome from targets.
        """

    @abstractmethod
    def get_assignment_config(self, assignment_id: uuid.UUID) -> AssignmentConfig:
        """Targets in display order with their current rubric, and providers."""

    @abstractmethod
    def get_assignment_token(self, assignment_id: uuid.UUID) -> str:
        """Read the private credential used to package this assignment's connector."""

    @abstractmethod
    def get_pitt_settings(self) -> PittSettings:
        """Read the shared model and credential status without secret material."""

    @abstractmethod
    def get_pitt_credential(self) -> PittCredential:
        """Read the encrypted credential only for backend model execution."""

    @abstractmethod
    def save_pitt_settings(self, model: str, encrypted_key: str | None) -> None:
        """Atomically select the global Pitt model and advance its credential version."""

    @abstractmethod
    def get_selected_feedback(self, submission_id: uuid.UUID) -> FeedbackPackage:
        """Stored outcome of every ai_needed target, for REEMIT.

        Opted-out targets are left out: nothing was promised for them.
        """

    @abstractmethod
    def list_submissions_pending_ai(self, mode: str) -> list[SubmissionLocator]:
        """Submissions the nightly trigger should authorize and rerun.

        Include unfinished submissions without a FAILED outcome and failures
        still awaiting initial authorization. Restrict to active attempts on
        active assignments, oldest first.
        """

    @abstractmethod
    def list_submissions_failed_ai(self, retry_eligible: bool = False) -> list[SubmissionLocator]:
        """Active submissions with a FAILED AI outcome, across grading modes.

        Only active assignments and attempts are included, oldest first.
        Retry eligibility requires IMMEDIATE mode or prior NIGHTLY authorization.
        """

    # Instructor UI reads (05-sequence-instructor). Read-only.

    @abstractmethod
    def list_assignments(self) -> list[AssignmentSummary]:
        """Every assignment with its target and submission counts.

        Active first, then by name.
        """

    @abstractmethod
    def list_submissions(self, assignment_id: uuid.UUID, *, include_superseded: bool = True) -> list[SubmissionSummary]:
        """An assignment's submissions, newest first, optionally excluding superseded attempts."""

    @abstractmethod
    def get_submission_detail(self, submission_id: uuid.UUID) -> SubmissionDetail:
        """A submission's targets with their test results and every provider's feedback."""

    @abstractmethod
    def record_test_run(
        self, submission_id: uuid.UUID, run_id: str, outcomes: list[TargetTestOutcome]
    ) -> int:
        """Store one autograder run's test results and opt-outs, all or nothing.

        A run already recorded for this submission is skipped, so the hook can
        retry safely. Returns the number of test_result rows added (0 on a repeat).
        Outcomes for targets the submission doesn't have are ignored.
        """

    @abstractmethod
    def create_review(
        self, ai_feedback_id: uuid.UUID, *, rating: int, comment: str | None, reviewer: str | None
    ) -> uuid.UUID:
        """Record an instructor's 1-5 rating of one response (FR-11).

        Every call inserts a row, so re-rating keeps the earlier ratings as history.
        Returns the id of the submission the response belongs to.
        Raises NotFoundError for an unknown response and ValueError for a bad rating.
        """

    @abstractmethod
    def list_target_summaries(self, assignment_id: uuid.UUID) -> list[TargetSummary]:
        """Every target of an assignment in display order, with its submissions counted by status.

        Uses the same active attempts as get_target_submissions.
        """

    @abstractmethod
    def get_target_submissions(self, assignment_id: uuid.UUID, target_id: uuid.UUID) -> TargetSubmissions:
        """Active attempts with a test result or, in Grading mode, a recorded AI outcome.

        Raises NotFoundError if the target is not registered on this
        assignment, so it cannot be read under another assignment's URL.
        """

    @abstractmethod
    def list_results(self, assignment_id: uuid.UUID) -> AssignmentResults:
        """Every active attempt's outcome on every target, for the results dashboard.

        Each cell carries its latest test status, the selected AI score and
        whether it counts as a deduction (is_deduction). Raises NotFoundError
        for an unknown assignment.
        """

    # Instructor configuration writes (05-sequence-instructor).

    @abstractmethod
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
        """Create an assignment, in the course with this name and term.

        The course is created if it does not exist yet. Raises ValueError
        for a blank required field or an unknown grading mode, and
        ConflictError if the platform assignment id is already registered.
        """

    @abstractmethod
    def set_ai_mode(self, assignment_id: uuid.UUID, ai_mode: str) -> None:
        """Choose the assignment's mode while it has no targets."""

    @abstractmethod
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
        """Register a target, after the assignment's existing ones in display order.

        A supplied rubric is validated and saved in the same transaction.
        Assignments with a selected AI mode require a configured target.
        Raises ConflictError if the identifier is already registered on the
        assignment (AD-3), and ValueError for a blank identifier, an
        unknown kind, or a negative max score.
        """

    @abstractmethod
    def delete_target(self, assignment_id: uuid.UUID, target_id: uuid.UUID) -> None:
        """Remove a target, its rubric versions, and any placeholder submission links.

        Raise ConflictError for recorded grading activity or for a target with
        both a current rubric and submission links. Raise NotFoundError if the
        target is not registered on this assignment.
        """

    @abstractmethod
    def delete_assignment(self, assignment_id: uuid.UUID) -> None:
        """Remove an assignment and everything recorded under it.

        Deletes its targets, rubric versions, context files, submissions,
        submission links, test results, AI feedback, and reviews. Raises
        NotFoundError if the assignment does not exist.
        """

    @abstractmethod
    def set_context_notes(self, assignment_id: uuid.UUID, notes: str | None) -> None:
        """Replace the assignment's context notes; blank clears them.

        Raises ValueError if notes and files together exceed the context
        limit (app.assignment_context.check_context).
        """

    @abstractmethod
    def add_context_files(self, assignment_id: uuid.UUID, files: list[tuple[str, str]]) -> list[uuid.UUID]:
        """Attach (filename, extracted text) documents, all or none.

        Raises ValueError if the result would exceed the context limits.
        """

    @abstractmethod
    def delete_context_file(self, assignment_id: uuid.UUID, file_id: uuid.UUID) -> None:
        """NotFoundError if the file is not attached to this assignment."""

    @abstractmethod
    def upsert_rubric(
        self,
        grading_target_id: uuid.UUID,
        *,
        criteria_text: str,
        feedback_guidance: str | None,
        analysis_config: dict | None = None,
        max_score: Decimal | None = None,
    ) -> RubricConfig:
        """Make this the target's current rubric, as version n+1.

        Rubrics are versioned, not overwritten, so feedback keeps pointing
        at the rubric it was generated from. Saving text identical to the
        current rubric returns it unchanged rather than adding a version.
        Validate source selection and analysis before saving. When
        analysis_config is supplied, update it and max_score atomically
        with the rubric; otherwise validate and resolve the stored configuration.
        Raises ValueError for blank criteria or invalid target configuration.
        """

