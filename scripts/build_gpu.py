"""Build the optional local Metal bridge; never compiled during app startup."""
import argparse
import platform
from pathlib import Path
from desktop.version import MACOS_MINIMUM_VERSION
import subprocess
import sys

ROOT=Path(__file__).resolve().parents[1]


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--output',type=Path,required=True);args=parser.parse_args()
    if sys.platform!='darwin':parser.error('The Metal bridge builds only on macOS; other platforms keep CPU fallback.')
    output=args.output.resolve()
    if output.exists():parser.error('Choose a new output; existing binaries are not overwritten.')
    output.parent.mkdir(parents=True,exist_ok=True)
    subprocess.run(['xcrun','clang++','-arch',platform.machine(),'-std=c++17','-mmacosx-version-min='+MACOS_MINIMUM_VERSION,'-O2','-fobjc-arc','-dynamiclib','-framework','Foundation','-framework','Metal',
                    str(ROOT/'native/atlas_metal/atlas_metal.mm'),'-o',str(output)],check=True)
    print(output)

if __name__=='__main__':main()
