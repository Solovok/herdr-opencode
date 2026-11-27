"""Tests for pure wizard helpers (model labels and budget prompts)."""

from gateway.handlers.wizard import (
    _budget_amount_prompt,
    _budget_summary,
    _budget_unit,
    _model_label,
)


def test_model_label_includes_context_and_list_price():
    label = _model_label(
        {
            "name": "Test Model",
            "limit": {"context": 1_048_576, "output": 65_536},
            "cost": [{"input": 1.0, "output": 2.0}],
        }
    )
    assert "Test Model" in label
    assert "1.0M" in label
    assert "66K" in label
    assert "~$0.300/100K" in label
    assert len(label) <= 60


def test_model_label_handles_missing_limits_and_cost():
    label = _model_label({"id": "free-model"})
    assert "free-model" in label
    assert "?" in label


def test_budget_units_and_summary():
    data = {
        "scope": "provider",
        "entity_id": "opencode-go",
        "resource_type": "tokens",
        "amount": 1_000_000,
        "period": "month",
    }
    assert _budget_unit(data) == "токенов"
    assert "opencode-go" in _budget_summary(data)
    assert "tokens" in _budget_summary(data)
    assert "токенов" in _budget_amount_prompt(data)
    assert "Введите лимит" in _budget_amount_prompt(data)
