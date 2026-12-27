# pyright: reportInvalidTypeForm=none
"""A local assigned a constant in each arm of a runtime `if` holds the constant
of the arm taken (#411's constant form).

Elaboration binds a constant as an elaboration-time value. Before the fix each
arm's binding landed in turn, so the hardware always held the last arm's
constant while native simulation ran the arm the condition picked. Now
PY_TO_LOGIC.FuncElaborator._join_locals keeps a constant the arms agree on, and
makes the others hardware when they are read. main reads, every cycle:

- an if/else and a ternary (`k = 3 if count > 1 else 4`, which lowers to the
  same `if`);
- an elif chain, an `if` inside an arm, and a match;
- a constant bound before an `if` with no else;
- a negative constant with a positive one, and True and False;
- a choice used as an array index, in arithmetic, and by a helper with a loop;
- a constant both arms agree on, which still indexes a Python list;
- sums, bit operations, comparisons, copies, casts and arguments, some of whose
  results need more bits than the constants do. if_branch_local_error_test.py has
  the operations that stop the build.

Every choice is checked against a hardware local declared before the `if`.
Registered in native_vs_vhdl_sim (pypeline_sim_debug.py, --comb): native
simulation and GHDL print the same values, and the sim_asserts hold in both.
"""

from pypeline import (
    MAIN,
    Reg,
    hw_func,
    int8_t,
    int16_t,
    sim_assert,
    sim_finish,
    sim_print,
    uint1_t,
    uint2_t,
    uint4_t,
    uint8_t,
    uint16_t,
)

TABLE = [10, 20, 30, 40]


@hw_func
def last_match(value: uint4_t) -> uint8_t:
    """Position of value in 0, 2, 4, 6, or 15."""
    found = 15
    for i in range(4):
        # A loop variable's own constants: read in the iteration, never after
        step = i * 2
        if value == step:
            found = i
    return found


@hw_func
def doubled(value: uint8_t) -> uint8_t:
    return value << 1


@hw_func
def shifted(value: uint16_t) -> uint16_t:
    return value << 6


@hw_func
def low_bits(value: uint2_t) -> uint8_t:
    return value + 1


@hw_func
def compute(c0: uint1_t, c1: uint1_t, a: uint8_t, s: int8_t) -> int16_t[16]:
    k = 1 if c0 else 0
    n = -3 if c1 else 4
    carry = False
    negative = False
    if c0:
        carry = True
    if c1:
        negative = True
    copy = k
    late = 1
    if c1:
        late = copy
        chosen = k
    else:
        chosen = 0
    results: int16_t[16]
    results[0] = k + 300
    results[1] = a + k + 1
    results[2] = copy + late
    results[3] = s + n
    results[4] = k ^ 1
    results[5] = n ^ k
    results[6] = a ^ n
    results[7] = a & n
    results[8] = carry | negative
    results[9] = chosen if c0 else 3
    results[10] = (n < k) + (a > n)
    results[11] = uint1_t(not (n + 3))
    results[12] = uint8_t(n) - a
    results[13] = doubled(k)
    # The parameter's type decides, wider or narrower than the constants need
    results[14] = shifted(k)
    results[15] = low_bits(n)
    return results


@hw_func
def compute_declared(c0: uint1_t, c1: uint1_t, a: uint8_t, s: int8_t) -> int16_t[16]:
    """What compute returns, through locals declared before each `if`."""
    k: int16_t = 0
    n: int16_t = 4
    late: int16_t = 1
    a_wide: int16_t = a
    if c0:
        k = 1
    chosen: int16_t = 0
    if c1:
        n = -3
        late = k
        chosen = k
    low: uint8_t = n
    results: int16_t[16]
    results[0] = k + 300
    results[1] = a_wide + k + 1
    results[2] = k + late
    results[3] = s + n
    results[4] = 1 - k
    results[5] = n ^ k
    results[6] = a ^ low
    results[7] = a & low
    results[8] = c0 | c1
    results[9] = 3
    if c0:
        results[9] = chosen
    less: int16_t = 0
    if n < k:
        less = 1
    if a_wide > n:
        less = less + 1
    results[10] = less
    results[11] = c1
    results[12] = low - a
    results[13] = k * 2
    results[14] = k * 64
    results[15] = uint2_t(n) + 1
    return results


@MAIN
def main():
    count: Reg[uint4_t]
    c0 = count[0]
    c1 = count[1]
    low: uint2_t = count

    # The arm's constant, through a hardware local declared before the `if`
    want: uint8_t = 4
    want_elif: uint16_t = 3
    want_nested: uint8_t = 30
    want_match: uint8_t = 9
    want_before: uint8_t = 5
    want_signed: int8_t = 100
    want_flag: uint1_t = 0
    want_last: uint8_t = 15
    if count > 1:
        want = 3
    if c0:
        want_elif = 1
        want_nested = 20
        want_before = 6
        want_signed = -3
        want_flag = 1
        if c1:
            want_nested = 10
    elif c1:
        want_elif = 300
    if low == 1:
        want_match = 1
    if low == 2:
        want_match = 77
    if not c0 and count < 8:
        want_last = count >> 1

    if count > 1:
        by_if = 3
    else:
        by_if = 4
    by_ternary = 3 if count > 1 else 4

    if c0:
        by_elif = 1
    elif c1:
        by_elif = 300
    else:
        by_elif = 3

    if c0:
        if c1:
            nested = 10
        else:
            nested = 20
    else:
        nested = 30

    match low:
        case 1:
            by_match = 1
        case 2:
            by_match = 77
        case _:
            by_match = 9

    before = 5
    if c0:
        before = 6

    signed = -3 if c0 else 100
    flag = True if c0 else False

    values: uint8_t[4]
    for i in range(4):
        values[i] = TABLE[i]
    index = 1 if c0 else 2
    element = values[index]
    want_element: uint8_t = 30
    if c0:
        want_element = 20

    if c0:
        agreed = 3
    else:
        agreed = 3
    entry: uint8_t = TABLE[agreed]

    total: uint16_t = by_if + by_elif
    want_total: uint16_t = want + want_elif
    last = last_match(count)
    a: uint8_t = count * 17
    s: int8_t = a
    computed = compute(c0, c1, a, s)
    want_computed = compute_declared(c0, c1, a, s)

    sim_print(
        f"count={count} if={uint16_t(by_if)} ternary={uint16_t(by_ternary)} elif={uint16_t(by_elif)} "
        f"nested={uint16_t(nested)} match={uint16_t(by_match)} before={uint16_t(before)} signed={int8_t(signed)} "
        f"element={element} entry={entry} total={total} last={last}",
        debug=True,
    )
    sim_assert(by_if == want, "if/else")
    sim_assert(by_ternary == want, "ternary")
    sim_assert(by_elif == want_elif, "elif chain")
    sim_assert(nested == want_nested, "if inside an arm")
    sim_assert(by_match == want_match, "match")
    sim_assert(before == want_before, "constant bound before the if")
    sim_assert(signed == want_signed, "negative constant")
    sim_assert(flag == want_flag, "True and False")
    sim_assert(element == want_element, "array index")
    sim_assert(entry == 40, "constant both arms agree on")
    sim_assert(total == want_total, "arithmetic")
    sim_assert(last == want_last, "loop in a helper")
    for i in range(16):
        sim_print(f"computed[{i}]={computed[i]}", debug=True)
        sim_assert(computed[i] == want_computed[i], "expressions of constants")
    if count == 15:
        sim_finish()
    count += 1
