"""Nástroj `calculate` – bezpečný výpočet matematického výrazu.

Nepoužívá eval(): výraz se rozloží na syntaktický strom (modul ast)
a vyhodnotí se jen povolené prvky – čísla, operátory, závorky,
vybrané funkce a konstanty. Cokoli jiného skončí chybou.
"""

import ast
import math
import operator

from pydantic import BaseModel, ConfigDict, Field

from .base import Tool, ToolError

_BINARY_OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
}
_UNARY_OPS = {ast.UAdd: operator.pos, ast.USub: operator.neg}
_FUNCTIONS = {
    "sqrt": math.sqrt,
    "sin": math.sin,
    "cos": math.cos,
    "tan": math.tan,
    "log": math.log,  # log(x) = přirozený, log(x, základ)
    "log10": math.log10,
    "exp": math.exp,
    "abs": abs,
    "round": round,
    "floor": math.floor,
    "ceil": math.ceil,
}
_CONSTANTS = {"pi": math.pi, "e": math.e}
_MAX_EXPONENT = 1000  # ochrana proti výrazům typu 9**9**9, které by zamrazily program


class CalculateInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expression: str = Field(
        min_length=1,
        max_length=200,
        description="Matematický výraz, např. '(2 + 3) * sqrt(16)' nebo '15 / 100 * 2499'.",
    )


def _evaluate(node: ast.AST) -> float | int:
    match node:
        case ast.Constant(value=value) if isinstance(value, (int, float)) and not isinstance(
            value, bool
        ):
            return value
        case ast.Name(id=name) if name in _CONSTANTS:
            return _CONSTANTS[name]
        case ast.Name(id=name):
            raise ToolError(f"Neznámá proměnná '{name}'. Povolené konstanty: pi, e.")
        case ast.UnaryOp(op=op, operand=operand) if type(op) in _UNARY_OPS:
            return _UNARY_OPS[type(op)](_evaluate(operand))
        case ast.BinOp(left=left, op=op, right=right) if type(op) in _BINARY_OPS:
            left_value, right_value = _evaluate(left), _evaluate(right)
            if isinstance(op, ast.Pow) and abs(right_value) > _MAX_EXPONENT:
                raise ToolError(f"Exponent je příliš velký (max {_MAX_EXPONENT}).")
            return _BINARY_OPS[type(op)](left_value, right_value)
        case ast.Call(func=ast.Name(id=name), args=args, keywords=[]) if name in _FUNCTIONS:
            return _FUNCTIONS[name](*(_evaluate(arg) for arg in args))
        case ast.Call():
            raise ToolError(f"Nepovolená funkce. Povolené: {', '.join(sorted(_FUNCTIONS))}.")
        case _:
            raise ToolError(f"Nepodporovaná část výrazu: {type(node).__name__}.")


def calculate(args: CalculateInput) -> dict:
    expression = args.expression.replace("^", "**")  # uživatelé často píší mocninu jako ^
    try:
        tree = ast.parse(expression, mode="eval")
    except SyntaxError as exc:
        raise ToolError(f"Výraz '{args.expression}' není platný matematický zápis.") from exc

    try:
        result = _evaluate(tree.body)
    except ZeroDivisionError as exc:
        raise ToolError("Dělení nulou není definováno.") from exc
    except (ValueError, TypeError) as exc:
        # např. sqrt(-1) → math domain error, sqrt(1, 2) → špatný počet argumentů
        raise ToolError(f"Matematická chyba: {exc}.") from exc
    except OverflowError as exc:
        raise ToolError("Výsledek je příliš velký.") from exc

    if isinstance(result, float) and not math.isfinite(result):
        raise ToolError("Výsledek není konečné číslo.")
    if isinstance(result, float):
        result = round(result, 10)  # 374.84999999999997 → 374.85 (nepřesnost desetinných čísel)
        if result.is_integer() and abs(result) < 1e15:
            result = int(result)  # 4.0 → 4 (hezčí výstup)

    return {"expression": args.expression, "result": result}


TOOL = Tool(
    name="calculate",
    description=(
        "Přesně spočítá matematický výraz. Použij vždy, když odpověď vyžaduje výpočet, "
        "místo počítání z hlavy. Podporuje + - * / // % ** (nebo ^), závorky, "
        "funkce sqrt, sin, cos, tan (v radiánech), log, log10, exp, abs, round, floor, ceil "
        "a konstanty pi, e."
    ),
    input_model=CalculateInput,
    func=calculate,
)
