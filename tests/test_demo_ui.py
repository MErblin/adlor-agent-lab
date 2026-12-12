from pathlib import Path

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
