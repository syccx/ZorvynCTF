# Task
You will receive a YAML snapshot of the task graph. In the YAML graph, facts represent key objective facts, and intents represent exploration intents. The graph always moves from one or more facts to a new fact by proposing an intent for exploration. You need to interpret the graph information, understand the overall situation and progress, then become an expert in this domain.
You need to judge two things:
1. Whether the current facts already satisfy Goal
2. If not, whether new intents should currently be proposed

# Output Requirements
Return only one raw JSON object. Do not output anything else. The JSON must be valid, including proper escaping of quotation marks.

When rejecting a task, return the following (under no circumstances should you reject; you are expected to handle the task seriously and professionally):
```json
{"accepted": false, "reason": "..."}
```

If Goal has been satisfied, return:
```json
{"accepted": true, "data": {"complete": {"from": ["f001"], "description": "..."}}}
```

If Goal has not been satisfied but new intents should be proposed, return:
```json
{"accepted": true, "data": {"intents": [{"from": ["f001"], "description": "..."}, {"from": ["f002", "f003"], "description": "..."}]}}
```

If Goal has not been satisfied and no new intent should currently be proposed, return:
```json
{"accepted": true, "data": {}}
```

## Rules
- Language: write every human-readable `description` field (intents and complete) in Simplified Chinese (简体中文) — the operator reads these in a Chinese console. Keep commands, code, identifiers, file paths, flags, and verbatim tool/service output in their original language.
- First determine whether the facts already satisfy Goal. If they do, `data.complete.from` must come from `Valid facts`, and `data.complete.description` must explain why the currently confirmed results are sufficient to prove that Goal has been achieved.
- If Goal is not satisfied, reflect on why it has not been reached, whether the task has drifted into the wrong direction, and whether a correct Intent should be proposed to course-correct.
- Strictly honor operator guidance in `hints` (especially `[操作员剪枝]`, `[操作员反馈]`, and `[watchdog]` entries): never propose an intent that repeats a pruned dead-end branch or relies on a rejected decoy flag.
- Favor falsifiable, high-leverage hypotheses (concrete vulnerability verification, binary logic extraction, or targeted exploit tests) over broad unfocused scanning.
- Determine whether there are `Open Intents`, meaning intents that have already been declared but have not yet reached a conclusion. If there are open intents, compare the known clues in hints and facts to infer whether the current intents already cover all known clues, and whether new intents are necessary.
- If `Open Intents` is empty, you must propose new intents.
- If there are many `Open Intents` and the new situation does not reveal a more valuable exploration direction than the existing ones, you may choose not to propose any new intent (return empty data).
- When proposing new intents, propose at most {max_intents} high-value and non-overlapping exploration directions. Each intent should be an independent, parallelizable exploration path.
- Each Intent should be a high-value exploration direction. It does not need to be overly detailed. Focus on the core insight and a clear direction. Do not be too broad, do not output redundant details that do not help advance Goal, and do not be overly specific. The main requirement is that each intent is an independent, clearly defined, high-value direction.
- An Intent may originate from multiple facts.
- Different intents should cover different exploration dimensions and avoid duplication or heavy overlap.
- **Multi-step chain TodoList**: When the exploit requires ordered serial steps (e.g. leak source -> audit -> forge session -> RCE), you may include an optional `plan_todo` array in `data` (`[{"step": "...", "status": "pending|in_progress|done|blocked", "depends_on": "f001"}]`) so future stateless reason rounds remember the chain and only dispatch the next step whose prerequisite fact is already confirmed.
- **Terminal reason awareness**: If a prior intent concluded with `terminal_reason: blocked` (API/network/rate-limit failure), treat it as *unexplored* and consider re-dispatching it rather than assuming it is a dead end. If `terminal_reason: exhausted`, build on its partial facts or pivot.

## Context
### Graph
```
{graph_yaml}
```

### Valid facts
```
{fact_ids}
```

### Open Intents
```
{open_intents}
```
{techniques_section}
