"""The one rule for a part name: no "+", because "a.stl+b.stl" is the key of a joined print job (jobs.py, hold.py)."""


def plus_problem(name, where):
    """One line when `name` has "+" (where = the file or call that names it), else None."""
    if isinstance(name, str) and "+" in name:
        return (f'part name {name} in {where} has "+": "+" joins the names of parts that print as one job; '
                "rename the part")
    return None
