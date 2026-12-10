# July AI WI27 Engineering Intern Take Home Assessment

## Context
While July AI is building for personalization and capturing judgement, a major factor within the product design vertical is ensuring we're contributing to the production of high quality design. A designer shares a screen, requesting a rebuild, and our critique engine intervenes before the host (Claude Code, Codex, Cursor) can return an output. The critique informs the user/host what to fix, in priority order, naming each part by what's written on it.

When we change the critique or rebuilds prompt, model, or deterministic code, the output changes. Every run also differs a little from the last, even with nothing changed. So the question we ask every week is hard to answer well: **is the new version actually better, or does it just look different?** In other words, we need to evaluate the result of the changes made, and check for regressions. This take-home is a small version of that problem.

## What you get
```
takehome/
  screens/        20 screens (PNG), each with the HTML it was rendered from
  prompts/        prompt_a.md (current) and prompt_b.md (proposed)
  runs/           each prompt's critique of every screen, 5 runs each
                  runs/a/run_1/s01.json ... runs/b/run_5/s20.json
  labels/
    planted.json           the known problems on each screen: what, where (bbox), how serious
    known_rejections.json  findings our designer has told us are wrong, in their words
    reviewed_a_run1.jsonl  the designer's verdict on every finding from prompt A, run 1
  notes/
    teammate_comparison.md a teammate's first look at A vs B
```

Each finding in a run looks like this:
```json
{
  "finding_id": "b3-s07-4",
  "priority": "P0 | P1 | hygiene",
  "element": "the \"Start free trial\" button",
  "bbox": [x, y, w, h],
  "category": "contrast | hierarchy | spacing | alignment | consistency | clarity | sizing | other",
  "problem": "...",
  "fix": "...",
  "why": "..."
}
```

`bbox` can be null, and `category` is the critic's own label, so it isn't always consistent.

All of the data is synthetic. We built the screens and planted the problems ourselves.

## The task
**Should we replace prompt A with prompt B?** Build the tool that answers this, then answer it.

1. **Build an evaluation** that takes two sets of runs plus the labels and reports how they compare. It should still be useful when we swap in prompt C next week.
2. **Answer the question** in a short report (`REPORT.md`, about one page):
   - your recommendation;
   - the evidence for it;
   - how confident you are and why;
   - where each prompt is worse than the other.
3. **Write a README:**
   - how to run your tool;
   - the decisions you made and the ones you rejected;
   - what you'd do with another week.

## Ground rules
- **Timebox: 4–6 hours.** Stop at 6 even if you're not done, and write down where you stopped. A clear, partial answer beats a sprawling one.
- **Use any tools you like, AI coding assistants included.** That's how we work. If you used one, we'd like a sentence or two on how you used it, where it helped, and where you had to correct it. A session transcript is optional but preferred.
- **Python is preferred**, but any language is fine if we can run it with one command.
- **Include at least one test**, on the part you'd least want to get wrong.
- **No live model calls are required.** If you want to rerun the prompts yourself, that's optional and not needed for a strong submission.

## What we look at
- Can we trust your answer, and do you tell us honestly how much?
- How you handled messy data.
- Whether a teammate could run your tool, read it, and extend it.
- Your judgment more than the volume of your code.
