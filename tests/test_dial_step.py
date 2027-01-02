"""
The RX/TX panels' note says the app's dial step as "dial step 1 MHz", not
"step 1000 kHz" (app 0057).

    cd src; python3 ../tests/test_dial_step.py .
"""
import ast, os, sys, textwrap, types
folder = sys.argv[1] if len(sys.argv) > 1 else "."
src = open(os.path.join(folder, "ubitx_cec_desktop.py")).read()
node = next(n for n in ast.walk(ast.parse(src)) if isinstance(n, ast.FunctionDef)
            and n.name == "_readable_step")
ns = {}
exec(textwrap.dedent(ast.get_source_segment(src, node)), ns)
out = []
def case(name):
    def wrap(f):
        try: f(); out.append(f"PASS  {name}")
        except AssertionError as e: out.append(f"FAIL  {name}: {e}")
    return wrap

def text(hz):
    panel = types.SimpleNamespace(display=types.SimpleNamespace(step=lambda: hz))
    return ns["_readable_step"](panel)

@case("10 Hz to 1 MHz, each in its own unit")
def _():
    got = [text(h) for h in (10, 100, 1000, 10000, 100000, 1000000)]
    assert got == ["10 Hz", "100 Hz", "1 kHz", "10 kHz", "100 kHz", "1 MHz"], got

@case("the note says dial step, not step")
def _():
    assert 'f"dial step {self._readable_step()}"' in src
    assert 'f"step {self._readable_step()}"' not in src

print("\n".join(out)); print(f"{sum(o.startswith('PASS') for o in out)} of {len(out)} passed")
