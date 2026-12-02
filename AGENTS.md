# Terraproof — Agent Guidelines

These guidelines apply to AI coding agents modifying or extending the Terraproof repository.

---

## Core Rules

1. **Smallest Correct Change**: Always prefer the most focused, minimal change that achieves the goal.
2. **Inspect First**: Inspect existing work and understand the context before modifying or adding files.
3. **No Unnecessary Abstractions**: Do not introduce abstractions, wrappers, or speculative patterns without a concrete, current requirement.
4. **Preserve Working Components**: Do not rewrite or refactor working code or content unnecessarily.
5. **Keep Skills Focused**: Each skill must address a single domain or task cleanly.
6. **Avoid Rule Duplication**: Do not duplicate universal rules across individual skills; place universal principles in `instructions/`.
7. **Preserve Repository Structure**: Do not silently reorganize, add unplanned top-level directories, or alter the repository structure without explicit instruction.
8. **Verify Before Completion**: Verify all changes, file paths, and syntax before declaring work complete.
9. **No False Claims**: Never claim tests or verification passed unless they were genuinely executed and verified.
10. **Preserve Attribution & Licensing**: Always maintain upstream licensing information, references, and attribution for any adapted material in `sources/SOURCES.md`.

---

## Smart Router Guidelines

11. **Test-Backed Routing Rules**: Never add a routing rule or trigger without a corresponding test scenario in `tests/router/scenarios.json`.
12. **Register Only Real Skills**: Never register nonexistent skills or placeholders as production-ready in `routing/registry.json`.
13. **Precise Triggers Over Broad Keywords**: Prefer specific technology and capability triggers over generic terms that cause over-selection.
14. **Avoid Domain Over-Selection**: Do not route every domain task to every domain skill; select only the minimal, highest-confidence tools.
15. **Concrete Reasons for Dependencies**: Hard dependencies (`requires`) and recommendations (`recommended`) must have explicit, documented rationales.
16. **Deterministic Execution**: The router must produce the identical skill composition and ordering for identical inputs across all runs.
17. **Regression Testing for Routing**: Any modification to scoring, classification, or registry metadata must pass the entire `npm run test:router` suite with 100% scenario accuracy.

---

## Choosing and Measuring Work

These rules decide what gets built. They keep measurement honest and point it at problems people actually have.

18. **Documented Problem First**: Build a check or rule only for a problem with evidence that real people hit it. Evidence means an open issue in a library or catalogue, a mailing-list or forum report, or an error found in more than one real project in a measured corpus. Record the evidence in the plan before any code.
19. **Use Written Before Building**: The plan states who has the problem, the one command or call they will run, and the one answer they will get back. If the answer cannot be stated in a sentence, the scope is too broad.
20. **Smallest Thing That Solves It**: Build the narrowest check that answers that question. Do not widen it to neighbouring patterns until a measurement shows they matter.
21. **One Registered Measurement, Then Ship Its Truth**: Measure once, on real material nobody tuned against, with bars registered before collection. If a bar is missed, ship with a narrower scope and its measured limits written down; do not start open-ended fix-and-remeasure rounds. A further round needs a new documented problem, not the same one.
22. **Every Phase Ends in Something Usable**: Each phase ends with something a user can act on: a release, a documentation page with the measured table, or a ready-to-post answer to the issue that motivated it. A plan record alone does not complete a phase.
