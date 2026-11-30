#!/usr/bin/env python3
"""make_example_template.py -- generate a SYNTHETIC template PPTX at run time.

Skill resources are text-only, so the mock template (a deck carrying a distinctive
theme: wine-red accent palette + Georgia/serif fonts) is produced by this script
instead of being shipped as a binary. It builds a one-slide deck with the skill's
own stdlib builder and then rewrites the theme part inside the package.

Usage:
  python3 make_example_template.py --skill-dir /skills/weekly-skill \
      --work DIR --out DIR/template.example.pptx
"""
import argparse
import json
import os
import re
import subprocess
import sys
import zipfile

THEME_COLORS = {  # distinctive SYNTHETIC theme: wine-red accents
    "dk1": "222222", "lt1": "FFFFFF", "dk2": "5C1A24", "lt2": "F7F0EC",
    "accent1": "8A2D3B", "accent2": "B5651D", "accent3": "4F6F52",
    "accent4": "7A5195", "accent5": "2F5D62", "accent6": "8A8A8A",
}
LATIN, EA = "Georgia", "SimSun"


def rewrite_theme(pptx_path):
    with zipfile.ZipFile(pptx_path) as z:
        items = {n: z.read(n) for n in z.namelist()}
    theme_parts = [n for n in items if re.fullmatch(r"ppt/theme/theme\d+\.xml", n)]
    if not theme_parts:
        raise SystemExit("no theme part found")
    part = sorted(theme_parts)[0]
    txt = items[part].decode("utf-8")
    for slot, hexv in THEME_COLORS.items():
        txt = re.sub(rf'(<a:{slot}><a:srgbClr val=")[0-9A-Fa-f]{{6}}("/></a:{slot}>)',
                     rf"\g<1>{hexv}\g<2>", txt)
    txt = re.sub(r'<a:latin typeface="[^"]*"/>', f'<a:latin typeface="{LATIN}"/>', txt)
    txt = re.sub(r'<a:ea typeface="[^"]*"/>', f'<a:ea typeface="{EA}"/>', txt)
    items[part] = txt.encode("utf-8")
    with zipfile.ZipFile(pptx_path, "w", zipfile.ZIP_DEFLATED) as z:
        for n, data in items.items():
            z.writestr(n, data)
    return part


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--skill-dir", required=True)
    ap.add_argument("--work", required=True)
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    os.makedirs(args.work, exist_ok=True)
    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    seed = {"meta": {"title": "SYNTHETIC TEMPLATE (demo only)"},
            "slides": [{"seq": 1, "role": "title", "title": "SYNTHETIC TEMPLATE",
                        "subtitle": "demo only, not a formal case", "notes": "seed slide"}]}
    seed_path = os.path.join(args.work, "_template_seed.ledger.json")
    with open(seed_path, "w", encoding="utf-8") as fh:
        json.dump(seed, fh, ensure_ascii=False)
    builder = os.path.join(args.skill_dir, "scripts", "pptx_build.py")
    style = os.path.join(args.skill_dir, "styles", "academic_light.json")
    rc = subprocess.call([sys.executable, builder, "--ledger", seed_path,
                          "--style", style, "--out", args.out])
    if rc != 0:
        raise SystemExit(f"seed build failed (rc={rc})")
    part = rewrite_theme(args.out)
    os.remove(seed_path)
    print(f"OK: wrote {args.out} (theme {part} rewritten: wine-red accents, "
          f"{LATIN}/{EA})")


if __name__ == "__main__":
    main()
