"""Independent acceptance rule. Never take the business total from the model."""


def validate(inputs, result):
    if not inputs or type(result) is not int:
        return False
    values = []
    for row in inputs:
        if row.get("schema") not in (1, 2):
            return False
        value = row.get("units" if row["schema"] == 2 else "count")
        if type(value) is not int or value < 0:
            return False
        values.append(value)
    return result == sum(values)
