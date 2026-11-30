"""Build the offline BLT macOS universal application and Windows x64 executable."""
import argparse
import os
from pathlib import Path
import plistlib
import stat
import struct
import subprocess
import tempfile
import zipfile

REPO = Path(__file__).resolve().parents[1]


def compile_for(go, system, arch, target):
    flags = "-s -w" + (" -H=windowsgui" if system == "windows" else "")
    subprocess.run([go, "build", "-trimpath", "-ldflags", flags, "-o", str(target),
                    "standalone.go"], cwd=REPO, check=True,
                   env={**os.environ, "CGO_ENABLED": "0", "GOOS": system, "GOARCH": arch})


def universal(slices):
    # Fat Mach-O header; preserve the Go linker's per-architecture signatures.
    result = bytearray(struct.pack(">II", 0xcafebabe, len(slices)) + bytes(20 * len(slices)))
    for i, code in enumerate(slices):
        magic, cpu, subtype = struct.unpack_from("<III", code)
        if magic != 0xfeedfacf:
            raise ValueError("Expected a 64-bit Mach-O binary")
        result.extend(bytes(-len(result) % (1 << 14)))
        struct.pack_into(">IIIII", result, 8 + 20 * i, cpu, subtype, len(result), len(code), 14)
        result.extend(code)
    return result


def build(go, out):
    out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as work:
        temp = Path(work)
        for arch in ("arm64", "amd64"):
            compile_for(go, "darwin", arch, temp / arch)
        info = dict(CFBundleName="BLT", CFBundleDisplayName="BLT", CFBundleExecutable="BLT",
                    CFBundleIdentifier="io.github.michinorishimoji.blt", CFBundlePackageType="APPL",
                    CFBundleVersion="1", CFBundleShortVersionString="1.0", LSUIElement=True)
        with zipfile.ZipFile(out / "BLT-macOS.zip", "w", zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("BLT.app/Contents/Info.plist", plistlib.dumps(info))
            binary = zipfile.ZipInfo("BLT.app/Contents/MacOS/BLT")
            binary.create_system = 3
            binary.external_attr = (stat.S_IFREG | 0o755) << 16
            archive.writestr(binary, universal([(temp / a).read_bytes() for a in ("arm64", "amd64")]),
                             compress_type=zipfile.ZIP_DEFLATED)
        compile_for(go, "windows", "amd64", temp / "BLT.exe")
        with zipfile.ZipFile(out / "BLT-Windows-x64.zip", "w", zipfile.ZIP_DEFLATED) as archive:
            archive.write(temp / "BLT.exe", "BLT.exe")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("--go", default="go")
    args = parser.parse_args()
    build(args.go, args.out)
