#!/usr/bin/env python3
"""Build the optional macOS menu bundle using a licensed Vectorworks 2026 SDK."""

import argparse
import os
from pathlib import Path
import platform
import plistlib
import subprocess
import tempfile


NAME = "VWMCPResourceManager"
HERE = Path(__file__).resolve().parent


def run(args, **kwargs):
    return subprocess.run([str(arg) for arg in args], check=True, **kwargs)


def build(sdk, output):
    sdk_lib = sdk / "SDKLib"
    headers = sdk_lib / "Include"
    libraries = sdk_lib / "LibMac" / "Release"
    vwr_builder = sdk_lib / "ToolsMac" / "BuildVWR" / "BuildVWR"
    for required in (headers / "VectorworksSDK.h", libraries / "libVWSDK.a", vwr_builder):
        if not required.is_file():
            raise SystemExit(f"Missing Vectorworks 2026 SDK component: {required}")
    if platform.system() != "Darwin" or platform.machine() not in ("arm64", "x86_64"):
        raise SystemExit("Build this bundle on the Mac that will run Vectorworks.")
    if output.exists():
        raise SystemExit(f"Output already exists: {output}")
    output.parent.mkdir(parents=True, exist_ok=True)

    clang = run(["xcrun", "--find", "clang++"], text=True, capture_output=True).stdout.strip()
    sysroot = run(["xcrun", "--sdk", "macosx", "--show-sdk-path"], text=True, capture_output=True).stdout.strip()
    includes = [headers / subdir for subdir in ("Kernel", "OnlyMac", "Interfaces", "VWMM", "")]
    with tempfile.TemporaryDirectory(prefix=".vwmcp-native-", dir=output.parent) as work:
        work = Path(work)
        bundle = work / output.name
        contents = bundle / "Contents"
        executable = contents / "MacOS" / NAME
        resources = contents / "Resources"
        executable.parent.mkdir(parents=True)
        resources.mkdir()
        with (contents / "Info.plist").open("wb") as plist:
            plistlib.dump({
                "CFBundleDevelopmentRegion": "en",
                "CFBundleExecutable": NAME,
                "CFBundleIdentifier": "org.vwmcp.resourcemanager",
                "CFBundleInfoDictionaryVersion": "6.0",
                "CFBundlePackageType": "BNDL",
                "CFBundleSignature": "VW12",
                "CFBundleVersion": "1.0",
                "CSResourcesFileMapped": True,
            }, plist)
        obj = work / "ResourceManager.o"
        target = ["-arch", platform.machine(), "-isysroot", sysroot, "-mmacosx-version-min=14.0"]
        run([clang, *target, "-std=c++20", "-x", "objective-c++", "-DRELEASE_BLD",
             *[f"-I{directory}" for directory in includes],
             "-c", HERE / "ResourceManager.cpp", "-o", obj])
        run([clang, *target, "-bundle", obj, libraries / "libVWSDK.a",
             "-F" + str(libraries), "-framework", "VWMM",
             "-framework", "Carbon", "-framework", "Cocoa",
             "-o", executable])
        input_vwr = work / f"{NAME}.vwr"
        strings = input_vwr / "Strings" / "ResourceManager.vwstrings"
        strings.parent.mkdir(parents=True)
        strings.write_text(
            '"title" = "MCP Resource Manager";\n'
            '"category" = "MCP";\n'
            '"help" = "Run a search or download in the Vectorworks resource catalog.";\n',
            encoding="utf-16",
        )
        run([vwr_builder], env={
            **os.environ,
            "VWR_INPUT": str(input_vwr),
            "VWR_OUTPUT": str(resources / input_vwr.name),
            "VWR_MODE": "Release",
        })
        packed = resources / input_vwr.name
        if not packed.is_file() and not (packed / "Strings" / strings.name).is_file():
            raise SystemExit("The SDK resource packer did not produce the menu strings.")
        run(["codesign", "--sign", "-", bundle])
        bundle.rename(output)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sdk", type=Path, required=True, help="Path to the SDK2026 directory")
    parser.add_argument("--output", type=Path, required=True, help="New .vwlibrary bundle path")
    args = parser.parse_args()
    if args.output.suffix != ".vwlibrary":
        parser.error("--output must end in .vwlibrary")
    build(args.sdk.resolve(), args.output.resolve())


if __name__ == "__main__":
    main()
