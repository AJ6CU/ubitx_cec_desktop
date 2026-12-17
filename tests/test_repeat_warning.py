"""
The "rig keeps sending" warning counts only reports the rig sends on its
own -- not the replies to reading or writing the memory slots ("sh", "vn").
Mark, 2026-12-16: opening Channels warned about "sh".

    cd src; python3 ../tests/test_repeat_warning.py .
"""
import sys, ast, textwrap
from types import SimpleNamespace
sys.path.insert(0, '.')

out = []
def case(name):
    def wrap(fn):
        try: fn(); out.append(f"PASS  {name}")
        except AssertionError as e: out.append(f"FAIL  {name}: {e}")
        except Exception as e: out.append(f"FAIL  {name}: {type(e).__name__}: {e}")
    return wrap

src = open("ubitx_link.py").read()
tree = ast.parse(src)
fn = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "_note_repeat")
consts = {}
for n in tree.body:
    if isinstance(n, ast.Assign) and getattr(n.targets[0], "id", "").startswith("READER_REPEAT"):
        consts[n.targets[0].id] = eval(compile(ast.Expression(n.value), "c", "eval"))
warned = []
clock = [0.0]
ns = dict(consts, timer=lambda: clock[0],
          console=SimpleNamespace(warn=warned.append))
exec(textwrap.dedent(ast.get_source_segment(src, fn)), ns)
note = ns["_note_repeat"]

def reader():
    warned.clear(); clock[0] = 0.0
    return SimpleNamespace(_repeat_said=False, _repeats={})

@case("twenty memory replies in five seconds: no warning")
def _():
    r = reader()
    for i in range(40):
        clock[0] = i * 0.2; note(r, "sh"); note(r, "vn")
    assert not warned, warned

@case("twenty of a report the rig wasn't asked for: warned, once")
def _():
    r = reader()
    for i in range(40):
        clock[0] = i * 0.2; note(r, "vo")
    assert len(warned) == 1 and '"vo"' in warned[0], warned

print("\n".join(out)); print(f"{sum(o.startswith('PASS') for o in out)} of {len(out)} passed")
