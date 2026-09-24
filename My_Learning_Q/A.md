# ENGINEERING DEPTH — LEARNING Q/A

> Purpose: Build genuine engineering understanding while developing the project.
>
> Rule: Do not learn technologies for their names. Learn the problem they solve,
> the mechanism underneath, the tradeoffs, failure modes, and how to verify them.
>
> Target difficulty: ~60%.
>
> If I know the answer immediately → probably too easy.
> If I have absolutely no idea → investigate first.
> If I can form a hypothesis but need to verify it → PERFECT.

---

# 0. HOW TO USE THIS FILE

For every significant feature, library, architecture decision, or bug:

1. What are we building?
2. Why are we building it?
3. What problem does it solve?
4. How does it work internally?
5. Why did we choose this approach?
6. What alternatives exist?
7. What can go wrong?
8. How do we know it works?
9. What happens at 10× scale?
10. What would I change in production?

### Learning loop

```text
Encounter something new
        ↓
Predict how it works
        ↓
Write my answer
        ↓
Investigate
        ↓
Build / modify
        ↓
Test / break it
        ↓
Compare prediction vs reality
        ↓
Write what I learned
```

Never use AI only to obtain the answer.

First make a prediction.

---

# 1. ARCHITECTURE

### Understand

* What are the major components?
* What responsibility does each component own?
* What is the data flow through the system?
* What is the control flow?
* Which components are stateful?
* Which components are stateless?
* Where does information enter the system?
* Where does information leave it?
* Where does the system make decisions?
* Where does the system execute decisions?

### Challenge

* Why does this component exist?
* Could we remove it?
* What happens if it fails?
* What is the single biggest architectural bottleneck?
* Where is coupling highest?
* Where are the abstractions?
* Which component knows too much?
* Which component should not know about another component?
* What assumptions are hidden in this architecture?
* What would break first at 10× traffic?
* What would I redesign at 100×?
* Which part is currently over-engineered?

### Ownership test

> Draw the architecture from memory without looking at the repository.

---

# 2. DATABASE

### Understand

* What entities exist?
* Why does each table exist?
* What are the primary keys?
* What are the foreign keys?
* Why is the schema structured this way?
* What relationships exist?
* What is normalized?
* What is intentionally denormalized?
* Which columns need indexes?
* Why?
* What queries are most frequent?

### Challenge

* What happens if two requests modify the same record?
* What happens if insertion fails halfway through?
* What requires a transaction?
* What happens when the database is unavailable?
* What queries become slow as the dataset grows?
* What indexes would I add?
* Which index could actually hurt writes?
* What data should be cached?
* What should never be duplicated?
* How would I migrate this schema without downtime?

### Ownership test

> Given a feature request, design the required schema before asking AI.

---

# 3. RETRIEVAL

* What exactly are we retrieving?
* Why are we retrieving it?
* What determines relevance?
* What is recall?
* What is precision?
* Where can retrieval fail?
* What metadata filters exist?
* What happens when retrieval returns nothing?
* What happens when retrieval returns too much?
* How do we rank results?
* Do we need reranking?
* What is the latency of retrieval?
* How do we evaluate retrieval independently from generation?

### Challenge

> If the final answer is wrong, how do I determine whether retrieval or reasoning caused the failure?

---

# 4. RAG

* What is the actual RAG pipeline?
* Where is chunking performed?
* Why this chunk size?
* What information can chunking destroy?
* Which embedding model are we using?
* What does the embedding represent?
* What similarity metric is used?
* Why?
* How many chunks are retrieved?
* Why that number?
* What causes context dilution?
* What causes retrieval misses?
* What causes irrelevant context?
* When should we use keyword search instead?
* When should we use hybrid search?
* When should we use reranking?

### Challenge

> Construct a query where our current RAG system should fail.

Then test it.

---

# 5. AGENTS

* What makes this system an agent rather than a normal pipeline?
* What decisions does the model actually make?
* What tools can it call?
* How does it select a tool?
* What state does the agent maintain?
* How does the loop terminate?
* What happens if the model loops forever?
* What happens if a tool fails?
* What happens if the model calls the wrong tool?
* Where should deterministic code replace an agent?
* Which parts actually require an LLM?
* Could this workflow be implemented as a state machine?

### Challenge

> Remove the LLM from one part of the workflow. Does the system improve or worsen?

---

# 6. MODEL ROUTING

* Why are multiple models being used?
* What capability does each model provide?
* What determines model selection?
* What is the cost/latency difference?
* What is the quality difference?
* What happens when the preferred model fails?
* Could a smaller model handle this task?
* What tasks should NEVER reach the expensive model?
* How do we measure routing quality?

### Challenge

> Design a routing policy that minimizes inference cost while preserving answer quality.

---

# 7. JEV / CLASSIFICATION / DECISION LAYER

* What decision are we trying to make?
* Is this actually a classification problem?
* What are the classes?
* Are the classes mutually exclusive?
* What happens when the correct class is missing?
* What does confidence mean here?
* How is confidence obtained?
* What threshold triggers each route?
* What happens to borderline cases?
* Why use a classifier instead of an LLM?
* What are the false-positive costs?
* What are the false-negative costs?
* How would we evaluate the classifier?

### Challenge

> Which is worse for our system: rejecting a relevant document or analysing an irrelevant document?

Then determine whether the threshold should reflect that asymmetry.

---

# 8. EVALUATION

* What does "good" mean for this system?
* What metrics actually matter?
* How do we measure correctness?
* How do we measure groundedness?
* How do we measure retrieval quality?
* How do we detect regressions?
* What is our evaluation dataset?
* How many test cases do we have?
* Are the tests representative?
* Which failures are catastrophic?
* Which failures are merely annoying?

### Challenge

> Create 20 representative questions that should expose weaknesses in the system.

Then run them after every major architectural change.

---

# 9. GUARDRAILS

* What can the system do that it should not?
* What inputs are dangerous?
* Can retrieved documents contain prompt injection?
* Can tools be manipulated?
* Can the model invent evidence?
* Can the model access something it shouldn't?
* What should be validated deterministically?
* What should be left to the model?
* Where should permissions be enforced?

### Challenge

> Try to break the system intentionally.

Examples:

* prompt injection
* malicious source
* malformed document
* fake citation
* unsupported claim
* tool failure
* conflicting sources

---

# 10. LLMOPS

* How do we know what happened during a run?
* What should be logged?
* What should be traced?
* What model version produced this output?
* What prompt version was used?
* How do we reproduce a failure?
* How do we compare model versions?
* How do we monitor latency?
* How do we monitor token usage?
* How do we monitor failures?
* How do we detect quality degradation?

### Challenge

> A user reports that the system produced a wrong answer yesterday.

Can I determine:

```text
query
→ retrieved sources
→ model
→ prompt
→ tool calls
→ intermediate decisions
→ final answer
```

without guessing?

---

# 11. PERFORMANCE

* What is the slowest component?
* What is CPU-bound?
* What is I/O-bound?
* What is model-bound?
* What can run concurrently?
* What can be cached?
* What can be eliminated?
* What is the latency budget?
* What happens under concurrent requests?
* What happens when the local model is busy?

### Challenge

> Reduce total latency by 30% without reducing answer quality.

Measure before and after.

---

# 12. SECURITY

* What inputs are untrusted?
* What outputs are untrusted?
* Can users inject instructions?
* Can documents inject instructions?
* Can tools be abused?
* What secrets exist?
* Where are secrets stored?
* What permissions does each component have?
* What data should never enter logs?
* What happens if the database is compromised?

### Challenge

> Assume every external document is malicious.

What breaks?

---

# 13. SCALING

For every important component:

### Current

* What is the current workload?
* What is the current latency?
* What is the current memory usage?
* What is the current storage requirement?

### 10×

* What breaks?
* What becomes slow?
* What becomes expensive?

### 100×

* What architecture must change?
* What can remain unchanged?

### 1000×

* Would the current architecture survive?
* What would I replace?

---

# 14. FAILURE MODES

For every component:

```text
Expected input
Unexpected input
Missing input
Malformed input
Slow input
Duplicate input
Conflicting input
Adversarial input
Dependency failure
Model failure
Database failure
Network failure
```

Ask:

* What happens?
* Does the system recover?
* Does it retry?
* Does it degrade gracefully?
* Does it fail loudly?
* Does it corrupt data?
* Can we reproduce the failure?

---

# 15. WHY THIS > ALTERNATIVE

For every major technology:

```text
Current choice:
Why?

Alternative 1:
Why not?

Alternative 2:
Why not?

What would make us switch?

What tradeoff did we accept?
```

Examples:

* PostgreSQL vs MongoDB
* vector search vs keyword search
* RAG vs fine-tuning
* agent vs deterministic pipeline
* local model vs API model
* classifier vs LLM
* synchronous vs asynchronous
* REST vs WebSocket
* SQL vs ORM

---

# 16. FUTURE PROBLEMS

For every feature ask:

### Today

Why does it work?

### Tomorrow

What assumption will stop being true?

### Production

What will become expensive?

### Scale

What will become slow?

### Reliability

What will fail?

### Security

What attack becomes possible?

### Maintenance

What becomes difficult to change?

---

# 17. CODE OWNERSHIP

For important code:

* What does this function do?
* What inputs does it expect?
* What does it return?
* What side effects does it have?
* What exceptions can occur?
* Why is it structured this way?
* Could I rewrite it?
* Could I test it independently?
* What would happen if I removed it?

### Ownership test

> Close the AI assistant and explain the execution path.

---

# 18. AI / ML FUNDAMENTALS

When using a model:

* What is the model actually doing?
* What are its inputs?
* What are its outputs?
* What was it trained to do?
* What is inference?
* What determines model quality?
* What determines latency?
* What determines memory usage?
* What causes hallucination?
* What causes distribution shift?
* What does confidence actually mean?
* What happens when the model encounters something outside its training distribution?

---

# 19. SYSTEM DESIGN

For every major feature:

```text
Requirements
    ↓
Constraints
    ↓
Architecture
    ↓
Data model
    ↓
APIs
    ↓
Failure handling
    ↓
Observability
    ↓
Testing
    ↓
Scaling
```

Ask:

* What is the simplest architecture that works?
* What is the bottleneck?
* What is the failure boundary?
* What should be asynchronous?
* What should be cached?
* What should be persisted?
* What should be stateless?

---

# 20. THE "NO AI" TEST

For important concepts:

> Could I implement a simplified version without an AI assistant?

If no:

1. What concept am I missing?
2. Learn it.
3. Implement a toy version manually.
4. Then use AI to improve it.

Examples:

* simple vector search
* basic classifier
* retrieval pipeline
* agent loop
* retry mechanism
* cache
* API server
* database repository
* evaluation harness

---

# 21. THE "TEACH IT" TEST

After learning something:

Explain it without notes as if teaching a junior engineer.

You must explain:

1. What it is.
2. Why it exists.
3. How it works.
4. When to use it.
5. When NOT to use it.
6. Its failure modes.
7. Its alternatives.
8. Its tradeoffs.

If I cannot explain all eight:

> I don't own the concept yet.

---

# 22. DAILY QUESTIONS — MAX 5

Do NOT attempt to answer everything.

Every day select at most five:

### Q1 — Architecture

What important architectural decision did I encounter today?

### Q2 — Mechanism

What happened internally that I previously treated as magic?

### Q3 — Failure

What can break in today's work?

### Q4 — Tradeoff

What alternative could we have chosen?

### Q5 — Ownership

Could I explain or rebuild this without the AI assistant?

---

# 23. WEEKLY ENGINEERING REVIEW

At the end of the week:

### I can now explain:

* [ ]

### I implemented:

* [ ]

### I debugged:

* [ ]

### I measured:

* [ ]

### I broke intentionally:

* [ ]

### I discovered I was wrong about:

* [ ]

### I still don't understand:

* [ ]

### One architecture decision I can defend:

* [ ]

### One architecture decision I would change:

* [ ]

### One thing I can now build without AI:

* [ ]

---

# 24. THE GOLDEN RULE

Do not measure learning by:

* hours watched
* tutorials completed
* frameworks learned
* GitHub commits
* AI conversations

Measure it by:

> **What can I explain, build, debug, measure, and redesign that I could not do last month?**
