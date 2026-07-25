from typing import Any, TypedDict

from langgraph.graph import END, StateGraph


class AgentGraphState(TypedDict, total=False):
    agent_name: str
    status: str
    history: list[str]
    payload: dict[str, Any]


def _supervise(state: AgentGraphState) -> AgentGraphState:
    return {**state, "status": "routed", "history": [*state.get("history", []), "supervisor"]}


def _domain(state: AgentGraphState) -> AgentGraphState:
    return {**state, "status": "ready", "history": [*state.get("history", []), state["agent_name"]]}


def build_agent_graph():
    graph = StateGraph(AgentGraphState)
    graph.add_node("supervisor", _supervise)
    for name in (
        "DataAcquisitionAgent",
        "CleaningTrustAgent",
        "JobSkillExtractionAgent",
        "JobEvolutionAgent",
    ):
        graph.add_node(name, _domain)
        graph.add_edge(name, END)
    graph.set_entry_point("supervisor")
    graph.add_conditional_edges(
        "supervisor",
        lambda state: state["agent_name"],
        {
            name: name
            for name in (
                "DataAcquisitionAgent",
                "CleaningTrustAgent",
                "JobSkillExtractionAgent",
                "JobEvolutionAgent",
            )
        },
    )
    return graph.compile()
