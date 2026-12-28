"""Export JLCPCB fab and assembly files for the three FDI fluxmeter boards.

The KiCad PCB file holds three separate outlines: the main board, the encoder
board and the temperature probe. A fab house reads one Gerber set as one board,
so this script splits the PCB into one temporary board per outline and exports
a complete package for each:

    mfg/<board>/<board>_gerbers.zip   Gerbers and Excellon drill files
    mfg/<board>/<board>_BOM_JLC.csv   BOM in JLCPCB format, DNP parts left out
    mfg/<board>/<board>_CPL_JLC.csv   Placement with JLCPCB rotation and centre fixes

The source PCB is never modified. Copper is exported exactly as stored: the
plane zones that span all three outlines keep their stored fill, clipped to
each outline, and nothing is refilled.

Run it with the Python that ships with KiCad 10, from the repository root:

    "C:/Program Files/KiCad/10.0/bin/python.exe" tools/export_fab.py
"""

import csv
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile

pcbnew = None  # imported only in the worker processes, see worker()

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PROJECT = "FDI_RotatingCoilFluxmeter_Board"
SRC_DIR = os.path.join(ROOT, PROJECT)
SRC_PCB = os.path.join(SRC_DIR, PROJECT + ".kicad_pcb")
MASTER_BOM = os.path.join(ROOT, "BOM", PROJECT + "_BOM.csv")
OUT_DIR = os.path.join(ROOT, "mfg")

KICAD_CLI = os.path.join(os.path.dirname(sys.executable), "kicad-cli.exe" if os.name == "nt" else "kicad-cli")

# Each outline is named after a part that only it carries.
BOARDS = {
    "main": "U6",
    "encoder": "U13",
    "temp_probe": "U14",
}

GERBER_LAYERS = "F.Cu,In1.Cu,In2.Cu,B.Cu,F.Paste,B.Paste,F.SilkS,B.SilkS,F.Mask,B.Mask,Edge.Cuts"

# JLCPCB part-library corrections. Rotation is added to KiCad's rotation.
# "pads" moves the placement point from the footprint origin (pin 1) to the
# centre of the pads; a tuple moves it by that many mm in placement coordinates.
CORRECTIONS = {
    # Main board, matched to JLCPCB's library by hand
    "D1": (180, None), "D2": (180, None), "D3": (180, None), "D4": (180, None),
    "D5": (180, None), "D6": (180, None), "D7": (180, None),
    "J1": (0, (0.0, 1.302)),
    "J2": (180, "pads"), "J3": (270, None), "J4": (180, "pads"),
    "J5": (180, "pads"), "J6": (180, "pads"),
    "U1": (270, None), "U2": (270, None), "U3": (270, None), "U4": (270, None),
    "U6": (270, None), "U7": (270, None), "U8": (270, None),
    "U9": (180, None), "U10": (180, None), "U11": (180, None),
    "U12": (270, None), "U15": (180, None),
    # Encoder board and temperature probe, same rules as the matching main-board parts
    "J7": (180, "pads"),   # JST PH, like J4
    "J8": (180, "pads"),   # JST PH, like J6
    "U13": (270, None),    # TSSOP, like U1
    "U14": (270, None),    # WSON, like U4
}

MARGIN_MM = 3.0


def mm(v):
    return pcbnew.ToMM(v)


def outline_regions(board):
    """Group the Edge.Cuts shapes into one bounding box per outline."""
    boxes = []
    for d in board.GetDrawings():
        if d.GetLayer() != pcbnew.Edge_Cuts:
            continue
        b = d.GetBoundingBox()
        box = [mm(b.GetLeft()), mm(b.GetTop()), mm(b.GetRight()), mm(b.GetBottom())]
        for c in boxes:
            if box[0] <= c[2] + 0.5 and box[2] >= c[0] - 0.5 and box[1] <= c[3] + 0.5 and box[3] >= c[1] - 0.5:
                c[:] = [min(c[0], box[0]), min(c[1], box[1]), max(c[2], box[2]), max(c[3], box[3])]
                break
        else:
            boxes.append(box)
    # Merging can join boxes found in an unlucky order; repeat until stable.
    merged = True
    while merged:
        merged = False
        for i in range(len(boxes)):
            for j in range(i + 1, len(boxes)):
                a, c = boxes[i], boxes[j]
                if a[0] <= c[2] and a[2] >= c[0] and a[1] <= c[3] and a[3] >= c[1]:
                    boxes[i] = [min(a[0], c[0]), min(a[1], c[1]), max(a[2], c[2]), max(a[3], c[3])]
                    del boxes[j]
                    merged = True
                    break
            if merged:
                break
    regions = {}
    for name, ref in BOARDS.items():
        fp = board.FindFootprintByReference(ref)
        p = fp.GetPosition()
        x, y = mm(p.x), mm(p.y)
        hit = [b for b in boxes if b[0] <= x <= b[2] and b[1] <= y <= b[3]]
        if len(hit) != 1:
            sys.exit(f"{ref} is not inside exactly one outline")
        regions[name] = hit[0]
    if len(boxes) != len(BOARDS):
        sys.exit(f"expected {len(BOARDS)} outlines, found {len(boxes)}")
    return regions


def inside(item, box, m=MARGIN_MM):
    b = item.GetBoundingBox()
    return (mm(b.GetLeft()) >= box[0] - m and mm(b.GetRight()) <= box[2] + m
            and mm(b.GetTop()) >= box[1] - m and mm(b.GetBottom()) <= box[3] + m)


def overlaps(item, box, m=MARGIN_MM):
    b = item.GetBoundingBox()
    return (mm(b.GetLeft()) <= box[2] + m and mm(b.GetRight()) >= box[0] - m
            and mm(b.GetTop()) <= box[3] + m and mm(b.GetBottom()) >= box[1] - m)


def nearest(item, regions):
    c = item.GetBoundingBox().Centre()
    x, y = mm(c.x), mm(c.y)

    def dist(b):
        dx = max(b[0] - x, 0, x - b[2])
        dy = max(b[1] - y, 0, y - b[3])
        return dx * dx + dy * dy
    return min(regions, key=lambda n: dist(regions[n]))


def rect_poly(box, m=MARGIN_MM):
    p = pcbnew.SHAPE_POLY_SET()
    p.NewOutline()
    for x, y in ((box[0] - m, box[1] - m), (box[2] + m, box[1] - m), (box[2] + m, box[3] + m), (box[0] - m, box[3] + m)):
        p.Append(pcbnew.FromMM(x), pcbnew.FromMM(y))
    return p


def intersect(a, b):
    """Clip a stored zone fill to a box and put it back in KiCad's fill form.

    Fills are stored "fractured": every hole is joined to its outline by a
    slit. Clipping returns outlines with separate holes, and a fill saved that
    way loses its holes, so it must be fractured again.
    """
    try:
        a.BooleanIntersection(b)
    except TypeError:
        a.BooleanIntersection(b, pcbnew.SHAPE_POLY_SET.PM_STRICTLY_SIMPLE)
    try:
        a.Fracture()
    except TypeError:
        a.Fracture(pcbnew.SHAPE_POLY_SET.PM_STRICTLY_SIMPLE)


def strip_groups(workdir):
    """Copy the source PCB without its groups and tuning-pattern records.

    Both only bundle items for editing and never reach the fab outputs; the
    tracks of a tuning pattern stay as ordinary tracks. Removing them keeps a
    split board from holding references to items that went to another board.
    """
    text = open(SRC_PCB, encoding="utf-8").read()
    out, i = [], 0
    for m in re.finditer(r"\n\t\((group|generated)\b", text):
        if m.start() < i:
            continue
        s, depth, j = m.start() + 1, 0, m.start() + 1
        while True:
            c = text[j]
            if c == "(":
                depth += 1
            elif c == ")":
                depth -= 1
                if depth == 0:
                    break
            elif c == '"':
                j = text.index('"', j + 1)
            j += 1
        out.append(text[i:s - 1])
        i = j + 1
    out.append(text[i:])
    path = os.path.join(workdir, "source_ungrouped.kicad_pcb")
    open(path, "w", encoding="utf-8", newline="\n").write("".join(out))
    return path


def tracks(board):
    t = board.Tracks()
    return [t[i] for i in range(len(t))]


def split_board(name, workdir, source):
    """Write a board that holds only the items of one outline."""
    board = pcbnew.LoadBoard(source)
    regions = outline_regions(board)
    box = regions[name]
    others = [b for n, b in regions.items() if n != name]

    def owner_check(item, what):
        if inside(item, box):
            return True
        if any(inside(item, o) for o in others):
            return False
        sys.exit(f"{what} at {item.GetBoundingBox().Centre()} is not inside any one outline")

    # Read and decide everything first, then remove: in KiCad 10 the SWIG
    # wrappers of the board's item lists lose their types once items are removed.
    all_fps = list(board.GetFootprints())
    all_tracks = tracks(board)
    all_drawings = list(board.GetDrawings())
    all_zones = list(board.Zones())
    plotted = {board.GetLayerID(n) for n in GERBER_LAYERS.split(",")}

    drop, footprints = [], {}
    for fp in all_fps:
        if not owner_check(fp, "footprint " + fp.GetReference()):
            drop.append(fp)
            continue
        p = fp.GetPosition()
        pads = list(fp.Pads())
        cx = sum(mm(q.GetPosition().x) for q in pads) / len(pads) if pads else mm(p.x)
        cy = sum(mm(q.GetPosition().y) for q in pads) / len(pads) if pads else mm(p.y)
        footprints[fp.GetReference()] = {
            "value": fp.GetValue(), "package": str(fp.GetFPID().GetLibItemName()),
            "x": mm(p.x), "y": -mm(p.y),  # placement files count Y upwards
            "rot": fp.GetOrientationDegrees(), "side": "bottom" if fp.IsFlipped() else "top",
            "pad_x": cx, "pad_y": -cy,
        }
    drop += [t for t in all_tracks if not owner_check(t, "track")]
    for d in all_drawings:
        if d.GetLayer() in plotted:
            if not owner_check(d, "drawing"):
                drop.append(d)
        elif nearest(d, regions) != name:
            drop.append(d)  # notes on unplotted layers go with the closest board

    fill_area = {}
    for z in all_zones:
        if not overlaps(z, box):
            drop.append(z)
            continue
        for layer in z.GetLayerSet().Seq():
            if not z.HasFilledPolysForLayer(layer):
                continue
            fill = pcbnew.SHAPE_POLY_SET(z.GetFilledPolysList(layer))
            intersect(fill, rect_poly(box))
            z.SetFilledPolysList(layer, fill)
            fill_area[(z.m_Uuid.AsString(), layer)] = fill.Area()

    for item in drop:
        board.Remove(item)

    path = os.path.join(workdir, f"{PROJECT}_{name}.kicad_pcb")
    board.Save(path)
    # Carry the project and its design rules along so DRC uses the real rules.
    base = os.path.splitext(path)[0]
    shutil.copy(os.path.join(SRC_DIR, PROJECT + ".kicad_pro"), base + ".kicad_pro")
    shutil.copy(os.path.join(SRC_DIR, PROJECT + ".kicad_dru"), base + ".kicad_dru")
    info = {"pcb": path, "box": box, "footprints": footprints,
            "fills": [[k[0], k[1], a] for k, a in fill_area.items()]}
    json.dump(info, open(os.path.join(workdir, name + "_info.json"), "w"))


def original_fill_area():
    board = pcbnew.LoadBoard(SRC_PCB)  # the untouched source
    area = {}
    for z in board.Zones():
        for layer in z.GetLayerSet().Seq():
            if z.HasFilledPolysForLayer(layer):
                area[(z.m_Uuid.AsString(), layer)] = pcbnew.SHAPE_POLY_SET(z.GetFilledPolysList(layer)).Area()
    return [[k[0], k[1], a] for k, a in area.items()]


def run(*args):
    r = subprocess.run([KICAD_CLI, *args], capture_output=True, text=True)
    if r.returncode != 0:
        sys.exit(f"kicad-cli {' '.join(args)} failed:\n{r.stdout}\n{r.stderr}")
    return r.stdout


def write_cpl(name, info, workdir, out_path):
    raw = os.path.join(workdir, f"{name}_pos.csv")
    run("pcb", "export", "pos", "--format", "csv", "--units", "mm", "--side", "both",
        "--exclude-dnp", "-o", raw, info["pcb"])
    fps = info["footprints"]
    rows = list(csv.DictReader(open(raw, encoding="utf-8-sig")))
    have = {r["Ref"] for r in rows}
    # Satellite parts are flagged "exclude from position files" in the source,
    # so KiCad leaves them out; add them back for their own board.
    for ref in sorted((set(fps) - have) & bom_refs()):
        f = fps[ref]
        rows.append({
            "Ref": ref, "Val": f["value"], "Package": f["package"],
            "PosX": f"{f['x']:.6f}", "PosY": f"{f['y']:.6f}",
            "Rot": f"{f['rot']:.6f}", "Side": f["side"],
        })
    with open(out_path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(["Designator", "Val", "Package", "Mid X", "Mid Y", "Rotation", "Layer"])
        for r in rows:
            ref, x, y, rot = r["Ref"], r["PosX"], r["PosY"], r["Rot"]
            if ref in CORRECTIONS:
                drot, shift = CORRECTIONS[ref]
                if drot:
                    rot = f"{(float(rot) + drot) % 360:.6f}"
                if shift == "pads":
                    x, y = f"{fps[ref]['pad_x']:.6f}", f"{fps[ref]['pad_y']:.6f}"
                elif shift:
                    x, y = f"{float(x) + shift[0]:.6f}", f"{float(y) + shift[1]:.6f}"
            w.writerow([ref, r["Val"], r["Package"], x, y, rot, r["Side"]])
    return {r["Ref"] for r in rows}


def expand_refs(s):
    out = []
    for part in s.split(","):
        m = re.fullmatch(r"([A-Z]+)(\d+)-([A-Z]+)?(\d+)", part.strip())
        if m:
            out += [f"{m[1]}{i}" for i in range(int(m[2]), int(m[4]) + 1)]
        elif part.strip():
            out.append(part.strip())
    return out


def bom_refs():
    """Fitted parts in the master BOM."""
    refs = set()
    for r in csv.DictReader(open(MASTER_BOM, encoding="utf-8-sig")):
        if not r["DNP"]:
            refs.update(expand_refs(r["Designators"]))
    return refs


def write_bom(refs_on_board, out_path):
    rows = list(csv.DictReader(open(MASTER_BOM, encoding="utf-8-sig")))
    used = set()
    with open(out_path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(["Comment", "Designator", "Footprint", "LCSC Part #", "Manufacturer", "MPN"])
        for r in rows:
            if r["DNP"]:
                continue
            refs = [x for x in expand_refs(r["Designators"]) if x in refs_on_board]
            if not refs:
                continue
            used.update(refs)
            w.writerow([r["Value"], ",".join(refs), r["Footprint"].split(":")[-1], r["LCSC Part #"],
                        r["Manufacturer"], r["MPN"]])
    return used


def worker(args):
    """Runs in a fresh KiCad Python process: KiCad 10's SWIG wrappers lose
    their types when several boards are edited in one process."""
    global pcbnew
    import pcbnew as _pcbnew
    pcbnew = _pcbnew
    if args[0] == "fills":
        json.dump(original_fill_area(), open(args[1], "w"))
    elif args[0] == "split":
        name, workdir, source = args[1:4]
        split_board(name, workdir, source)


def in_worker(*args):
    r = subprocess.run([sys.executable, os.path.abspath(__file__), "--worker", *args],
                       capture_output=True, text=True)
    if r.returncode != 0:
        lines = [l for l in (r.stdout + r.stderr).splitlines()
                 if "memory leak" not in l and "image handler" not in l]
        sys.exit("worker " + " ".join(args[:2]) + " failed:\n" + "\n".join(lines[-20:]))


def main():
    if not os.path.exists(KICAD_CLI):
        sys.exit("Run this with the Python that ships with KiCad, so kicad-cli is next to it.")
    report = []
    total_after = {}

    work = tempfile.mkdtemp(prefix="fdi_fab_")
    try:
        in_worker("fills", os.path.join(work, "fills.json"))
        before = {(u, l): a for u, l, a in json.load(open(os.path.join(work, "fills.json")))}
        source = strip_groups(work)
        for name in BOARDS:
            in_worker("split", name, work, source)
            info = json.load(open(os.path.join(work, name + "_info.json")))
            pcb = info["pcb"]
            for u, l, a in info["fills"]:
                total_after[(u, l)] = total_after.get((u, l), 0) + a

            dest = os.path.join(OUT_DIR, name)
            if os.path.isdir(dest):
                shutil.rmtree(dest)
            os.makedirs(dest)

            gdir = os.path.join(work, name + "_gerbers")
            os.makedirs(gdir)
            run("pcb", "export", "gerbers", "--layers", GERBER_LAYERS, "--no-x2", "--subtract-soldermask",
                "-o", gdir + os.sep, pcb)
            run("pcb", "export", "drill", "--format", "excellon", "--drill-origin", "absolute",
                "--excellon-units", "mm", "--excellon-zeros-format", "decimal",
                "--excellon-oval-format", "alternate", "--excellon-separate-th",
                "--generate-map", "--map-format", "gerberx2", "-o", gdir + os.sep, pcb)
            for f in os.listdir(gdir):
                if f.endswith(".gbrjob"):
                    os.remove(os.path.join(gdir, f))
            with zipfile.ZipFile(os.path.join(dest, f"{name}_gerbers.zip"), "w", zipfile.ZIP_DEFLATED) as z:
                for f in sorted(os.listdir(gdir)):
                    info_z = zipfile.ZipInfo(f, date_time=(2026, 12, 21, 0, 0, 0))
                    info_z.compress_type = zipfile.ZIP_DEFLATED
                    with open(os.path.join(gdir, f), "rb") as fh:
                        z.writestr(info_z, fh.read())

            placed = write_cpl(name, info, work, os.path.join(dest, f"{name}_CPL_JLC.csv"))
            in_bom = write_bom(set(info["footprints"]), os.path.join(dest, f"{name}_BOM_JLC.csv"))
            missing = sorted(in_bom - placed)
            if missing:
                sys.exit(f"{name}: BOM parts with no placement: {missing}")

            drc = os.path.join(work, name + "_drc.json")
            run("pcb", "drc", "--format", "json", "--severity-error", "-o", drc, pcb)
            d = json.load(open(drc, encoding="utf-8"))
            errors = [v for v in d.get("violations", []) if v.get("severity") == "error"]
            unconnected = len(d.get("unconnected_items", []))
            box = info["box"]
            report.append(f"{name}: {box[2]-box[0]:.2f} x {box[3]-box[1]:.2f} mm, "
                          f"{len(in_bom)} placed parts, DRC errors {len(errors)}, "
                          f"unconnected items {unconnected}")
            if errors:
                kinds = sorted({e.get("type") for e in errors})
                sys.exit(f"{name}: {len(errors)} DRC errors after split: {kinds}")
    finally:
        shutil.rmtree(work, ignore_errors=True)

    for k, a in before.items():
        if abs(total_after.get(k, 0) - a) > 1e-6 * max(a, 1):
            sys.exit(f"zone fill area changed for {k}: {a} -> {total_after.get(k)}")
    print("\n".join(report))
    print("zone fills: every stored fill accounted for, none changed")


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--worker":
        worker(sys.argv[2:])
    else:
        main()
