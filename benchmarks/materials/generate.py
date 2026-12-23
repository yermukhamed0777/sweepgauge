"""Create the four millimetre STEP envelopes for the in-situ shutter study."""

import argparse
from pathlib import Path

from sweepgauge.examples import write_shutter_geometry


def generate(folder: Path) -> None:
    write_shutter_geometry(folder)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=Path(__file__).parent / "insitu_shutter")
    generate(parser.parse_args().out)
