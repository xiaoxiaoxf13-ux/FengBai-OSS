"""Standalone reproduction. Use the managed runner for checkpoints and AI repairs."""
from modules import job
import validation


class Preview:
    @staticmethod
    def step(key, work, *, replay_safe):
        return work(key)


if __name__ == "__main__":
    rows = job.collect(Preview())
    result = job.transform(rows)
    if not validation.validate(rows, result):
        raise SystemExit("Validation failed")
    print(result)
