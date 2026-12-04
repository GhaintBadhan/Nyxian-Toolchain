#!/usr/bin/env python3
"""Prepare a source-only, coordinated Swift 6.4.2 / LLVM 21.1.6 candidate.

Run against a fresh LLVM-On-iOS workspace after its upstream fetch phase.
No compilation, release publication, or mutation of the verified toolchain.
"""
import argparse
import json
from pathlib import Path
import subprocess

RELEASE = "swift-6.4.2-RELEASE"
WRAPPER = "5c2e215abf1f82fd3cfabba89d45b72e0b6bd8b9"
LOCK = {
    "swift": "83eb12448e4323abbf81b0153dced2faff02d22f",
    "llvm-project": "fb5f84d903a3b4e7aea15cd5666598a46f56c833",
    "swift-syntax": "050f1a346fbbac0ca2cfb15a95274f7bd1cf0ccf",
    "cmark": "924936d0427cb25a61169739a7660230bffa6ea6",
}


def exact(text, old, new, label):
    if text.count(old) != 1:
        raise RuntimeError(f"Unexpected source anchor: {label}")
    return text.replace(old, new, 1)


def replacements():
    """Return all edits as path: [(expected text, replacement)]."""
    return {
        "Makefile": [
            ("ROOT := $(PWD)", "ROOT := $(CURDIR)"),
            ("SWIFT_BRANCH ?= swift-6.4.0-RELEASE", f"SWIFT_BRANCH ?= {RELEASE}"),
            ("$(wildcard $(ROOT)/build/LLVMClangSwift_iphoneos/cmark-iphoneos-arm64/src/libcmark-gfm.a)",
             "$(ROOT)/build/LLVMClangSwift_iphoneos/cmark-iphoneos-arm64/src/libcmark-gfm.a"),
            ("$(wildcard $(ROOT)/build/LLVMClangSwift_iphoneos/cmark-iphoneos-arm64/extensions/libcmark-gfm-extensions.a)",
             "$(ROOT)/build/LLVMClangSwift_iphoneos/cmark-iphoneos-arm64/extensions/libcmark-gfm-extensions.a"),
        ],
        "Scripts/build-swift-toolchain.sh": [
            ('SWIFT_BRANCH="${SWIFT_BRANCH:-swift-6.3-RELEASE}"',
             'SWIFT_BRANCH="${SWIFT_BRANCH:-swift-6.4.2-RELEASE}"'),
            ('IOS_DEPLOYMENT_TARGET="${IOS_DEPLOYMENT_TARGET:-14.0}"',
             'IOS_DEPLOYMENT_TARGET="${IOS_DEPLOYMENT_TARGET:-16.0}"'),
            ('    log "toolchain shape is valid"',
             '''    require_tool xcrun
    # Staging paths alone do not identify the target platform. Reject host tools.
    local name binary metadata
    for name in swiftc swift-frontend clang; do
        binary="${SWIFT_INSTALL_DIR}/bin/$name"
        [[ -x "$binary" ]] || die "missing native compiler: $binary"
        xcrun lipo -verify_arch arm64 "$binary" || die "wrong architecture: $binary"
        metadata="$(xcrun vtool -show-build "$binary")" || die "no Mach-O build metadata: $binary"
        printf '%s\\n' "$metadata"
        printf '%s\\n' "$metadata" | grep -Eq '^[[:space:]]*platform[[:space:]]+IOS[[:space:]]*$' \\
            || die "not an iOS device compiler: $binary"
    done
    log "toolchain shape and native iOS compiler architecture verified"'''),
        ],
        "Scripts/swift-ios-toolchain-presets.ini": [
            ("extra-cmake-options=\n",
             "extra-cmake-options=\n    -DBUILTINS_arm64-apple-darwin_COMPILER_RT_FORCE_BUILD_BAREMETAL_MACHO_BUILTINS_ARCHS:STRING=\n"),
        ],
        "llvm-project/compiler-rt/lib/builtins/CMakeLists.txt": [
            ("  add_subdirectory(macho_embedded)",
             "  # Nyxian native iOS profile: omit standalone bare-metal Mach-O archives."),
        ],
        "llvm-project/llvm/cmake/modules/LLVMExternalProjectUtils.cmake": [
            ("    if(CLANG_IN_TOOLCHAIN AND TARGET LLVMgold)\n      list(APPEND ARG_DEPENDS LLVMgold)\n    endif()",
             "    if(CLANG_IN_TOOLCHAIN AND TARGET LLVMgold)\n      list(APPEND ARG_DEPENDS LLVMgold)\n    endif()\n"
             "    # Nyxian: wait for the native Darwin LTO plugin before linking runtimes.\n"
             "    if(APPLE AND CLANG_IN_TOOLCHAIN AND TARGET LTO)\n      list(APPEND ARG_DEPENDS LTO)\n    endif()"),
        ],
    }


def prepare(root, check_only=False):
    # Read and validate every anchor before writing any file.
    result = {}
    for name, edits in replacements().items():
        path = root / name
        text = path.read_text()
        for old, new in edits:
            text = exact(text, old, new, name)
        result[name] = text

    preset = result["Scripts/swift-ios-toolchain-presets.ini"]
    for required in (
        "cross-compile-hosts=iphoneos-arm64", "darwin-deployment-version-ios=16.0",
        "-DCLANG_ENABLE_CLANGD:BOOL=OFF", "-DSWIFT_BUILD_SOURCEKIT:BOOL=FALSE",
        "host-target=macosx-arm64",
    ):
        if required not in preset:
            raise RuntimeError(f"Unexpected native profile: {required}")

    # The upstream make swift target owns the Mach-O compatibility patch.
    # Confirm its anchor exists; never repeat the transform here.
    lld = (root / "llvm-project/lld/MachO/InputFiles.cpp").read_text()
    for marker in ("// Swift LLVM fork downstream change start",
                   "// Swift LLVM fork downstream change end"):
        if lld.count(marker) != 1:
            raise RuntimeError(f"Unexpected LLD compatibility anchor: {marker}")

    if not check_only:
        for name, text in result.items():
            (root / name).write_text(text)
    return sorted(result)


def verify_checkout(root):
    def head(path):
        return subprocess.check_output(["git", "-C", str(path), "rev-parse", "HEAD"],
                                       text=True).strip()
    if head(root) != WRAPPER:
        raise RuntimeError("Wrong LLVM-On-iOS wrapper revision")
    for directory, sha in LOCK.items():
        if head(root / directory) != sha:
            raise RuntimeError(f"Wrong coordinated release revision: {directory}")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("root", type=Path)
    p.add_argument("--check-only", action="store_true")
    args = p.parse_args()
    verify_checkout(args.root)
    print(json.dumps({"release": RELEASE, "source_revisions": LOCK,
                      "files": prepare(args.root, args.check_only),
                      "check_only": args.check_only}, indent=2))
