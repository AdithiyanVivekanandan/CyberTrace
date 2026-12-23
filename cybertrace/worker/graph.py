"""The LangGraph host. The thread of a job is its ID, so a retry resumes after the last step.

A checkpoint holds the job ID and which step comes next. It never holds text: steps pass nothing
on through it, and their errors are reduced to a code before LangGraph sees them.
"""

from collections.abc import Awaitable, Callable, Sequence
from typing import Any, TypedDict

from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.runtime import Runtime
from langsmith.run_helpers import tracing_context

from cybertrace.worker.failures import failure
from cybertrace.worker.job import JobRun

Step = Callable[[JobRun], Awaitable[None]]


class State(TypedDict):
    job_id: str


Graph = CompiledStateGraph[Any, Any, Any, Any]


# Any: LangGraph's node and compiled graph types are internal protocols that cannot be named here.
def node(step: Step) -> Any:  # noqa: ANN401
    async def run(state: State, runtime: Runtime[JobRun]) -> None:
        try:
            await step(runtime.context)
        except Exception as error:  # noqa: BLE001 - LangGraph stores the error it is given
            raise failure(error) from None

    return run


def chain(steps: Sequence[Step], checkpointer: BaseCheckpointSaver[str]) -> Graph:
    """A graph that runs the steps one after another."""
    builder = StateGraph(State, context_schema=JobRun)
    names = [f"step_{number}" for number in range(len(steps))]
    for name, step in zip(names, steps, strict=True):
        builder.add_node(name, node(step))
    for before, after in zip([START, *names], [*names, END], strict=True):
        builder.add_edge(before, after)
    return builder.compile(checkpointer=checkpointer)


async def run_graph(graph: Graph, run: JobRun) -> None:
    """Start the job's graph, or continue it where an earlier attempt stopped."""
    config: RunnableConfig = {"configurable": {"thread_id": str(run.job.job_id)}}
    # The second guard against data leaving this machine: no tracing service is ever used.
    with tracing_context(enabled=False):
        stopped = (await graph.aget_state(config)).next
        start: State | None = None if stopped else {"job_id": str(run.job.job_id)}
        await graph.ainvoke(start, config, context=run, durability="sync")
