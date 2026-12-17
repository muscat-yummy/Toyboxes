"""Independent closed-period degree-day model and static MiniWasm ledger."""
import json

CASES = (
    (-30, 180, 100, 365),
    (-30, 180, 100, 3660),
    (20, 0, 150, 365),
    (150, 200, 100, 365),
    (-30, 180, 100, 0),
    (-300, 50, 50, 7),
    (-30, 180, 100, 3661),
    (-30, -1, 100, 365),
)


def oracle(base, amplitude, threshold, days):
    # Invalid: 19 guard operands/operators, If, then Unreachable.
    if not (
        -1000 <= base <= 1000 and 0 <= amplitude <= 1000
        and -1000 <= threshold <= 1000 and 0 <= days <= 3660
    ):
        return {"trap": "unreachable", "mini_fuel_from_source": 21}
    # In-range: guard+If+End=21. Zero-day test and Return add 5.
    if days == 0:
        return {"result": 0, "mini_fuel_from_source": 26}
    # Positive: guard(21), zero-day check(4), enter loop(1), then
    # phase(4), triangle(9), deficit(10), total(9), index(4), backedge(4)
    # per day. The last iteration falls through to get sum, End, Halt.
    complete, remainder = divmod(days, 365)
    one_year = [
        max(0, threshold - base - amplitude * min(i, 364 - i) // 182)
        for i in range(365)
    ]
    return {
        "result": complete * sum(one_year) + sum(one_year[:remainder]),
        "mini_fuel_from_source": 29 + 40 * days,
    }


if __name__ == "__main__":
    print(json.dumps([{"args": args, **oracle(*args)} for args in CASES], indent=2))
