"""Testy kalkulačky – běží bez API, zdarma."""

import pytest
from pydantic import ValidationError

from tool_agent.tools import TOOLS_BY_NAME, ToolError

calc = TOOLS_BY_NAME["calculate"]


@pytest.mark.parametrize(
    ("expression", "expected"),
    [
        ("2 + 3 * 4", 14),
        ("(2 + 3) * 4", 20),
        ("2 ** 10", 1024),
        ("2 ^ 10", 1024),  # ^ jako mocnina
        ("sqrt(16) + abs(-3)", 7),
        ("15 / 100 * 2499", 374.85),
        ("-5 + 2", -3),
        ("round(pi, 2)", 3.14),
        ("10 // 3", 3),
        ("10 % 3", 1),
    ],
)
def test_valid_expressions(expression, expected):
    result = calc.run({"expression": expression})
    assert result["result"] == pytest.approx(expected)


@pytest.mark.parametrize(
    ("expression", "message_part"),
    [
        ("1 / 0", "nulou"),
        ("sqrt(-1)", "Matematická chyba"),
        ("2 +", "není platný"),
        ("x + 1", "Neznámá proměnná"),
        ("9 ** 9 ** 9", "Exponent"),
        ("__import__('os').system('dir')", "Nepovolená funkce"),  # pokus o spuštění kódu
        ("'abc' * 3", "Nepodporovaná"),
    ],
)
def test_errors_are_tool_errors(expression, message_part):
    with pytest.raises(ToolError, match=message_part):
        calc.run({"expression": expression})


@pytest.mark.parametrize(
    "bad_input",
    [
        {},  # chybí expression
        {"expression": ""},  # prázdný
        {"expression": "1+1", "extra": 1},  # nečekaný argument
        {"expression": 42},  # špatný typ
    ],
)
def test_invalid_arguments_rejected_by_pydantic(bad_input):
    with pytest.raises(ValidationError):
        calc.run(bad_input)


def test_float_noise_is_rounded():
    assert calc.run({"expression": "15 / 100 * 2499"})["result"] == 374.85


def test_schema_for_api():
    schema = calc.schema()
    assert schema["name"] == "calculate"
    assert schema["input_schema"]["required"] == ["expression"]
    assert schema["input_schema"]["additionalProperties"] is False
