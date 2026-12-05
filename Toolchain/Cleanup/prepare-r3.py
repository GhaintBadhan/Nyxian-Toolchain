#!/usr/bin/env python3
"""R3 incremental Swift cleanup; preserve the validated R2 workspace.

Only explicit source anchors are edited. Keep LLVM and cmark actions and every
Ninja build directory; replay Swift actions to rebuild changed dependencies.
The marker makes subsequent R3 checkpoint restoration idempotent.
"""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess

EDITS = [
  [
    "lib/SILOptimizer/Utils/ConstExpr.cpp",
    "          assert(0 && \"Unknown case\");\n        case BuiltinValueKind::Trunc:",
    "          assert(0 && \"Unknown case\");\n          [[fallthrough]]; // Preserve the existing release-build path.\n        case BuiltinValueKind::Trunc:"
  ],
  [
    "lib/SIL/IR/SILConstants.cpp",
    "    assert(0 && \"cloning this representation kind is not supported\");\n    case RK_Enum:",
    "    assert(0 && \"cloning this representation kind is not supported\");\n    [[fallthrough]]; // Preserve the existing release-build path.\n  case RK_Enum:"
  ],
  [
    "lib/IRGen/GenDecl.cpp",
    "    assert(false && \"package decl context kind should not have been reached\");\n  case DeclContextKind::FileUnit:",
    "    assert(false && \"package decl context kind should not have been reached\");\n    [[fallthrough]]; // Preserve the existing release-build path.\n  case DeclContextKind::FileUnit:"
  ],
  [
    "lib/AST/ConformanceLookupTable.cpp",
    "            auto kp = proto->getKnownProtocolKind();",
    "            [[maybe_unused]] auto kp = proto->getKnownProtocolKind();"
  ],
  [
    "lib/AST/Decl.cpp",
    "    auto *const oldE = defaultInfo->DefaultArg.dyn_cast<Expr *>();",
    "    [[maybe_unused]] auto *const oldE = defaultInfo->DefaultArg.dyn_cast<Expr *>();"
  ],
  [
    "lib/AST/AvailabilityScopeBuilder.cpp",
    "    if (auto *declContext = dyn_cast<DeclContext>(decl)) {\n      assert(DeclContextStack.back() == declContext);",
    "    if ([[maybe_unused]] auto *declContext = dyn_cast<DeclContext>(decl)) {\n      assert(DeclContextStack.back() == declContext);"
  ],
  [
    "lib/Localization/LocalizationFormat.cpp",
    "      bool isValid = false;\n      // Look for",
    "      [[maybe_unused]] bool isValid = false;\n      // Look for"
  ],
  [
    "lib/Basic/Version.cpp",
    "static void printFullRevisionString(raw_ostream &out) {",
    "[[maybe_unused]] static void printFullRevisionString(raw_ostream &out) {"
  ],
  [
    "lib/SILOptimizer/Analysis/ColdBlockInfo.cpp",
    "static StringRef toString(ColdBlockInfo::State::Temperature t) {",
    "[[maybe_unused]] static StringRef toString(ColdBlockInfo::State::Temperature t) {"
  ],
  [
    "stdlib/toolchain/CMakeLists.txt",
    "if(SWIFT_STDLIB_SUPPORT_BACK_DEPLOYMENT)\n  add_subdirectory(legacy_layouts)",
    "if(SWIFT_STDLIB_SUPPORT_BACK_DEPLOYMENT)\n  # Nyxian R3: the build host and native compiler are both ARM64.\n  # Restrict only the toolchain compatibility-library subdirectory.\n  # Do not change LLVM target backends or iOS/watchOS/tvOS architectures.\n  if(NOT SWIFT_HOST_VARIANT_ARCH STREQUAL \"arm64\")\n    message(FATAL_ERROR \"Nyxian ARM64 compatibility profile requires an ARM64 host variant\")\n  endif()\n  list(REMOVE_ITEM SWIFT_SDK_OSX_ARCHITECTURES \"x86_64\")\n  list(REMOVE_ITEM SWIFT_SDK_OSX_MODULE_ARCHITECTURES \"x86_64\")\n  add_subdirectory(legacy_layouts)"
  ]
]
PREFIX = [
    "product:macosx-arm64:earlyswiftdriver",
    "product:macosx-arm64:cmark",
    "product:macosx-arm64:llvm",
    "product:iphoneos-arm64:earlyswiftdriver",
    "product:iphoneos-arm64:cmark",
    "product:iphoneos-arm64:llvm",
]
ACTIONS = PREFIX + [
    "impl:macosx-arm64-swift-build",
    "impl:iphoneos-arm64-swift-build",
    "impl:macosx-arm64-swift-test",
    "impl:iphoneos-arm64-swift-test",
    "impl:macosx-arm64-swift-install",
    "impl:iphoneos-arm64-swift-install",
    "impl:merged-hosts-lipo-core",
    "impl:macosx-arm64-extractsymbols",
    "impl:iphoneos-arm64-extractsymbols",
    "impl:macosx-arm64-package",
    "impl:iphoneos-arm64-package",
    "impl:merged-hosts-lipo",
]

def apply(root):
    swift = root / "swift"
    head = subprocess.check_output(["git", "-C", str(swift), "rev-parse", "HEAD"], text=True).strip()
    if head != "83eb12448e4323abbf81b0153dced2faff02d22f":
        raise RuntimeError("R3 requires the pinned Swift 6.4.2 source revision")
    ledger = root / ".nyxian-checkpoint/actions.json"
    marker = root / ".nyxian-checkpoint/r3-cleanup.json"
    identity = hashlib.sha256(json.dumps(EDITS, sort_keys=True).encode()).hexdigest()
    actions = json.loads(ledger.read_text())
    resumed = marker.exists()
    if resumed:
        if json.loads(marker.read_text()) != {"patch_sha256": identity}:
            raise RuntimeError("R3 patch identity mismatch")
        if len(actions) < len(PREFIX) or actions != ACTIONS[:len(actions)]:
            raise RuntimeError("Unexpected R3 action sequence")
    elif actions != ACTIONS:
        raise RuntimeError("R3 migration requires a complete R2 action ledger")
    # Validate every original anchor and build cache before modifying anything.
    changed = {}
    for name, old, new in EDITS:
        path = swift / name
        source = path.read_text()
        if resumed:
            if source.count(new) != 1:
                raise RuntimeError("Restored R3 source differs: " + name)
        else:
            if source.count(old) != 1 or new in source:
                raise RuntimeError("Unexpected R2 source anchor: " + name)
            changed[path] = source.replace(old, new, 1)
    for target in ("swift-macosx-arm64", "swift-iphoneos-arm64",
                   "llvm-macosx-arm64", "llvm-iphoneos-arm64"):
        build = root / "build/LLVMClangSwift_iphoneos" / target
        if not (build / "build.ninja").is_file() or not (build / "CMakeCache.txt").is_file():
            raise RuntimeError("Missing reusable Ninja/CMake workspace: " + target)
    if resumed:
        print("R3 source and action ledger verified; no replay reset")
        return
    for path, source in changed.items():
        path.write_text(source)
    # Retain completed LLVM/cmark actions; let Ninja determine Swift rebuilds.
    tmp = ledger.with_suffix(".r3.tmp")
    tmp.write_text(json.dumps(PREFIX, indent=2) + "\n")
    tmp.replace(ledger)
    (root / ".SwiftToolchain-iphoneos").unlink(missing_ok=True)
    marker.write_text(json.dumps({"patch_sha256": identity}, indent=2) + "\n")
    print(f"R3 applied {len(changed)} exact source edits; retained six dependency actions and all build caches")

if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("root", type=Path)
    apply(p.parse_args().root)
