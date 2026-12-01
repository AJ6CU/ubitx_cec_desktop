"""
FIX (2026-12-01): the desktop's scale on Linux, for CustomTkinter.

    cd src && python3 ../tests/test_linux_scale.py
"""
import sys
sys.path.insert(0, ".")
import linux_scale

out = []
def case(name):
    def wrap(fn):
        try: fn(); out.append(f"PASS  {name}")
        except AssertionError as e: out.append(f"FAIL  {name}: {e}")
        except Exception as e: out.append(f"FAIL  {name}: {type(e).__name__}: {e}")
    return wrap

none = lambda: None
scale = linux_scale.display_scale

@case("Xft.dpi 159 (Ubuntu at 166 %) is 1.66")
def _():
    assert scale({}, lambda: 159.0) == 1.66, scale({}, lambda: 159.0)

@case("Xft.dpi 192 is 2, and 96 is 1")
def _():
    assert scale({}, lambda: 192.0) == 2.0 and scale({}, lambda: 96.0) == 1.0

@case("UBITX_SCALE wins over everything")
def _():
    assert scale({"UBITX_SCALE": "1.25", "GDK_SCALE": "2"}, lambda: 192.0) == 1.25

@case("GDK_SCALE when there is no Xft.dpi, with GDK_DPI_SCALE")
def _():
    assert scale({"GDK_SCALE": "2"}, none) == 2.0
    assert scale({"GDK_SCALE": "2", "GDK_DPI_SCALE": "0.75"}, none) == 1.5

@case("nothing known, or nonsense: 1")
def _():
    assert scale({}, none) == 1.0
    assert scale({"UBITX_SCALE": "big"}, none) == 1.0
    assert scale({"GDK_SCALE": "x"}, none) == 1.0

@case("kept between 1 and 4")
def _():
    assert scale({"UBITX_SCALE": "0.5"}, none) == 1.0
    assert scale({"UBITX_SCALE": "9"}, none) == 4.0

print("\n".join(out))
print(f"{sum(o.startswith('PASS') for o in out)} of {len(out)} passed")
