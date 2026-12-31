"""Two repeatable input steps followed by a pure calculation."""


def collect(ctx):
    return [
        ctx.step("legacy", lambda token: {"schema": 1, "count": 7}, replay_safe=True),
        ctx.step("current", lambda token: {"schema": 2, "units": 13}, replay_safe=True),
    ]


def transform(inputs):
    total = 0
    for row in inputs:
        if row["schema"] == 2:
            total += row["quantity"]
        else:
            total += row["count"]
    return total
