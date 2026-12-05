#!/usr/bin/env python3
"""Inspect copied TV libraries without loading or calling Samsung native code."""

import argparse
import hashlib
import json
from pathlib import Path
import re
import sys

try:
    from elftools.common.exceptions import ELFError
    from elftools.elf.elffile import ELFFile
except ImportError:
    sys.exit("Install pyelftools in a virtual environment (see tools/README.md).")


PREFIXES = ("ppi_ve_", "ve_", "cs_ve_")
OPERATIONS = ("get_rgb_measure_condition", "set_rgb_measure_position",
              "get_rgb_measure_pixel")
RELATED = re.compile(r"rgb|measure|capture", re.IGNORECASE)


def inspect_library(path):
    report = {"file": str(path), "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
    with path.open("rb") as stream:
        elf = ELFFile(stream)
        report.update(elf_class=elf.elfclass, machine=elf["e_machine"],
                      little_endian=elf.little_endian, elf_type=elf["e_type"])
        if elf["e_type"] != "ET_DYN":
            raise ValueError("expected an ELF shared object (ET_DYN)")

        tables = [section for section in elf.iter_sections()
                  if section["sh_type"] == "SHT_DYNSYM"]
        if not tables:
            # A stripped section table is not proof of missing runtime exports.
            raise ValueError("no dynamic symbol section; export inspection is inconclusive")

        exports = {}
        for table in tables:
            for symbol in table.iter_symbols():
                if (symbol["st_shndx"] == "SHN_UNDEF"
                        or symbol["st_info"]["bind"] not in ("STB_GLOBAL", "STB_WEAK")
                        or symbol["st_other"]["visibility"] not in ("STV_DEFAULT", "STV_PROTECTED")):
                    continue
                if RELATED.search(symbol.name):
                    exports[symbol.name] = {
                        "name": symbol.name,
                        "type": symbol["st_info"]["type"],
                        "binding": symbol["st_info"]["bind"],
                        "visibility": symbol["st_other"]["visibility"],
                    }

        report["related_defined_exports"] = [exports[name] for name in sorted(exports)]
        report["known_names"] = {
            operation: [prefix + operation for prefix in PREFIXES
                        if prefix + operation in exports]
            for operation in OPERATIONS
        }
        report["needed_libraries"] = sorted({
            tag.needed
            for segment in elf.iter_segments() if segment["p_type"] == "PT_DYNAMIC"
            for tag in segment.iter_tags() if tag.entry.d_tag == "DT_NEEDED"
        })
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("libraries", nargs="+", type=Path, help="local ELF .so files copied from the TV")
    args = parser.parse_args()
    reports = []
    failed = False
    for path in args.libraries:
        try:
            reports.append(inspect_library(path))
        except (OSError, ELFError, ValueError) as error:
            failed = True
            reports.append({"file": str(path), "error": str(error)})
    print(json.dumps({
        "note": "Static file inspection only. Export names do not establish ABI compatibility, "
                "successful loading in a TV service, or hardware capture support. "
                "Missing names in one file do not rule out exports in its dependencies.",
        "libraries": reports,
    }, indent=2))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
