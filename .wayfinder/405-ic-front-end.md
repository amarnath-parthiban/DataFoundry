---
id: "405"
title: The front end: a written workflow language and the LLM
labels: [wayfinder:grilling]
status: open
assignee:
parent: "400"
blocked_by: ["404", "409"]
---

## Question

How does a request become IR? Decide:

- The written workflow language (the brief's small DSL): its syntax, whether it is a grammar of its own or the IR written as YAML or JSON, and its error messages. It is the way in when Ollama is down (rule 11).
- The LLM's job, if ticket 403 puts it in: natural language to IR only. What it is given (the request, the operation catalogue, the source's table and column names; never rows), and what it may not do (emit SQL or Python, invent a column, choose to skip approval).
- How its output is validated before it enters domain logic (rule 4): constrained to the IR's schema, then through the same validation passes as a written workflow, with nothing run until a person has seen the plan.
- What happens with an ambiguous request: the model asks a question, returns several candidates, or fails with a reason.
- The model, pinned by digest, and its prompt version; what `docs/AI_ENGINEERING.md` adds.

Needs the maintainer's decision: the language's syntax, and the model.
