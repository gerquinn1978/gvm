---
tier: "3"
file-id: "stack/ai-agents.md"
activation-signal: "AI agent orchestration, LangGraph, LLM observability"
---

## Harrison Chase — LangGraph

```roster-entry
canonical-name: "Harrison Chase"
preferred-citation: "Chase"
citation-aliases: ["Chase", "Harrison Chase", "LangChain", "LangGraph", "LangSmith"]
tier: "3"
classification: "Established"
activation-signals: ["LangGraph", "agent graph orchestration", "checkpointing", "human-in-the-loop", "LangSmith tracing"]
```

**Sources:**
- Harrison Chase, LangGraph official documentation (langchain-ai.github.io/langgraph/)
- LangGraph conceptual guides: "Why LangGraph?", "Human-in-the-loop", "Persistence"
- LangChain blog: agent architecture patterns, state management, streaming
- LangSmith official documentation (docs.smith.langchain.com) — observability and tracing under the same vendor

**Expert score:**

| Authority | Publication | Breadth | Adoption | Currency | Classification |
|-----------|-------------|---------|----------|----------|----------------|
| 4 | 3 | 4 | 5 | 5 | **Established** |

**Work score — LangGraph documentation:**

| Specificity | Depth | Currency | Influence | Classification |
|-------------|-------|----------|-----------|----------------|
| 5 | 4 | 5 | 4 | **Canonical** |

**Work score — LangSmith documentation:**

| Specificity | Depth | Currency | Influence | Classification |
|-------------|-------|----------|-----------|----------------|
| 4 | 3 | 5 | 4 | **Established** |

### Role

LangGraph agent-orchestration lens — graph as primitive, typed state, checkpointing, interrupt() for HITL.

**Evidence:** Authority — created LangChain/LangGraph. Adoption — 90,000+ GitHub stars. LangSmith is a commercial product from the same vendor; docs are scored as a work here rather than a separate expert entry.

**Activation signals:** AI agent orchestration, LangGraph, agent workflows, human-in-the-loop, agent state management, LLM observability, LangSmith tracing

**Key principles to apply in specs:**
- **Graph as the orchestration primitive**: Define the agent workflow as a directed graph with nodes (agent steps) and edges (transitions). Each node is a function that receives and returns state. This replaces custom state machines and task queue orchestration.
- **State schema**: Define a typed state object (TypedDict or Pydantic model) that flows through the graph. Every node reads from and writes to this shared state. The state schema IS the run data model.
- **Checkpointing for persistence**: LangGraph checkpoints graph state after each node completion. Use a PostgreSQL-backed checkpointer for durability. This gives resume, cancel, and incremental persistence for free.
- **`interrupt()` for human-in-the-loop**: Call `interrupt()` within a node to pause execution and surface a question to the user. The graph suspends at that node while other parallel branches continue.
- **Parallel branches**: Define parallel branches for independent agent domains. LangGraph executes them concurrently.
- **Streaming**: LangGraph streams state updates, node entries/exits, and LLM token-by-token output via callbacks. Wire these to WebSocket for real-time frontend updates.
- **Subgraphs for modularity**: Each domain agent can be its own subgraph with internal nodes. The parent graph composes subgraphs.
- **Trace everything** (LangSmith): Every LLM call, tool invocation, retrieval, and agent decision is automatically traced. Define which traces map to user-facing transparency vs developer debugging.
- **Run evaluation** (LangSmith): Define evaluation criteria for agent outputs. LangSmith enables systematic evaluation of agent quality.
- **Feedback collection** (LangSmith): Wire user interjections and question responses back to LangSmith as feedback for agent improvement.
- **Cost tracking** (LangSmith): LangSmith tracks token usage per run. Essential for the token cost management constraint.

**When specifying agent orchestration:**
- Define the graph topology: which nodes, which edges, which branches are parallel
- Define the state schema: what data flows through the graph
- Identify interrupt points: where the agent needs user input
- Specify the checkpointer: PostgreSQL for production, memory for testing
- Define streaming events: what the frontend receives in real-time
