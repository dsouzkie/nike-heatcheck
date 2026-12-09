# HeatCheck — Agent Operating Contract

You are building HeatCheck, a portfolio project for a software engineer targeting Nike's India Technology Centre (Bengaluru). Follow these rules for the whole build.

1. **Work one phase at a time.** Before each phase, produce a short implementation plan artifact. After each phase, run the phase's acceptance checks and stop for human review.
2. **Tests first.** Write failing tests, then code. No phase is done until CI is green.
3. **Never fabricate results.** Every metric, latency figure, and chart in docs must come from a real run. If a number is not yet measured, write `TBD (measure in Phase N)`. The model may not beat the baseline; report that honestly.
4. **Record decisions.** Every non-trivial choice gets an ADR in `docs/adr/`.
5. **Small commits**, conventional commit messages, one concern per PR-sized change. Work on branches, merge through CI.
6. **No secrets, no raw data in git.** Data is fetched by script and tracked with DVC pointers. API keys come from environment variables; ship `.env.example` only.
7. **No Nike trademarks.** Do not use the Swoosh, Nike logos, or Nike images. The UI is "inspired by" Nike's visual language. Include the footer: "HeatCheck is an independent portfolio project, not affiliated with Nike, Inc. Built on public H&M data for non-commercial, academic use."
8. **Explainability for the human.** Keep modules small and well named, and write a `docs/walkthrough/phase-N.md` per phase explaining what was built and why, in plain language. The owner must be able to explain every line in an interview.
9. **Prefer boring, widely used technology.** If you want to add a dependency not listed in the spec, write an ADR first.
