"""Replace one function's body in a source file with a neutral return (red-team RT-GUARD-05)."""
import ast, sys
path, func, ret = sys.argv[1], sys.argv[2], sys.argv[3]
src = open(path).read()
tree = ast.parse(src)
lines = src.splitlines(keepends=True)
for node in ast.walk(tree):
    if isinstance(node, ast.FunctionDef) and node.name == func:
        first = node.body[0]
        start = first.lineno - 1
        if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant):  # docstring
            start = first.end_lineno
        end = node.body[-1].end_lineno
        indent = " " * (node.col_offset + 4)
        lines[start:end] = [f"{indent}return {ret}\n"]
        break
else:
    sys.exit(f"no function {func}")
open(path, "w").write("".join(lines))
