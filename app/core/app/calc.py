"""
The Tools page's sums (no Qt) — a calculator and the practical calculators.
Works without the AI (roadmap item 2, owner 2026-12-04: "just having a normal
calculator as well because that would be handy").

    evaluate("2 × (3 + 4)²")              → 98
    evaluate("sin 30")                    → 0.5   (degrees; degrees=False for radians)
    fmt(1/3)                              → "0.3333333333"

The parser is its own (tokens → recursive descent) — never Python's eval, so a
typed sum can only ever be a sum.

Grammar, loosest first:
    expr    := term (("+" | "-") term)*
    term    := unary (("*" | "/") unary)*                     implied × between "2(" ")(" "2π"
    unary   := ("-" | "+") unary | power                     -2^2 = -4, as on paper
    power   := postfix ("^" unary)?                          right to left: 2^3^2 = 512
    postfix := atom ("%" | "!")*                              50% = 0.5, 5! = 120
    atom    := number | name | name atom | "(" expr ")" | "√" atom
"""

import math
import re
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional, Tuple


class CalcError(ValueError):
    """A sum that can't be worked out — the message says why in plain words."""


CONSTANTS = {"pi": math.pi, "π": math.pi, "e": math.e}
_TOKEN = re.compile(r"\s*(?:(\d+(?:[.,]\d*)?(?:[eE][+-]?\d+)?|\.\d+)|([A-Za-zπ]+)|(\*\*|[-+*/^%()!√×÷−,]))")


def _functions(degrees: bool) -> Dict[str, Callable[[float], float]]:
    to = math.radians if degrees else (lambda x: x)
    back = math.degrees if degrees else (lambda x: x)

    def tan(x):
        if degrees and abs(math.fmod(x, 180)) == 90:
            raise CalcError("tan of 90° has no value")
        return math.tan(to(x))
    return {
        "sin": lambda x: _tidy(math.sin(to(x))), "cos": lambda x: _tidy(math.cos(to(x))), "tan": tan,
        "asin": lambda x: back(math.asin(x)), "acos": lambda x: back(math.acos(x)),
        "atan": lambda x: back(math.atan(x)),
        "sqrt": math.sqrt, "log": math.log10, "ln": math.log, "abs": abs,
        "exp": math.exp, "round": round,
    }


def _tidy(x: float) -> float:
    """sin 180 is 1.2e-16 in floating point; it's 0."""
    return 0.0 if abs(x) < 1e-12 else x


_SUPERSCRIPT = str.maketrans({"²": "^2", "³": "^3"})


def tokens(text: str) -> List[Tuple[str, object]]:
    out = []
    pos = 0
    text = (text or "").strip().translate(_SUPERSCRIPT)
    while pos < len(text):
        m = _TOKEN.match(text, pos)
        if not m or m.end() == pos:
            raise CalcError(f"don't understand '{text[pos:].strip()[:12]}'")
        num, name, op = m.groups()
        if num is not None:
            out.append(("num", float(num.replace(",", "."))))
        elif name is not None:
            out.append(("name", name.lower() if name != "π" else "π"))
        else:
            op = {"×": "*", "÷": "/", "−": "-", "**": "^"}.get(op, op)
            out.append(("op", op))
        pos = m.end()
    return out


class _Parser:
    def __init__(self, toks, degrees: bool, ans: float):
        self.t, self.i = toks, 0
        self.funcs = _functions(degrees)
        self.ans = ans

    def peek(self):
        return self.t[self.i] if self.i < len(self.t) else ("end", None)

    def take(self):
        tok = self.peek()
        self.i += 1
        return tok

    def expr(self):
        v = self.term()
        while self.peek() in (("op", "+"), ("op", "-")):
            v = v + self.term() if self.take()[1] == "+" else v - self.term()
        return v

    def _starts_atom(self, tok) -> bool:
        return tok[0] in ("num", "name") or tok in (("op", "("), ("op", "√"))

    def term(self):
        v = self.unary()
        while True:
            tok = self.peek()
            if tok in (("op", "*"), ("op", "/")):
                self.take()
                rhs = self.unary()
                if tok[1] == "/":
                    if rhs == 0:
                        raise CalcError("can't divide by 0")
                    v = v / rhs
                else:
                    v = v * rhs
            elif self._starts_atom(tok):        # 2(3+4), 2π, (1+2)(3+4)
                v = v * self.power()
            else:
                return v

    def power(self):
        base = self.postfix()
        if self.peek() == ("op", "^"):
            self.take()
            exp = self.unary()                 # 2^-1, and 2^3^2 = 2^(3^2)
            try:
                result = base ** exp
            except (OverflowError, ZeroDivisionError):
                raise CalcError("too big a number" if base else "can't raise 0 to a negative power")
            if isinstance(result, complex):
                raise CalcError("no real answer (a negative number to a fractional power)")
            return result
        return base

    def unary(self):
        """Minus binds looser than powers: -2^2 = -(2^2) = -4, as on paper."""
        if self.peek() == ("op", "-"):
            self.take()
            return -self.unary()
        if self.peek() == ("op", "+"):
            self.take()
            return self.unary()
        return self.power()

    def postfix(self):
        v = self.atom()
        while self.peek() in (("op", "%"), ("op", "!")):
            if self.take()[1] == "%":
                v = v / 100
            else:
                if v < 0 or v != int(v) or v > 170:
                    raise CalcError("! only works on whole numbers from 0 to 170")
                v = float(math.factorial(int(v)))
        return v

    def atom(self):
        kind, val = self.take()
        if kind == "num":
            return val
        if (kind, val) == ("op", "("):
            v = self.expr()
            if self.take() != ("op", ")"):
                raise CalcError("a bracket isn't closed")
            return v
        if (kind, val) == ("op", "√"):
            x = self.power_operand()
            if x < 0:
                raise CalcError("no square root of a negative number")
            return math.sqrt(x)
        if kind == "name":
            if val in CONSTANTS:
                return CONSTANTS[val]
            if val == "ans":
                return self.ans
            if val in self.funcs:
                x = self.power_operand()
                try:
                    return float(self.funcs[val](x))
                except CalcError:
                    raise
                except (ValueError, OverflowError):
                    raise CalcError(f"{val} of {fmt(x)} has no value")
            raise CalcError(f"don't know '{val}'")
        if kind == "end":
            raise CalcError("the sum isn't finished")
        raise CalcError(f"didn't expect '{val}'")

    def power_operand(self):
        """What a function or √ applies to: sin 30, sin(30), √9, √(2+7), sin -30,
        sin 30^2 = sin(900) — a number with its sign and power, nothing looser."""
        return self.unary()


def evaluate(text: str, degrees: bool = True, ans: float = 0.0) -> float:
    toks = tokens(text)
    if not toks:
        raise CalcError("nothing to work out")
    p = _Parser(toks, degrees, ans)
    v = p.expr()
    if p.peek()[0] != "end":
        tok = p.peek()
        raise CalcError("a bracket closes that was never opened" if tok == ("op", ")")
                        else f"didn't expect '{tok[1]}'")
    if isinstance(v, complex) or math.isnan(v):
        raise CalcError("no real answer")
    if math.isinf(v):
        raise CalcError("too big a number")
    return v


def fmt(x: float, places: int = 10) -> str:
    """12 → "12", 0.1+0.2 → "0.3", 1/3 → "0.3333333333", 1e20 → "1e+20", thousands with commas."""
    if x == int(x) and abs(x) < 1e15:
        return f"{int(x):,}"
    if abs(x) >= 1e15 or (x != 0 and abs(x) < 1e-9):
        return f"{x:.6g}"
    s = f"{x:,.{places}f}".rstrip("0").rstrip(".")
    return s


@dataclass
class Calculator:
    """The calculator's state: memory, the last answer, the history of sums."""
    memory: float = 0.0
    ans: float = 0.0
    degrees: bool = True
    history: List[Tuple[str, str]] = field(default_factory=list)      # (sum, answer), newest last

    def run(self, text: str) -> str:
        v = evaluate(text, self.degrees, self.ans)
        self.ans = v
        self.history.append((text.strip(), fmt(v)))
        del self.history[:-200]
        return fmt(v)

    def mem(self, key: str, shown: float = None):
        """M+ M− MR MC."""
        if key == "M+":
            self.memory += shown or 0.0
        elif key == "M-":
            self.memory -= shown or 0.0
        elif key == "MC":
            self.memory = 0.0
        return self.memory


# ── Practical calculators ───────────────────────────────────────────────────
# Each returns (answer, how it's worked out) — the page shows both. They're
# estimates and say so; figures come from the library's own guides where it
# has them (water: 2 drops of bleach a litre, boil 1 minute, 3 above 2,000 m).

def water_per_day(temp_c: float, effort: str = "light") -> Tuple[float, str]:
    """Litres a person needs a day: ~3 at rest in mild weather, more in heat
    and hard work (field guidance: up to 1 litre an hour working in heat)."""
    base = 3.0
    heat = max(0.0, (temp_c - 20) / 5) * 0.5               # +0.5 L for every 5 °C over 20
    factor = {"rest": 0.8, "light": 1.0, "moderate": 1.5, "hard": 2.0}.get(effort, 1.0)
    litres = round((base + heat) * factor, 1)
    if temp_c < 0:
        litres = round(litres + 0.5, 1)                      # cold, dry air: more lost breathing
    return litres, (f"3 L a day at rest in mild weather, +0.5 L for every 5 °C over 20 °C, "
                    f"× {factor} for {effort} work" + (", +0.5 L in freezing air" if temp_c < 0 else "")
                    + ". An estimate: drink before you're thirsty; dark urine means drink more.")


def water_days(litres: float, people: int, temp_c: float, effort: str = "light") -> Tuple[float, str]:
    need, _ = water_per_day(temp_c, effort)
    if people <= 0:
        raise CalcError("how many people?")
    days = litres / (need * people)
    return round(days, 1), f"{fmt(litres)} L ÷ ({fmt(need)} L a day × {people} people)."


def bleach_drops(litres: float, cloudy: bool = False) -> Tuple[int, str]:
    """Plain unscented household bleach (5–6 %): 2 drops a litre, 4 if cloudy (the library's water guide)."""
    per = 4 if cloudy else 2
    drops = int(math.ceil(litres * per))
    wait = 60 if cloudy else 30
    return drops, (f"{per} drops a litre of plain unscented bleach (5–6 %), stirred; wait {wait} minutes. "
                   "It should smell faintly of chlorine — if not, the same again and 15 minutes more.")


def boil_minutes(altitude_m: float) -> Tuple[int, str]:
    minutes = 3 if altitude_m > 2000 else 1
    return minutes, ("A rolling boil for 1 minute; 3 minutes above 2,000 m, where water boils cooler "
                     f"(about {100 - altitude_m / 300:.0f} °C here).")


def food_kcal(weight_kg: float, activity: str = "moderate", cold: bool = False) -> Tuple[int, str]:
    """Calories a day: ~22 kcal per kg at rest, × how hard you work, +15 % in the cold."""
    if weight_kg <= 0:
        raise CalcError("weight in kg?")
    factor = {"rest": 1.3, "light": 1.5, "moderate": 1.75, "hard": 2.1}.get(activity, 1.75)
    kcal = weight_kg * 22 * factor * (1.15 if cold else 1.0)
    return int(round(kcal, -1)), (f"{fmt(weight_kg)} kg × 22 kcal (the body at rest) × {factor} for "
                                  f"{activity} work" + (" × 1.15 in the cold" if cold else "")
                                  + ". An estimate — losing weight fast means eat more.")


def clear_sky_sun_hours(lat: float, month: int) -> float:
    """
    "Peak sun hours" (kWh a square metre a day) on flat ground, worked out from
    the sun's path on the 15th of the month — the clear-sky light on flat
    ground, direct and from the sky (Haurwitz's model) — then × 0.55 for typical
    cloud. A rough figure: checked against Dublin's measured ~0.6 in December
    and ~5 in June.
    """
    from datetime import datetime, timedelta, timezone
    from core.app import sky
    day = datetime(2026, month, 15, tzinfo=timezone.utc)
    total = 0.0
    for minutes in range(0, 24 * 60, 10):
        s = sky.sun_position(day + timedelta(minutes=minutes), lat, 0.0)
        if s.elevation <= 0:
            continue
        cos_z = math.sin(math.radians(s.elevation))
        total += 1.098 * cos_z * math.exp(-0.057 / cos_z) * (10 / 60)      # kW/m² on flat ground
    return round(total * 0.55, 1)


def solar(wh_per_day: float, lat: float, month: int, volts: float = 12.0, days_stored: float = 1.0,
          lithium: bool = False) -> Tuple[Dict[str, float], str]:
    """Panel watts and battery size for a day's use, at a place and month."""
    if wh_per_day <= 0:
        raise CalcError("how many watt-hours a day?")
    sun = clear_sky_sun_hours(lat, month)
    if sun < 0.3:
        raise CalcError("hardly any sun there that month — panels won't keep up")
    panel = wh_per_day / (sun * 0.75)                        # wiring, heat, dirt, controller ≈ 25 % lost
    depth = 0.8 if lithium else 0.5                          # lead-acid lasts longer used to half
    battery_wh = wh_per_day * days_stored / depth
    return ({"sun_hours": sun, "panel_w": round(panel), "battery_wh": round(battery_wh),
             "battery_ah": round(battery_wh / volts)},
            f"About {sun} sun-hours a day there that month (clear-sky × typical cloud). Panel = "
            f"{fmt(wh_per_day)} Wh ÷ ({sun} h × 0.75 for losses). Battery = {fmt(wh_per_day)} Wh × "
            f"{fmt(days_stored)} day(s) ÷ {depth} usable ({'lithium' if lithium else 'lead-acid'}).")


UNITS = {
    "length": {"mm": 0.001, "cm": 0.01, "m": 1.0, "km": 1000.0, "in": 0.0254, "ft": 0.3048, "yd": 0.9144,
               "mile": 1609.344, "nautical mile": 1852.0},
    "weight": {"g": 0.001, "kg": 1.0, "tonne": 1000.0, "oz": 0.028349523125, "lb": 0.45359237,
               "stone": 6.35029318},
    "volume": {"ml": 0.001, "l": 1.0, "m³": 1000.0, "tsp": 0.00492892, "tbsp": 0.0147868, "cup": 0.2365882,
               "fl oz": 0.0295735, "pint (UK)": 0.56826125, "pint (US)": 0.473176, "gallon (UK)": 4.54609,
               "gallon (US)": 3.785411784},
    "area": {"m²": 1.0, "hectare": 10000.0, "km²": 1e6, "acre": 4046.8564224, "ft²": 0.09290304},
    "speed": {"km/h": 1 / 3.6, "m/s": 1.0, "mph": 0.44704, "knot": 0.514444},
    "temperature": {"°C": None, "°F": None, "K": None},
}


def convert(value: float, kind: str, src: str, dst: str) -> float:
    if kind == "temperature":
        c = {"°C": value, "°F": (value - 32) * 5 / 9, "K": value - 273.15}[src]
        return {"°C": c, "°F": c * 9 / 5 + 32, "K": c + 273.15}[dst]
    table = UNITS[kind]
    return value * table[src] / table[dst]
