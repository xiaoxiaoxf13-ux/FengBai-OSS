"""Single-file self-healing quickstart. Drag this file onto 添加任务.cmd or run `python fengbai.py add`."""
from fengbai_sdk import healable, step, validate


@step
def fetch_batches():
    # Simulated API snapshots; real scripts can call requests.get(...).json()
    return [
        {"schema": 1, "count": 7},
        {"schema": 2, "units": 13},
    ]


@healable
def summarize(rows):
    # Intentionally reads the old field name `quantity` to trigger AI self-healing.
    return sum(row["quantity"] if row["schema"] == 2 else row["count"] for row in rows)


@validate
def check(rows, result):
    assert len(rows) == 2 and result == 20


if __name__ == "__main__":
    data = fetch_batches()
    total = summarize(data)
    check(data, total)
    print(total)
