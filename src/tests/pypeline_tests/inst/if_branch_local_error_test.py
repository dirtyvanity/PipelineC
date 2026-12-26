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
from typing import NamedTuple
from pypeline import (
    MAIN,
    Input,
    hw_func,
    make_uint_t,
    sim_input,
    sim_output,
    struct,
    uint1_t,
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


def make_add(n):
    @hw_func
    def add(x: uint8_t) -> uint8_t:
        return x + n

    return add


@struct
class one_t(NamedTuple):
    x: uint8_t


@struct
class two_t(NamedTuple):
    x: uint8_t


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
        "'TABLE' in func 'top'",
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
    # A write to part of it, in one arm, doesn't say so either
    check_error(
        "wider_after_partial_write",
        """
        value = 3 if c else 4
        if d:
            value[0] = c
        total: uint16_t = value
        value = w
        return total + value
        """,
        "'value' in func 'top'",
        "is assigned a uint16_t, but it is a uint3_t",
    )


def test_result_that_depends_on_the_type():
    # Nothing says how wide `k` is, and native simulation would hold a Python int
    for name, setup, expr in (
        ("invert", "k = 0\nif c:\n    k = 3", "~k"),
        ("invert_copy", "k = 0\nif c:\n    k = 3\nj = k", "~(j + 1)"),
        ("unsigned_minus", "k = 0\nif c:\n    k = 300", "a - k"),
        ("bool_minus", "k = False\nif c:\n    k = True", "k - a"),
        ("shift_typed_or_constant", "k = 0\nif c:\n    k = a", "k << 4"),
        ("shift_sum", "k = 0\nif c:\n    k = 300", "a + k << 4"),
    ):
        used = "j" if "j" in expr else "k"
        check_error(
            name,
            f"{setup}\nout: uint16_t = {expr}\nreturn out",
            f"The value of '{expr}' in func 'top'",
            f"{name}.py:{FIRST_LINE + setup.count(chr(10)) + 1}",
            f"depends on the type of '{used}'",
            f"'{used}: <type>'",
        )
        # With the type declared, it builds
        parse(
            f"{name}_declared",
            setup.replace("k = ", "k: uint16_t = ", 1).replace("j = ", "j: uint16_t = ")
            + f"\nout: uint16_t = {expr}\nreturn out",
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
