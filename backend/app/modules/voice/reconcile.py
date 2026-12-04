from __future__ import annotations

from collections.abc import Callable
from uuid import uuid4

from app.modules.voice.contracts import (
    ActionLint,
    ModelOutput,
    PlanAction,
    PlanState,
    VoicePlan,
    normalize,
    same_request,
    transcript_hash,
)
from app.modules.voice.conversation import FIXED_CANNOT, FIXED_OLLAMA_DOWN
from app.modules.voice.planner import PlannerResult
from app.modules.voice.tools import registry

PlannerCall = Callable[[str], PlannerResult]
ConfirmationFactory = Callable[[VoicePlan], list[dict]]


def lint_plan(
    raw: object,
    *,
    mode: str,
    transcript: str,
    cache: dict,
    generation: int,
    utterance_id: str,
    plan_id: str | None = None,
    revision: int = 1,
    snapshot_id: int = 1,
) -> VoicePlan:
    output = ModelOutput.model_validate(raw)
    actions = []
    for item in output.actions:
        lint, reason, level, cleaned, timeout_s = registry.lint_action(item.tool, item.arguments, cache)
        actions.append(
            PlanAction(
                action_id=str(uuid4()),
                tool=item.tool,
                arguments=cleaned,
                lint=lint,
                reason=reason,
                level=level,
                timeout_s=timeout_s,
            )
        )
    return VoicePlan(
        plan_id=plan_id or str(uuid4()),
        revision=revision,
        utterance_id=utterance_id,
        generation=generation,
        state=PlanState.SPECULATIVE,
        mode="SPECULATIVE" if mode == "SPECULATIVE" else "FINAL",
        snapshot_id=snapshot_id,
        transcript=transcript,
        transcript_hash=transcript_hash(transcript),
        say=output.say.strip()[:280],
        clarification=output.clarification.strip()[:200] if output.clarification else None,
        actions=actions,
    )


def relint_plan(
    existing: VoicePlan,
    *,
    transcript: str,
    cache: dict,
    plan_id: str,
    revision: int,
) -> VoicePlan:
    actions = []
    for action in existing.actions:
        lint, reason, level, cleaned, timeout_s = registry.lint_action(action.tool, action.arguments, cache)
        actions.append(
            PlanAction(
                action_id=action.action_id,
                tool=action.tool,
                arguments=cleaned,
                lint=lint,
                reason=reason,
                level=level,
                timeout_s=timeout_s,
            )
        )
    return VoicePlan(
        plan_id=plan_id,
        revision=revision,
        utterance_id=existing.utterance_id,
        generation=existing.generation,
        state=PlanState.SPECULATIVE,
        mode="FINAL",
        snapshot_id=existing.snapshot_id,
        transcript=transcript,
        transcript_hash=transcript_hash(transcript),
        say=existing.say,
        clarification=existing.clarification,
        actions=actions,
        deferred=existing.deferred,
    )


class Reconciler:
    """The only place where speech end becomes a decision. It never executes."""

    def __init__(
        self,
        cache: Callable[[], dict],
        planner_call: PlannerCall,
        confirmations: ConfirmationFactory | None = None,
    ) -> None:
        self.cache = cache
        self.planner_call = planner_call
        self.confirmations = confirmations

    def commit(
        self,
        *,
        final_text: str,
        speculative: VoicePlan | None,
        generation: int,
        utterance_id: str,
        snapshot_id: int,
    ) -> VoicePlan:
        cache = self.cache()
        final_norm = normalize(final_text)
        if (
            speculative is not None
            and speculative.state == PlanState.SPECULATIVE
            and speculative.generation == generation
            and same_request(speculative.transcript, final_norm)
        ):
            plan = relint_plan(
                speculative,
                transcript=final_text,
                cache=cache,
                plan_id=speculative.plan_id,
                revision=speculative.revision + 1,
            )
        else:
            result = self.planner_call(final_text)
            if result.object is None:
                return self._failed(
                    final_text,
                    result.error or "planner_failed",
                    generation,
                    utterance_id,
                    snapshot_id,
                )
            plan = lint_plan(
                result.object,
                mode="FINAL",
                transcript=final_text,
                cache=cache,
                generation=generation,
                utterance_id=utterance_id,
                snapshot_id=snapshot_id,
            )
        ready = [action for action in plan.actions if action.lint == ActionLint.READY]
        if not ready:
            plan.state = PlanState.FAILED
            plan.say = plan.clarification or FIXED_CANNOT
            plan.error = "no_ready_actions"
            return plan
        if any(action.level >= 2 for action in ready):
            if self.confirmations is not None:
                plan.confirmations = self.confirmations(plan)
            plan.state = PlanState.AWAITING_CONFIRMATION
            return plan
        plan.state = PlanState.COMMITTED
        return plan

    def _failed(
        self,
        transcript: str,
        error: str,
        generation: int,
        utterance_id: str,
        snapshot_id: int,
    ) -> VoicePlan:
        lowered = error.casefold()
        fixed = FIXED_OLLAMA_DOWN if any(
            token in lowered for token in ("refused", "not running", "connection", "ollama", "unreachable")
        ) else FIXED_CANNOT
        return VoicePlan(
            plan_id=str(uuid4()),
            utterance_id=utterance_id,
            generation=generation,
            state=PlanState.FAILED,
            mode="FINAL",
            snapshot_id=snapshot_id,
            transcript=transcript,
            transcript_hash=transcript_hash(transcript),
            say=fixed,
            actions=[],
            error=error[:300],
        )


def commit_utterance(
    final_text: str,
    *,
    speculative: VoicePlan | None = None,
    generation: int,
    utterance_id: str,
    snapshot_id: int = 1,
    cache: dict | Callable[[], dict] | None = None,
    planner_call: PlannerCall,
    confirmations: ConfirmationFactory | None = None,
) -> VoicePlan:
    """Module-level form of the commit protocol used by the runtime and tests."""
    cache_callable = cache if callable(cache) else (lambda: cache or {})
    return Reconciler(cache_callable, planner_call, confirmations).commit(
        final_text=final_text,
        speculative=speculative,
        generation=generation,
        utterance_id=utterance_id,
        snapshot_id=snapshot_id,
    )
