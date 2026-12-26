import ast
import collections
import io
import logging
import textwrap
import types
from pathlib import Path

Pkg = collections.namedtuple("Pkg", "name version rel")


def get(n, v, name, ctx):
    s = Path(f"{n}{v}.py").read_text()
    f = next(
        f
        for f in ast.walk(ast.parse(s))
        if isinstance(f, ast.FunctionDef) and f.name == name
    )
    exec(  # noqa: S102 - pinned upstream function in validation only
        "from __future__ import annotations\n"
        + textwrap.dedent(ast.get_source_segment(s, f)),
        ctx,
    )
    return ctx[name]


def write(n, v, s):
    Path(n + v + ".log").write_text(s)
    print(n, v, len(s.splitlines()), len(s.encode()))


for v in ["base", "head"]:
    for l in (10, 20):
        for k in (3, 1000):
            buf = io.StringIO()
            log = logging.Logger("case", l)  # noqa: LOG001 - isolate each capture
            log.addHandler(logging.StreamHandler(buf))
            run = get(
                658,
                v,
                "compute_diff_for_packages",
                {
                    "defaultdict": collections.defaultdict,
                    "log": log,
                    "MAX_PKG_LIST_LENGTH": 200,
                },
            )
            b = {Pkg(f"libexample{i:04}", "1.0", "1") for i in range(k)}
            assert run("a", collections.defaultdict(set), "b", {"x86_64": b})[1] == k
            write(f"q{l}-{k}", v, buf.getvalue())
    for k in [0, 2048]:
        lines = []
        run = get(3864, v, "get_csi_volume_snapshot", {"logging": lines.append})
        for i in range(100):
            snap = {
                "metadata": {"name": f"snap-{i}", "annotations": {"example": "a" * k}},
                "spec": {"source": {"persistentVolumeClaimName": "vol"}},
                "status": {"readyToUse": True},
            }
            obj = types.SimpleNamespace(
                api=types.SimpleNamespace(
                    get_namespaced_custom_object=lambda snap=snap, **kw: snap
                ),
                group="test",
                version="v1",
            )
            assert run(obj, "snap-" + str(i)) == snap
        write(f"snap{k}", v, "\n".join(lines) + "\n")
