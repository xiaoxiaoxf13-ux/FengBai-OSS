"""The fixed example. The demo worker changes one field only in a private copy."""


def collect(ctx):
    first = ctx.step("batch_one", "读取第一批数据", lambda: {"schema": 1, "count": 7})
    second = ctx.step("batch_two", "读取第二批数据", lambda: {"schema": 2, "messages": 13})
    return [first, second]


def transform(inputs):
    total = 0
    for row in inputs:
        if row["schema"] == 2:
            total += row["messages"]
        else:
            total += row["count"]
    return total
