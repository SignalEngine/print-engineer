"""print-engineer <command>. Exit 0 pass, 1 a check failed, 2 setup or input problem (one line on stderr)."""
import argparse
import os
import sys

from print_engineer import __version__


def _parser():
    p = argparse.ArgumentParser(prog="print-engineer", description="Checks for 3D-printed assemblies.")
    p.add_argument("--version", action="version", version=f"print-engineer {__version__}")
    sub = p.add_subparsers(dest="command", required=True)

    def command(name, help_text, argument="folder"):
        c = sub.add_parser(name, help=help_text, description=help_text)
        if argument:
            c.add_argument(argument)
        return c

    command("check", "fit, hold, stack-up and motion checks of an assembly folder")
    slicing = [command("printable", "slice every part: supports, bed contact, wall thickness"),
               command("orient", "find the best way up for one part", "stl"),
               command("slice-sweep", "slice each part every way up, with and without supports, at 3 infills")]
    for c in slicing:
        c.add_argument("--printer", help='a project .3mf, or a printer name such as "Prusa MK4"')
        c.add_argument("--orca", help="path to the OrcaSlicer program")
    slicing[1].add_argument("--write", action="store_true", help="save the winner in the folder's print.json")
    slicing[2].add_argument("--part", help="sweep only this part; the others in sweep.json are kept")
    command("probe", "report what is in a folder; judges nothing")
    command("guide", "write assembly instructions and an animation")
    command("view", "write view.glb and print a viewer link")
    command("doctor", "which tools are installed", None)
    return p


def main(argv=None):
    a = _parser().parse_args(argv)
    if a.command in ("printable", "orient", "slice-sweep") and a.orca:
        os.environ["ORCA_SLICER"] = a.orca      # before slice_gate is imported; its subprocesses inherit it
    if a.command == "check":
        from print_engineer import check
        return check.main(a.folder, view=os.environ.get("ENG_VIEW") != "0")
    if a.command == "printable":
        from print_engineer import printable
        return printable.main(a.folder, a.printer)
    if a.command == "slice-sweep":
        from print_engineer import slice_sweep
        return slice_sweep.main(a.folder, a.part, a.printer)
    if a.command == "orient":
        from print_engineer import orient
        return orient.main(a.stl, a.printer, a.write)
    if a.command == "doctor":
        from print_engineer import doctor
        return doctor.main()
    if a.command == "guide":
        from print_engineer import guide
        return guide.main(a.folder)
    if not os.path.isdir(a.folder):
        print(f"{a.folder}: not a folder", file=sys.stderr)
        return 2
    if a.command == "probe":
        from print_engineer import probe
        probe.main(a.folder)
        return 0
    from print_engineer import view
    return view.main(a.folder)


if __name__ == "__main__":
    sys.exit(main())
