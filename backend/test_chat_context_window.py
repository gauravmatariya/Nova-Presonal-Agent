import pytest
from modules.intelligence.chat_context import fit_context


def test_budget_keeps_latest_exchange_and_recall_without_orphaned_replies():
    old = {"role": "user", "content": "old" * 100}
    latest = [{"role": "user", "content": "नाम क्या है?"}, {"role": "assistant", "content": "Meera"}]
    prompt, history = fit_context("Instructions", "Coffee project", [old, *latest], "uski CSS?", 190, 8)
    assert history == latest + [{"role": "user", "content": "uski CSS?"}]
    assert "Coffee project" in prompt


def test_overflow_keeps_original_request_intact():
    with pytest.raises(OverflowError):
        fit_context("System", "", [], "नमस्ते" * 100, 100, 20)


def test_interrupted_request_cannot_be_replayed_as_an_instruction():
    prior = [{"role": "user", "content": "What is CSS?"},
             {"role": "assistant", "content": "A stylesheet language."}]
    interrupted = {"role": "user", "content": "Launch calculator"}
    _, messages = fit_context("System", "", [*prior, interrupted], "Explain more", 500, 40)
    assert messages == [*prior, {"role": "user", "content": "Explain more"}]


def test_oversized_latest_turn_does_not_substitute_an_older_project():
    history = [{"role": "user", "content": "Project A"},
               {"role": "assistant", "content": "A ready"},
               {"role": "user", "content": "Project B"},
               {"role": "assistant", "content": "B" * 500}]
    _, messages = fit_context("System", "", history, "Edit that project", 180, 40)
    assert messages == [{"role": "user", "content": "Edit that project"}]
