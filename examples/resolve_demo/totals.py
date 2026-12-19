def total(values: list[int]) -> int:
    if any(value < 0 for value in values):
        raise ValueError("Negative prices are not supported")
    return sum(values)
