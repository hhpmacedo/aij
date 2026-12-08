"""A calculator for stored calculations (technical-discovery §4.4: "each stored calculation is re-run from its inputs").

Expressions are arithmetic over named inputs, evaluated in Decimal: + - * / ** (whole exponents up to 12),
parentheses, unary minus, and round, abs, min, max. Nothing else parses, so an expression from a model can be
evaluated safely and re-run identically later.
"""

import ast
from decimal import ROUND_HALF_UP, Decimal, DivisionByZero, InvalidOperation, localcontext

_FUNCS = {"abs", "min", "max", "round"}
_OPS = {ast.Add: lambda a, b: a + b, ast.Sub: lambda a, b: a - b, ast.Mult: lambda a, b: a * b, ast.Div: lambda a, b: a / b}


class CalcError(ValueError):
    pass


def evaluate(expression: str, inputs: dict[str, Decimal]) -> Decimal:
    try:
        tree = ast.parse(expression, mode="eval")
    except SyntaxError as exc:
        raise CalcError(f"not an expression: {expression!r}") from exc
    with localcontext() as ctx:
        ctx.prec = 34
        try:
            return _eval(tree.body, inputs)
        except (DivisionByZero, InvalidOperation, ZeroDivisionError) as exc:
            raise CalcError(f"{expression!r}: {type(exc).__name__}") from exc


def _eval(node: ast.AST, inputs: dict[str, Decimal]) -> Decimal:
    if isinstance(node, ast.Constant) and type(node.value) in (int, float):
        return Decimal(str(node.value))
    if isinstance(node, ast.Name):
        if node.id not in inputs:
            raise CalcError(f"unknown input {node.id!r}")
        return inputs[node.id]
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
        v = _eval(node.operand, inputs)
        return -v if isinstance(node.op, ast.USub) else v
    if isinstance(node, ast.BinOp):
        left, right = _eval(node.left, inputs), _eval(node.right, inputs)
        if isinstance(node.op, ast.Pow):
            if right != right.to_integral_value() or abs(right) > 12:
                raise CalcError("exponents must be whole numbers up to 12")
            return left ** int(right)
        op = _OPS.get(type(node.op))
        if op is None:
            raise CalcError(f"operator {type(node.op).__name__} not allowed")
        if isinstance(node.op, ast.Div) and right == 0:
            raise CalcError("division by zero")
        return op(left, right)
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in _FUNCS and not node.keywords:
        args = [_eval(a, inputs) for a in node.args]
        name = node.func.id
        if name == "round":
            if len(args) not in (1, 2):
                raise CalcError("round takes a value and optional places")
            places = int(args[1]) if len(args) == 2 else 0
            return args[0].quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP)
        if name == "abs" and len(args) == 1:
            return abs(args[0])
        if name in ("min", "max") and args:
            return (min if name == "min" else max)(args)
        raise CalcError(f"bad arguments to {name}")
    raise CalcError(f"{type(node).__name__} not allowed in a calculation")


def rounded(value: Decimal, decimals: int) -> Decimal:
    return value.quantize(Decimal(1).scaleb(-decimals), rounding=ROUND_HALF_UP)


def names(expression: str) -> set[str]:
    """Input names an expression uses (function names excluded)."""
    try:
        tree = ast.parse(expression, mode="eval")
    except SyntaxError as exc:
        raise CalcError(f"not an expression: {expression!r}") from exc
    funcs = {id(n.func) for n in ast.walk(tree) if isinstance(n, ast.Call)}
    return {n.id for n in ast.walk(tree) if isinstance(n, ast.Name) and id(n) not in funcs}
