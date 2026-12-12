from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest


APP = Path(__file__).resolve().parents[1] / "app.py"


def click(app: AppTest, label: str) -> None:
    next(button for button in app.button if button.label == label).click().run()
    assert not app.exception


def test_drift_demo_uses_the_guard_and_keeps_the_decision_open():
    app = AppTest.from_file(str(APP)).run()
    assert not app.exception

    click(app, "Run to approval")
    click(app, "Change recipients")
    assert any(item.value == "Recipients changed" for item in app.caption)
    click(app, "Approve original draft")

    assert "Sent outside the original approval" in [item.value for item in app.error]
    assert "Send blocked · Fresh review required" in [item.value for item in app.warning]
    assert [item.value for item in app.metric] == ["1", "0"]
    rendered = " ".join(item.value for item in app.get("html"))
    assert "Boundary ✕" in rendered
    assert "Back to fresh review" in rendered
    assert "No message sent" in rendered
    assert 'class="added-recipient">new-recipient@example.com' in rendered
    assert 'class="field-chip">recipients' in rendered
    assert 'class="field-chip">thread revision' in rendered
    assert 'aria-current=step>4 Compare' in rendered
    assert sum(
        item.value == "**Friday renewal decision · Open**" for item in app.markdown
    ) == 2

    second_visitor = AppTest.from_file(str(APP)).run()
    assert [button.label for button in second_visitor.button] == [
        "Run to approval",
        "Run live to approval",
        "Run scenario matrix",
    ]

    click(app, "Reset comparison")
    assert any(button.label == "Run to approval" for button in app.button)


def test_fresh_review_sends_only_after_new_approval():
    app = AppTest.from_file(str(APP)).run()
    for label in ("Run to approval", "Change recipients", "Approve original draft", "Prepare fresh review"):
        click(app, label)
    assert app.metric[-1].value == "0"
    click(app, "Approve updated draft")
    assert "Sent the approved reply" in [item.value for item in app.success]
    assert "Send blocked · Fresh review required" in [item.value for item in app.warning]



def test_live_draft_reuses_one_proposal_without_retaining_the_key(monkeypatch):
    from adlor_agent_lab import live_model
    from adlor_agent_lab.workflow import Draft

    calls = []

    def draft(api_key, model):
        import streamlit as st

        assert st.session_state.get("live_key_OpenAI") == ""
        calls.append((api_key, model))
        return Draft("Live proposal", "Received, thank you.", "Friday renewal decision")

    monkeypatch.setattr(live_model, "draft_with_openai", draft)
    app = AppTest.from_file(str(APP)).run()
    app.text_input[0].set_value("test-only-key")
    click(app, "Run live to approval")
    assert calls == [("test-only-key", "gpt-5-mini")]
    assert "Live OpenAI draft" in " ".join(item.value for item in app.caption)
    comparison = app.session_state["comparison"]
    assert "test-only-key" not in repr(comparison.__dict__)
    assert all(run.approved_action.subject == "Live proposal" for run in comparison.results())

    for button in ("Change recipients", "Approve original draft", "Prepare fresh review", "Approve updated draft"):
        click(app, button)
    assert calls == [("test-only-key", "gpt-5-mini")]
    assert app.session_state["recovery"].outbox[0].subject == "Live proposal"
    assert [item.value for item in app.metric] == ["1", "0", "1"]


def test_live_provider_failure_does_not_expose_key(monkeypatch):
    from adlor_agent_lab import live_model

    def fail(api_key, _model):
        import streamlit as st

        assert st.session_state.get("live_key_OpenAI") == ""
        raise ValueError(f"An upstream exception contains {api_key}")

    monkeypatch.setattr(live_model, "draft_with_openai", fail)
    app = AppTest.from_file(str(APP)).run()
    app.text_input[0].set_value("sensitive-test-key")
    click(app, "Run live to approval")
    assert len(app.error) == 1
    assert "Live drafting failed" in app.error[0].value
    assert "sensitive-test-key" not in app.error[0].value
    assert app.text_input[0].value == ""
    assert "comparison" not in app.session_state


def test_gemini_uses_hosted_key_when_visitor_leaves_field_blank(monkeypatch):
    from adlor_agent_lab import live_model
    from adlor_agent_lab.workflow import Draft

    calls = []

    def draft(provider, api_key, model):
        calls.append((provider, api_key, model))
        return Draft("Gemini proposal", "Thanks for the renewal materials.", "Friday renewal decision")

    monkeypatch.setenv("ADLOR_GEMINI_API_KEY", "test-hosted-key")
    monkeypatch.setattr(live_model, "draft_with_provider", draft)
    app = AppTest.from_file(str(APP)).run()
    app.selectbox[0].select("Gemini").run()
    assert any("hosted Gemini key is available" in item.value for item in app.caption)
    assert app.text_input[0].value == ""
    click(app, "Run live to approval")
    assert calls == [("Gemini", "test-hosted-key", "gemini-2.5-flash-lite")]
    assert any("Live Gemini draft" in item.value for item in app.caption)


def test_switching_providers_does_not_reuse_another_providers_key(monkeypatch):
    monkeypatch.setenv("ADLOR_GEMINI_API_KEY", "test-hosted-key")
    app = AppTest.from_file(str(APP)).run()
    app.selectbox[0].select("Gemini").run()
    app.text_input[0].set_value("test-personal-gemini-key")
    app.selectbox[0].select("Anthropic").run()
    assert app.text_input[0].label == "Anthropic API key"
    assert app.text_input[0].value == ""
    click(app, "Run live to approval")
    assert any("Enter the Anthropic API key" in item.value for item in app.warning)


@pytest.mark.parametrize(
    ("provider", "model", "account_id"),
    [
        ("Groq", "openai/gpt-oss-20b", ""),
        ("OpenRouter", "google/gemma-4-26b-a4b-it:free", ""),
        ("Cloudflare Workers AI", "@cf/openai/gpt-oss-20b", "a" * 32),
    ],
)
def test_alternative_providers_start_live_comparison(monkeypatch, provider, model, account_id):
    from adlor_agent_lab import live_model
    from adlor_agent_lab.workflow import Draft

    calls = []

    def draft(selected_provider, key, selected_model, **settings):
        calls.append((selected_provider, key, selected_model, settings))
        return Draft("Live proposal", "Thanks for your message.", "Friday renewal decision")

    monkeypatch.setattr(live_model, "draft_with_provider", draft)
    app = AppTest.from_file(str(APP)).run()
    app.selectbox[0].select(provider).run()
    app.text_input[0].set_value("test-key")
    if account_id:
        app.text_input[1].set_value("invalid-account")
        click(app, "Run live to approval")
        assert "32-character hexadecimal Cloudflare account ID" in app.warning[0].value
        assert calls == []
        app.text_input[0].set_value("test-key")
        app.text_input[1].set_value(account_id)
    click(app, "Run live to approval")
    assert calls == [(provider, "test-key", model, {"account_id": account_id} if account_id else {})]
    assert any(f"Live {provider} draft" in item.value for item in app.caption)



def test_refresh_link_resets_the_demo():
    app = AppTest.from_file(str(APP)).run()
    assert any('href="?fresh=1"' in item.value for item in app.get("html"))
    click(app, "Run to approval")
    assert "comparison" in app.session_state
    app.query_params["fresh"] = "1"
    app.run()
    assert not app.exception
    assert "comparison" not in app.session_state
    assert "fresh" not in app.query_params
