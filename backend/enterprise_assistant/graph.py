"""Conditional dispatch; this phase does not implement business retrieval."""
from collections.abc import Callable, Mapping
from typing import TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.runtime import Runtime

from .contracts import Intent, IntentKind, Question, ResultStatus, TenantContext, WorkflowResult


class GraphState(TypedDict, total=False):
    question: Question | dict
    intent: Intent | dict
    result: WorkflowResult | dict
    route: str


Classifier = Callable[[Question, TenantContext], Intent]
Handler = Callable[[Question, Intent, TenantContext], WorkflowResult]


def build_graph(classify: Classifier, handlers: Mapping[IntentKind, Handler], *, checkpointer=None):
    def pack(value):
        return value.model_dump(mode="json") if checkpointer is not None else value
    # Copy the registry so it cannot change during request execution.
    registered = dict(handlers)
    graph = StateGraph(GraphState, context_schema=TenantContext)

    def understand(state: GraphState, runtime: Runtime[TenantContext]):
        if not isinstance(runtime.context, TenantContext):
            raise PermissionError("Trusted tenant context required")
        question = Question.model_validate(state["question"])
        intent = Intent.model_validate(classify(question, runtime.context))
        return {"intent": pack(intent), "route": intent.kind.value}

    def route(state: GraphState) -> str:
        return Intent.model_validate(state["intent"]).kind.value

    def node_for(kind: IntentKind):
        def execute(state: GraphState, runtime: Runtime[TenantContext]):
            if not isinstance(runtime.context, TenantContext):
                raise PermissionError("Trusted tenant context required")
            question = Question.model_validate(state["question"])
            intent = Intent.model_validate(state["intent"])
            if intent.kind != kind:
                raise RuntimeError("Route mismatch")
            handler = registered.get(kind)
            if handler is None:
                result = WorkflowResult(
                    status=ResultStatus.NOT_IMPLEMENTED,
                    error_code="workflow_not_implemented",
                )
            else:
                result = WorkflowResult.model_validate(handler(question, intent, runtime.context))
            return {"result": pack(result)}
        return execute

    graph.add_node("understand", understand)
    graph.add_edge(START, "understand")
    paths = {}
    for kind in IntentKind:
        name = f"handle_{kind.value}"
        graph.add_node(name, node_for(kind))
        graph.add_edge(name, END)
        paths[kind.value] = name
    graph.add_conditional_edges("understand", route, paths)
    return graph.compile(checkpointer=checkpointer)
