"""print-engineer <command>. Exit 0 pass, 1 a check failed, 2 setup or input problem (one line on stderr),
3 the time limit ran out before a check could finish."""
import argparse
import os
import sys

from print_engineer import __version__


TIME_LIMIT = "stop one part's slices after this long, 1 to 1200 (default 300); exit 3 then means out of time, not a fault"


def _seconds(text):
    value = int(text)
    if not 1 <= value <= 1200:      # slice_gate.py stops any slice at 1200 s
        raise ValueError
    return value


_seconds.__name__ = "number of seconds from 1 to 1200"     # argparse names it in its error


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
        c.add_argument("--time-limit", type=_seconds, metavar="SECONDS", help=TIME_LIMIT)
    slicing[1].add_argument("--write", action="store_true", help="save the winner in the folder's print.json")
    slicing[2].add_argument("--part", help="sweep only this part; the others in sweep.json are kept")
    export = command("export", "export editable OrcaSlicer project plates")
    export.add_argument("--printer", help='a project .3mf, or a printer name such as "Prusa MK4"')
    export.add_argument("--orca", help="path to the OrcaSlicer program")
    export.add_argument("--time-limit", type=_seconds, metavar="SECONDS", help=TIME_LIMIT)
    finish = command("finish", "run every post-drawing check and output")
    finish.add_argument("--printer", help='a project .3mf, or a printer name such as "Prusa MK4"')
    finish.add_argument("--orca", help="path to the OrcaSlicer program")
    finish.add_argument("--time-limit", type=_seconds, metavar="SECONDS", help=TIME_LIMIT)
    command("probe", "report what is in a folder; judges nothing")
    command("guide", "write assembly instructions and an animation")
    look = command("look", "write look.png: the assembly and each part from several sides, to open and read")
    look.add_argument("--target", help="a folder with target.json: also score the parts against a target look")
    command("style", "restyle parts' skins from style.json and prove every fit is still where it was; writes DIR/styled")
    cover = command("cover", "compare one to three prepared covers against a target", "assembly")
    cover.add_argument("--target", required=True, help="folder with target.json")
    cover.add_argument("--candidate", required=True, action="append", help="complete assembly with style.json (repeatable)")
    cover.add_argument("--printer", help='a project .3mf, or a printer name such as "Prusa MK4"')
    cover.add_argument("--orca", help="path to the OrcaSlicer program")
    cover.add_argument("--time-limit", type=_seconds, metavar="SECONDS",
                       help="stop one part's slices after this long, 1 to 1200 (default 300); that candidate is then an error row")
    command("view", "write view.glb and print a viewer link")
    builds = command("builds", "write a Claude 3D Builds project of an assembly folder")
    builds.add_argument("--out", help="folder that gets project/ (default: <folder>/3d-builds)")
    command("doctor", "which tools are installed", None)
    add = command("bought", "manage measured bought parts", None).add_subparsers(dest="bought_command", required=True)
    add_part = add.add_parser("add", help="add a sourced part to your user registry")
    add_part.add_argument("name")
    add_part.add_argument("--size", nargs=3, type=float, required=True, metavar=("X", "Y", "Z"))
    add_part.add_argument("--source", choices=("datasheet", "step", "caliper"), required=True)
    add_part.add_argument("--ref", required=True)
    add_part.add_argument("--keepout", nargs=7, action="append", default=[], metavar=("NAME", "X", "Y", "Z", "OX", "OY", "OZ"),
                          help="room no printed part may fill: size X Y Z, offset OX OY OZ from the part centre (repeatable)")
    add_part.add_argument("--folder", help="write to DIR/bought-parts.json, kept with the design, instead of your user registry")
    command("requirements", "check requirements.json: safety factor, material heat, load checks (references/loads.md)")
    sub.add_parser("choose", help="rank the mechanisms that fit a problem and your numbers")
    cal = command("calibrate", "print a calibration plate, then write your measured fit rows", None).add_subparsers(
        dest="calibrate_command", required=True)
    plate = cal.add_parser("plate", help="write the calibration plate into a new folder")
    plate.add_argument("folder")
    plate.add_argument("--material", default="PLA", help="the filament material the plate is printed in (default PLA)")
    rec = cal.add_parser("record", help="write your fit rows, hole pairs and slicer advice from a filled results.json")
    rec.add_argument("results", help="DIR/results.json")
    return p


def main(argv=None):
    from print_engineer import fits
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] == "choose":
        from print_engineer import mechanisms, requirements
        choose = argparse.ArgumentParser(prog="print-engineer choose", description="rank the mechanisms that fit a problem and your numbers")
        choose.add_argument("folder", nargs="?", help="a folder with requirements.json (else give --consequence)")
        choose.add_argument("--problem", required=True, choices=mechanisms.PROBLEMS)
        for k in mechanisms.NUMBERS:
            choose.add_argument("--" + k.replace("_", "-"), dest=k, type=float, help=f"{k} (a number)")
        choose.add_argument("--need", action="append", default=[], metavar="WORD", help="a need word (repeatable)")
        choose.add_argument("--consequence", choices=("low", "medium", "high"), help="without a folder: what happens if it breaks")
        choose.add_argument("--risk", action="append", default=[], choices=requirements.RISKS, help="without a folder (repeatable)")
        try:
            args = choose.parse_args(argv[1:])
            args.command = "choose"
            return _run(args)
        except fits.FitFileError as e:
            print(str(e), file=sys.stderr)
            return 2
    try:
        return _run(_parser().parse_args(argv))
    except fits.FitFileError as e:      # a wrong user fit file: one line, exit 2
        print(str(e), file=sys.stderr)
        return 2


def _run(a):
    if a.command in ("printable", "guide", "probe", "finish", "export", "view", "builds") or a.command == "look" and not a.target:
        from print_engineer import fits
        fits.read_user(fits.user_path())      # a wrong user fit file stops here, before any work
    if a.command in ("printable", "orient", "slice-sweep", "export", "finish") and a.orca:
        os.environ["ORCA_SLICER"] = a.orca      # before slice_gate is imported; its subprocesses inherit it
    if a.command in ("printable", "orient", "slice-sweep", "export") and a.time_limit:
        from print_engineer import printable
        printable.TIMEOUT_S = a.time_limit
    if a.command == "check":
        from print_engineer import check
        return check.main(a.folder, view=os.environ.get("ENG_VIEW") != "0")
    if a.command == "choose":
        from print_engineer import mechanisms
        return mechanisms.main(a)
    if a.command == "printable":
        from print_engineer import printable
        return printable.main(a.folder, a.printer)
    if a.command == "slice-sweep":
        from print_engineer import slice_sweep
        return slice_sweep.main(a.folder, a.part, a.printer)
    if a.command == "export":
        from print_engineer import export
        return export.main(a.folder, a.printer)
    if a.command == "finish":
        from print_engineer import finish
        return finish.run(a.folder, a.printer, a.orca, a.time_limit)
    if a.command == "orient":
        from print_engineer import orient
        return orient.main(a.stl, a.printer, a.write)
    if a.command == "calibrate":
        from print_engineer import calibrate
        try:
            lines = (calibrate.make_plate(a.folder, a.material).splitlines() if a.calibrate_command == "plate"
                     else calibrate.record(a.results))
        except (calibrate.CalibrateError, OSError, ValueError, OverflowError) as e:
            print(" ".join(str(e).split()), file=sys.stderr)
            return 2
        print("\n".join(lines))
        return 0
    if a.command == "doctor":
        from print_engineer import doctor
        return doctor.main()
    if a.command == "bought":
        from print_engineer import bought
        try:
            bought.add(a.name, a.size, a.source, a.ref, a.keepout, a.folder)
        except (OSError, ValueError) as e:
            print(str(e), file=sys.stderr)
            return 2
        print(f"added {a.name}")
        return 0
    if a.command == "look":
        from print_engineer import look
        return look.main(a.folder, a.target)
    if a.command == "style":
        from print_engineer import style
        return style.main(a.folder)
    if a.command == "cover":
        from print_engineer import cover
        return cover.main(a.assembly, a.target, a.candidate, a.printer, a.orca, a.time_limit)
    if a.command == "builds":
        from print_engineer import builds
        return builds.main(a.folder, a.out)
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
    if a.command == "requirements":
        from print_engineer import requirements
        return requirements.main(a.folder)
    from print_engineer import view
    return view.main(a.folder)


if __name__ == "__main__":
    sys.exit(main())
