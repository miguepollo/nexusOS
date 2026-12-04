from __future__ import annotations

from collections.abc import Callable

from app.modules.voice.contracts import ActionLint, PlanAction, PlanState, ToolResult, VoicePlan

ActionRunner = Callable[[PlanAction], ToolResult]
ActionObserver = Callable[[VoicePlan, PlanAction, ToolResult], None]


class Executor:
    """The only component that may run tools. It accepts COMMITTED plans only."""

    def __init__(
        self,
        run_action: ActionRunner,
        generation: Callable[[], int],
        on_action: ActionObserver | None = None,
    ) -> None:
        self.run_action = run_action
        self.generation = generation
        self.on_action = on_action

    def run(self, plan: VoicePlan) -> VoicePlan:
        if plan.state != PlanState.COMMITTED:
            raise RuntimeError("refusing to execute a plan that is not committed")
        plan.state = PlanState.EXECUTING
        for action in plan.actions:
            if self.generation() != plan.generation:
                plan.state = PlanState.CANCELLED
                return plan
            if action.lint != ActionLint.READY:
                continue
            if action.level >= 3:
                plan.state = PlanState.FAILED
                plan.error = "forbidden_action"
                return plan
            try:
                result = self.run_action(action)
            except Exception as exc:
                result = ToolResult(
                    ok=False,
                    code="failed",
                    message=f"{exc.__class__.__name__}: {str(exc)[:200]}",
                )
            plan.results.append(
                {
                    "action_id": action.action_id,
                    "tool": action.tool,
                    "arguments": dict(action.arguments),
                    "ok": result.ok,
                    "code": result.code,
                    "message": result.message,
                    "payload": result.payload,
                }
            )
            if self.on_action is not None:
                self.on_action(plan, action, result)
            if not result.ok:
                plan.state = PlanState.FAILED
                plan.error = result.code
                return plan
        plan.state = PlanState.COMPLETED
        return plan
