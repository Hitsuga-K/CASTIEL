"""Fetch verified corresponding Qt/PySide source archives for a release asset set."""
import argparse
from pathlib import Path
from build_windows import Artifact, obtain

SOURCES = {
    "qt-everywhere-src-6.12.1.tar.xz": Artifact(
        "https://download.qt.io/official_releases/qt/6.12/6.12.1/single/qt-everywhere-src-6.12.1.tar.xz",
        "cedb7a6dd4aec5d1c9d03df46028a523c9a274869528a6f3041667f47d14966f", 444372928),
    "pyside-setup-everywhere-src-6.12.1.tar.xz": Artifact(
        "https://download.qt.io/official_releases/QtForPython/pyside6/PySide6-6.12.1-src/pyside-setup-everywhere-src-6.12.1.tar.xz",
        "0aa1cc6fccad1a3d326c01a793597d2c7cc9c81a9da2c2dd37e5d0bab04f2300", 18260624),
}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination",type=Path)
    args=parser.parse_args()
    args.destination.mkdir(parents=True,exist_ok=True)
    for name, artifact in SOURCES.items():
        obtain(artifact,args.destination/name)
    (args.destination/"QT_SOURCE_SHA256.txt").write_text(
        "".join(f"{artifact.sha256}  {name}\n" for name,artifact in SOURCES.items()),encoding="ascii")


if __name__=="__main__":
    main()
