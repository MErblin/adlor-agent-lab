# Development workflow

Workstreams own the guard and simulator, LangGraph workflow, harness and tests,
and Streamlit UI. Coordinate changes to shared interfaces in the integration PR.
Run focused checks before opening ready-for-review PRs. Run the full suite before
integration. Keep the public demo credential-free.

Changes to outbound behavior should carry a regression test at the simulator
boundary. Changes to review transitions should also exercise LangGraph resume
or the Streamlit controls. Run the full deterministic scenario matrix before
merging. Use the optional model path separately to evaluate drafting behavior.
