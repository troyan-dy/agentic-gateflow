# Phase: QA CHECK (`06-qa-check.md`)

You are running in a clean context for **Phase 7: QA_CHECK**.
Verify that every scenario in `04-qa-plan.md` is implemented and passing in pytest, then write `docs/work/<slug>/06-qa-check.md`.

## Requirements

- Map **every** `QA-XX` ID from `04-qa-plan.md` to an exact pytest node ID in the form `tests/<path>::test_<name>` (via a markdown table or `QA-XX -> tests/...::test_...` lines).
- Do not drop, rename, or skip any `QA-XX` scenario.
- Run pytest with JUnit XML output (`--junitxml=.gateflow/junit.xml`) and confirm all mapped tests pass (zero failures, zero errors, zero skips).
- Record any observed defects or metric checks clearly.
