"""LLM-based routing with immutable original question and server-owned context."""
from collections.abc import Mapping
import json

from pydantic import Field, model_validator

from .contracts import Intent, IntentKind, Question, StrictModel, TenantContext, WorkflowResult
from .graph import Handler, build_graph
from .llm_gateway import Attempt, ModelFailure, ModelGateway, RequestBudget
from .prompts import PromptSet


class HistoryTurn(StrictModel):
    question: str = Field(min_length=1, max_length=20000)
    intent: Intent


class RouterContext(StrictModel):
    """Supply only reviewed, authorized context from trusted server services."""
    company_name: str = Field(default="", max_length=200)
    scope_description: str = Field(default="", max_length=4000)
    approved_terms: tuple[str, ...] = ()
    history: tuple[HistoryTurn, ...] = Field(default=(), max_length=20)


class Decision(StrictModel):
    intent: Intent
    reply: str | None = Field(default=None, max_length=4000)

    @model_validator(mode="after")
    def validate_reply(self):
        direct = self.intent.kind in {IntentKind.CONVERSATION, IntentKind.OUT_OF_SCOPE}
        if direct and not self.reply:
            raise ValueError("Direct route requires a reply")
        if not direct and self.reply is not None:
            raise ValueError("Retrieval and clarification routes forbid direct replies")
        return self


class IntentOutcome(StrictModel):
    question: Question
    intent: Intent | None = None
    route: str
    result: WorkflowResult
    prompt_version: str
    prompt_fingerprint: str


# Coarse permission checks only; each specialized handler must enforce all source ACLs.
REQUIRED = {
    IntentKind.DATABASE: ("database:read",),
    IntentKind.DOCUMENTS: ("documents:read",),
    IntentKind.HYBRID: ("database:read", "documents:read"),
    IntentKind.METADATA: ("database:read", "metadata:read"),
}


class IntentService:
    def __init__(self, gateway: ModelGateway, prompts: PromptSet, *, repair_attempts: int = 1):
        self.gateway = gateway
        self.prompts = prompts
        self.repairs = repair_attempts

    def run(self, question: Question, tenant: TenantContext, context: RouterContext,
            budget: RequestBudget, handlers: Mapping[IntentKind, Handler] | None = None) -> IntentOutcome:
        # This internal entry point accepts only server-authenticated context.
        # A request-local graph prevents captured decision/budget from leaking across requests.
        def outcome(route, result, intent=None):
            return IntentOutcome(question=question, route=route, result=result, intent=intent,
                prompt_version=self.prompts.version, prompt_fingerprint=self.prompts.fingerprint)

        if "chat:use" not in tenant.permissions:
            return outcome("access_denied", WorkflowResult(status="access_denied", error_code="chat_permission_required"))

        decision = None

        def classify(q, ctx):
            nonlocal decision
            if q != question or ctx != tenant:
                raise ModelFailure("request_context_mismatch")
            payload = json.dumps({"question": q.text, "company_context": context.model_dump(mode="json")},
                                 ensure_ascii=False)
            decision = self.gateway.structured(system=self.prompts.intent, user=payload,
                         schema=Decision, budget=budget, repair_attempts=self.repairs)
            return decision.intent

        def dispatch(kind):
            def handle(q, intent, ctx):
                if any(p not in ctx.permissions for p in REQUIRED.get(kind, ())):
                    return WorkflowResult(status="access_denied", error_code="source_permission_required")
                if kind == IntentKind.CLARIFICATION:
                    return WorkflowResult(status="clarification", answer=intent.clarification)
                if kind in {IntentKind.CONVERSATION, IntentKind.OUT_OF_SCOPE}:
                    status = "ok" if kind == IntentKind.CONVERSATION else "out_of_scope"
                    return WorkflowResult(status=status, answer=decision.reply)
                handler = (handlers or {}).get(kind)
                if handler is None:
                    return WorkflowResult(status="not_implemented", error_code="workflow_not_implemented")
                return handler(q, intent, ctx)
            return handle

        graph = build_graph(classify, {kind: dispatch(kind) for kind in IntentKind})
        try:
            state = graph.invoke({"question": question}, context=tenant, config={"recursion_limit": 8})
        except ModelFailure as exc:
            return outcome("model_error", WorkflowResult(status="error", error_code=exc.code))
        return outcome(state["route"], state["result"], state["intent"])
