# pyright: reportInvalidTypeForm=none
"""What a local assigned inside a runtime `if` can't hold after it, and what
stays an elaboration-time value or is not hardware at all (#411).

if_branch_local_test.py and if_branch_const_test.py run the accepted forms in
native simulation and GHDL. Here each rejected form is an ElaborationError that
names the local and the `if`, where Python would hold a value that hardware
can't, and the graph shows that a constant the arms agree on, a local that
nothing reads and one that only a simulation-only call reads build no mux.

Registered in elab_introspect: the designs are written to a temp dir and parsed
in process with PY_TO_LOGIC.PARSE_FILE, with no synthesis.
"""

import ast
import os
import sys
import tempfile
from textwrap import dedent, indent

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", ".."))

import PY_TO_LOGIC as py  # noqa: E402
import SYN  # noqa: E402

TMP = tempfile.mkdtemp(prefix="if_branch_local_error_")
SYN.SYN_OUTPUT_DIRECTORY = os.path.join(TMP, "syn_out")

PRELUDE = """\
import functools
from enum import IntEnum
from typing import NamedTuple
from pypeline import (
    MAIN,
    Input,
    Reg,
    bit_dup,
    concat,
    hw_func,
    make_uint_t,
    register_operator,
    rotl,
    sim_input,
    sim_output,
    struct,
    uint1_t,
    uint4_t,
    uint8_t,
    uint16_t,
)

TABLE = [10, 20, 30, 40]
stimulus: Input[uint8_t]


@sim_output
def show(what, value=0):
    pass


@sim_output
def show_other(what, value=0):
    pass


@sim_input
def drive(what) -> uint8_t:
    return 5


def half(v):
    return v // 2


def quarter(v: "int") -> int:
    return v // 4


def make_add(n):
    @hw_func
    def add(x: uint8_t) -> uint8_t:
        return x + n

    return add


def shifted(v: uint16_t) -> uint16_t:
    return v << 6


def narrowed(v: uint8_t) -> uint4_t:
    return v + 9


def first(v: uint8_t[2]) -> uint8_t:
    return v[0]


@hw_func
def minus_9(v: uint8_t) -> uint16_t:
    return v - 9


@hw_func
def calls_shifted(v: uint8_t) -> uint16_t:
    return shifted(v)


@hw_func
def calls_deeper(v: uint8_t) -> uint16_t:
    return calls_shifted(v) + 1


@functools.wraps(minus_9)
def wrapped(v):
    return minus_9(v + 1)


def make_table_read():
    @hw_func
    def table_read(v: uint8_t) -> uint8_t:
        return TABLE[v]

    return table_read


table_read = make_table_read()


class Plain(IntEnum):
    A = 1
    B = 2


@struct
class one_t(NamedTuple):
    x: uint8_t


@struct
class two_t(NamedTuple):
    x: uint8_t


def add_two(x: two_t, y: two_t) -> uint4_t:
    return x.x + y.x


@hw_func
def flip(x: uint4_t, y: uint4_t) -> uint8_t:
    return x ^ y


register_operator("PLUS", uint4_t, uint4_t, flip)
register_operator("LT", uint4_t, uint4_t, flip)
register_operator("PLUS", two_t, two_t, add_two)


@MAIN
def top(c: uint1_t, d: uint1_t, a: uint8_t, w: uint16_t) -> uint16_t:
"""
FIRST_LINE = PRELUDE.count("\n") + 1


def parse(name, body):
    """The Logic of top, whose body starts on line FIRST_LINE of <name>.py."""
    path = os.path.join(TMP, f"{name}.py")
    with open(path, "w") as fh:
        fh.write(PRELUDE + indent(dedent(body).strip("\n"), "    ") + "\n")
    return py.PARSE_FILE(path).FuncLogicLookupTable["top"]


def check_error(name, body, *parts):
    try:
        parse(name, body)
    except py.ElaborationError as e:
        for part in parts:
            assert part in str(e), (name, part, str(e))
        assert "<ast." not in str(e), (name, str(e))
    else:
        raise AssertionError(f"{name} elaborated")


def muxes(name, body):
    logic = parse(name, body)
    return [f for f in logic.submodule_instances.values() if f.startswith("MUX_")]


def test_not_assigned_on_every_path():
    check_error(
        "no_else",
        """
        if c:
            value = a
        return value
        """,
        "'value' in func 'top' is read after",
        f"no_else.py:{FIRST_LINE}",
        "and it has no `else`",
        "declare it before the `if`: 'value: <type>'",
    )
    check_error(
        "else_only",
        """
        if c:
            other = a
        else:
            value = a
        return value
        """,
        "'value' in func 'top' is read after",
        "when its condition is true",
    )
    check_error(
        "true_only",
        """
        if c:
            value = 1
        else:
            other = 2
        return value
        """,
        "'value' in func 'top' is read after",
        "when its condition is false",
    )
    # The path without a value is in an `if` inside an arm
    check_error(
        "nested",
        """
        if c:
            if d:
                value = a
        else:
            value = 3
        return value
        """,
        "'value' in func 'top' is read after",
        f"nested.py:{FIRST_LINE + 1}",
        "and it has no `else`",
    )
    check_error(
        "match_without_default",
        """
        match a:
            case 1:
                value = a
            case 2:
                value = 4
        return value
        """,
        "'value' in func 'top' is read after",
        "does not assign it on every path",
    )
    # A write to part of it needs a value to write into
    check_error(
        "partial_write",
        """
        if c:
            value = one_t(a)
        if d:
            value.x = 3
        return a
        """,
        "'value' in func 'top' is read after",
        f"partial_write.py:{FIRST_LINE}",
        "and it has no `else`",
    )


def test_different_types():
    check_error(
        "widths",
        """
        if c:
            value = a
        else:
            value = w
        return value
        """,
        "'value' in func 'top'",
        "different types, uint8_t and uint16_t",
        f"line {FIRST_LINE})",
        "'value: <type>'",
    )
    check_error(
        "annotations",
        """
        if c:
            value: uint8_t = a
        else:
            value: uint16_t = a
        return value
        """,
        "'value' in func 'top'",
        "different types, uint8_t and uint16_t",
    )
    # A constant with a type is a value of that type: a + 7 is a uint9_t
    check_error(
        "typed_constant",
        """
        value = uint8_t(0)
        if c:
            value = a + 7
        return value
        """,
        "'value' in func 'top'",
        "different types, uint9_t and uint8_t",
        "'value: <type>'",
    )
    check_error(
        "structs",
        """
        value = one_t(a) if c else two_t(a)
        return value.x
        """,
        "'value' in func 'top'",
        "one_t",
        "two_t",
    )
    check_error(
        "elif_lines",
        """
        value = a
        if c:
            chosen = a
        elif d:
            chosen = w
        else:
            chosen = 1
        return chosen
        """,
        "'chosen' in func 'top'",
        f"lines {FIRST_LINE + 1} and {FIRST_LINE + 3}",
    )


def test_constant_that_does_not_fit():
    for constant in (256, -1):
        check_error(
            f"constant_{abs(constant)}",
            f"""
            if c:
                value = a
            else:
                value = {constant}
            return value
            """,
            "'value' in func 'top'",
            f"a uint8_t or the constant {constant} ",
            "'value: <type>'",
        )


def test_value_hardware_cannot_select():
    # Each arm's string is an elaboration-time value, and so is each type
    check_error(
        "string",
        """
        name = "one" if c else "other"
        return len(name)
        """,
        "'name' in func 'top'",
        "different elaboration-time values",
        "a Python str",
    )
    check_error(
        "type_of_local",
        """
        if c:
            width = 4
        else:
            width = 8
        value: make_uint_t(width) = a
        return value
        """,
        "type of local 'value' in func 'top'",
        "reads 'width'",
        "can't depend on a run-time condition",
    )
    # A chosen index is hardware, which can't pick from a Python list
    check_error(
        "list_index",
        """
        index = 1 if c else 2
        return TABLE[index]
        """,
        "'TABLE[index]' in func 'top'",
        "chooses the value of 'index'",
    )


def test_later_value_wider_than_the_constants():
    # Only constants gave `value` its type, so nothing says how wide it should be
    check_error(
        "wider",
        """
        value = 3 if c else 4
        total: uint16_t = value
        value = w
        return total + value
        """,
        "'value' in func 'top'",
        "is assigned a uint16_t, but it is a uint3_t",
        "'value: <type>'",
    )
    # The arms of a ternary that reads it need one type
    check_error(
        "ternary_arm",
        """
        value = 3 if c else 4
        out: uint16_t = (value if d else a) + 1
        return out
        """,
        "The branches of 'value if d else a' in func 'top'",
        f"ternary_arm.py:{FIRST_LINE + 1}",
        "are a uint3_t and a uint8_t",
        "assigned constants to 'value'",
        "Cast each branch",
    )
    parse(
        "ternary_arm_cast",
        """
        value = 3 if c else 4
        out: uint16_t = (uint8_t(value) if d else a) + 1
        return out
        """,
    )
    # A write to one of its bits asks for a type too
    check_error(
        "partial_write",
        """
        value = 3 if c else 4
        if d:
            value[0] = c
        return value
        """,
        "The value of 'value[0]' in func 'top'",
        "can depend on the type of 'value'",
    )
    check_error(
        "bit_store",
        """
        value = 3 if c else 4
        out: uint16_t = w
        out[2:0] = value
        return out
        """,
        "The value of 'out[2:0] = value' in func 'top'",
        "can depend on the type of 'value'",
    )


def test_operand_whose_type_nobody_wrote():
    # Native simulation holds a Python int for `k`, or a value of whichever type the arm
    # that ran gave it. What isn't known to give the same number for all of them is an
    # error. This tries every operator that the elaborator has, on both sides.
    chosen = """
        k = 0
        j = 5
        if c:
            k = 300
        if d:
            j = 2
        out: uint16_t = """
    exact = (ast.Add, ast.BitAnd, ast.BitOr, ast.BitXor)
    refused = ["~k", "-k", "~(k + a)", "(k + 1) << 2", "(k & a) - 1", "(k == 2) * a"]
    refused += ["-(k > 2)", "(k if d else w[8:0]) >> 1", "k[0]", "k[1:0]", "(a, k)"]
    refused += ["(k, a)", "bit_dup(k, 2)", "rotl(k, 1)", "concat(a, k)"]
    for op in py.BIN_OP_MAP:
        for left, right in ("ka", "ak", "k2", "2k", "kj", "kk"):
            if issubclass(op, ast.cmpop):
                node = ast.parse(f"{left} == {right}", mode="eval")
                node.body.ops = [op()]
            else:
                node = ast.parse(f"{left} + {right}", mode="eval")
                node.body.op = op()
            expr = ast.unparse(node)
            # `|` and `^` take the type of what is on their left
            wider_right = op in (ast.BitOr, ast.BitXor) and left + right == "ka"
            if issubclass(op, ast.cmpop) or (op in exact and not wider_right):
                parse("exact", f"{chosen}{expr}\n        return out")
            else:
                refused.append(expr)
    assert len(refused) == 15 + 6 * 6 + 2, refused
    for expr in refused:
        check_error(
            "refused",
            f"{chosen}{expr}\n        return out",
            "in func 'top'",
            f"refused.py:{FIRST_LINE + 6}",
            "can depend on the type of '",
            "'k: <type>'",
        )


def test_constant_that_a_condition_chooses():
    # Python computes these when every value is a constant, and hardware can't. Each one
    # is right in the arm, so the error says to write it there.
    chosen = "k = 4\nif c:\n    k = 8\nif c:\n    out = "
    operand = "each operand of this operator"
    argument = "each argument of a Python function"
    callee = "the function that is called"
    value = "what a Python expression reads"
    for expr, role in (
        ("a[k]", "a bit position"),
        ("a[k:0]", "a bit position"),
        ("TABLE[k // 4]", "an index into a Python value"),
        ("rotl(a, k)", "'n'"),
        ("k // 2", operand),
        ("a + k // 2", operand),
        ("a // k", operand),
        ("k ** 2", operand),
        ("2 ** k", operand),
        ("k @ k", operand),
        ("+k", operand),
        ("1 if k in (3, 4) else 0", operand),
        ("1 if k not in (3, 4) else 0", operand),
        ("1 if k is None else 0", operand),
        ("1 if k is not None else 0", operand),
        ("1 if k > 4.5 else 0", operand),
        ("min(k, 9)", argument),
        ("max(3, k)", argument),
        ("int(k)", argument),
        ("bool(k)", argument),
        ("len(TABLE[k:])", argument),
        ("sum([k, 1])", argument),
        ("half(k)", argument),
        ("half(v=k)", argument),
        ("quarter(k)", argument),
        ("make_uint_t(k)(a)", callee),
        ("make_add(k)(a)", callee),
        ("[abs, make_add(3)][k // 8](a)", callee),
        ("(make_add(k) if d else make_add(3))(a)", callee),
        ("[k, 3][0]", value),
        ("k.real", value),
        ("k.bit_length()", callee),
        ("(k + 1)[0]", value),
    ):
        check_error(
            "constant",
            f"out: uint16_t = 0\n{chosen}{expr}\nreturn out",
            f"' in func 'top' ({os.path.join(TMP, 'constant.py')}:{FIRST_LINE + 5}): ",
            f"{role} must be a compile-time constant",
            "chooses the value of 'k'",
            "Write the operation in each branch",
        )
    # A statement that needs a constant
    for lines, line, role in (
        ("n = k\nx: make_uint_t(n) = a", 4, "a type"),
        ("r: Reg[uint8_t] = k", 3, "the initial value of a register"),
        ("while k > 9:\n    out = 1", 3, "the condition of a `while` loop"),
        ("for i in range(k):\n    out = i", 3, "what a loop iterates over"),
        ("out //= k", 3, "each operand of this operator"),
    ):
        check_error(
            "constant_statement",
            f"out: uint16_t = 0\nk = 4 if c else 8\nm = k\n{lines}\nreturn out",
            f"constant_statement.py:{FIRST_LINE + line}): {role} must be",
            "chooses the value of '",
        )


def test_function_that_native_simulation_does_not_convert_for():
    # Native simulation runs a function without @hw_func as plain Python: shifted(k) is
    # 192 for a k of 3 there, however few bits hold it, and
    # narrowed(k) can be more than its uint4_t
    chosen = "k = 4\nif c:\n    k = 3\n"
    unmarked = "isn't marked with @hw_func"
    for lines, called in (
        ("return shifted(k)", "'shifted'"),
        ("return shifted(v=k)", "'shifted'"),
        ("return shifted(k + 1)", "'shifted'"),
        ("return shifted(a + k)", "'shifted'"),
        ("return shifted(uint16_t(k))", "'shifted'"),
        ("return narrowed(k)", "'narrowed'"),
        ("return first([k, a])", "'first'"),
        ("return shifted(k) if d else a", "'shifted'"),
        ("shifted(k)\nreturn a", "'shifted'"),
        ("copy = k\nreturn shifted(copy)", "'shifted'"),
        ("return shifted(minus_9(k))", "'shifted'"),
        ("n = minus_9(k)\nreturn narrowed(n)", "'narrowed'"),
        ("n, m = minus_9(k), a\nreturn narrowed(n)", "'narrowed'"),
        ("pair = two_t(x=k)\nreturn shifted(pair.x)", "'shifted'"),
        ("pair = two_t(x=k)\nreturn pair + pair", "'add_two'"),
        ("return calls_shifted(k)", "'calls_shifted', which calls 'shifted'"),
        ("return calls_deeper(k)", "'calls_deeper', which calls 'shifted'"),
    ):
        name = called.split("'")[-2]
        check_error(
            "unmarked",
            f"{chosen}{lines}",
            f"in func 'top' ({os.path.join(TMP, 'unmarked.py')}:",
            f" to {called}. '{name}' {unmarked}",
            f"Mark '{name}' with @hw_func.",
        )
    # With a signal among the values too, and with only signals
    for lines in ("k = 4\nif c:\n    k = a", "k = a if c else uint8_t(w)"):
        check_error("unmarked_signal", f"{lines}\nreturn shifted(k)", unmarked)
    # Under the same condition the call is as wrong, and in the arm it is a constant
    check_error(
        "unmarked_later", f"{chosen}if c:\n    a = shifted(k)\nreturn a", unmarked
    )
    parse("unmarked_in_arm", "k = 4\nif c:\n    k = 3\n    a = shifted(k)\nreturn a")
    # The user's own type makes it an ordinary signal
    parse("unmarked_declared", "k: uint16_t = 4\nif c:\n    k = 3\nreturn shifted(k)")
    # What the mark was copied to, or a body that only Python can run
    check_error(
        "wrapped", f"{chosen}return wrapped(k)", "each argument of a Python function"
    )
    check_error(
        "table_read",
        f"{chosen}return table_read(k)",
        "hardware can't be built for 'table_read' (",
        "TABLE",
        "chooses the value of 'k'",
    )


def test_bool_that_no_call_converts():
    # Native simulation converts an int argument, but not a bool or an IntEnum
    for lines, arg in (
        ("k = False\nif c:\n    k = True", "k"),
        ("k = 4\nif c:\n    k = 3", "k == 3"),
        ("k = 4\nif c:\n    k = 3", "not k"),
        ("k = 4\nif c:\n    k = 3", "(k == 3) & (k < 4)"),
        ("k = False\nif c:\n    k = True", "k and d"),
        ("k = Plain.A\nif c:\n    k = Plain.B", "k"),
    ):
        check_error(
            "bool",
            f"{lines}\nreturn minus_9({arg})",
            f"The value of 'minus_9({arg})' in func 'top'",
            "can depend on the type of 'k'",
            "'k: <type>'",
        )
        parse("bool_cast", f"{lines}\nreturn minus_9(uint8_t({arg}))")
    parse("bool_declared", "k: uint1_t = 0\nif c:\n    k = True\nreturn minus_9(k)")


def test_operator_that_the_design_registers():
    # The operands' types choose the function, so nobody chose it
    for expr in ("k + 9", "k < y"):
        check_error(
            "registered",
            f"y: uint4_t = a\nk = 0\nif c:\n    k = 9\nout: uint16_t = {expr}\nreturn out",
            f"The value of '{expr}' in func 'top'",
            "can depend on the type of 'k'",
        )
        parse(
            "registered",
            f"y: uint4_t = a\nk: uint4_t = 0\nif c:\n    k = 9\nout: uint16_t = {expr}\n"
            "return out",
        )


def test_agreed_constant_builds_no_mux():
    agreed = """
        if c:
            k = 3
        else:
            k = 3
        return TABLE[k]
    """
    assert muxes("agreed", agreed) == []
    # 1 and True are equal in Python, but don't build the same hardware
    same_value = """
        if c:
            k = 1
        else:
            k = True
        return k
    """
    assert muxes("equal_not_same", same_value) == ["MUX_uint1_t"]


def test_unread_local_builds_no_mux():
    unread = """
        out: uint16_t = 0
        if c:
            step = 1
            note = "one"
            out = a + step
        else:
            step = w
            note = 2
            out = step
        return out
    """
    declared = """
        out: uint16_t = 0
        if c:
            out = a + 1
        else:
            out = w
        return out
    """
    assert muxes("unread", unread) == muxes("declared", declared)
    # Read once assigned again: the choice is gone
    assert muxes(
        "replaced", unread.replace("return out", "step = 7\n        return out + step")
    ) == (muxes("declared_again", declared))


def test_read_in_one_arm_builds_one_mux():
    # The arm changes nothing, so the later read uses the same mux
    body = """
        value = a if c else 5
        out: uint16_t = 0
        if d:
            out = value
        return out + value
    """
    assert sorted(muxes("read_in_arm", body)) == ["MUX_uint16_t", "MUX_uint8_t"]


def test_simulation_only_calls_read_nothing():
    # The hardware skips these calls, so their arguments can be anything
    chosen = """
        text = "one" if c else "other"
        if c:
            logged = a
        if d:
            either = a
        else:
            either = w
        show(text, a)
        show(what=text)
        show(either)
        if c:
            show("a", logged)
        drive(text)
        stimulus = drive(text)
        log = show if c else show_other
        log(a)
        return a
    """
    assert muxes("sim_only", chosen) == []


def test_name_reused_in_a_comprehension():
    # The comprehension has its own `i`
    body = """
        i = a if c else 5
        firsts = [i for i in range(3)]
        return i + firsts[1]
    """
    assert muxes("comprehension", body) == ["MUX_uint8_t"]


def test_loop_variable_that_was_read():
    check_error(
        "loop_variable",
        """
        i = 1 if c else 2
        total: uint16_t = i
        for i in range(3):
            total = total + i
        return total
        """,
        "'i' in func 'top' is a loop variable at ",
        f"loop_variable.py:{FIRST_LINE + 2}",
        f"loop_variable.py:{FIRST_LINE} gave it was read before",
        "Use another name",
    )
    # Not read before the loop: the choice is gone
    unread = """
        i = 1 if c else 2
        total: uint16_t = a
        for i in range(3):
            total = total + i
        return total
    """
    assert muxes("loop_variable_unread", unread) == []


def test_operand_that_a_constant_drops():
    dropped = """
        text = "one" if c else "other"
        value: uint8_t = a
        if TABLE[0] == 0 and text == "one":
            value = 3
        if TABLE[0] == 10 or text == "one":
            value = value + 1
        return value if TABLE[0] == 10 else len(text)
    """
    assert muxes("dropped", dropped) == []


def test_same_factory_function():
    same = """
        if c:
            add = make_add(3)
        else:
            add = make_add(3)
        return add(a)
    """
    assert muxes("same_function", same) == []
    check_error(
        "other_function",
        same.replace("make_add(3)", "make_add(4)", 1),
        "'add' in func 'top'",
        "a Python function",
    )


def test_constant_condition_is_no_choice():
    folded = """
        if TABLE[0] == 10:
            value = a
        else:
            other = 1
        return value
    """
    assert muxes("folded", folded) == []


if __name__ == "__main__":
    from _test_main import run_module_tests

    run_module_tests()
