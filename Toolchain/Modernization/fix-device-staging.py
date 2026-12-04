#!/usr/bin/env python3
"""V7.2 R2: device-only staging, with recoverable post-build failures.

Apply after restoring or preparing the original compiler sources. Do not
modify Swift/LLVM compilation flags, CMake caches, or the action ledger.
"""
import argparse
from pathlib import Path
import subprocess

MARKER = "# NYXIAN V72 R2 device staging"
NATIVE = r'''# NYXIAN V72 R2 device staging
is_ios_macho() {
    local metadata
    [[ -f "$1" ]] || return 1
    xcrun lipo -verify_arch arm64 "$1" >/dev/null 2>&1 || return 1
    metadata="$(xcrun vtool -show-build "$1" 2>/dev/null)" || return 1
    printf '%s\n' "$metadata" | grep -Eq '^[[:space:]]*platform[[:space:]]+IOS[[:space:]]*$' || return 1
    if printf '%s\n' "$metadata" | grep -E '^[[:space:]]*platform[[:space:]]+' | grep -Ev '^[[:space:]]*platform[[:space:]]+IOS[[:space:]]*$' >/dev/null; then
        return 1
    fi
}

normalize_ios_driver() {
    local root="$1" bin="$1/bin" name
    is_ios_macho "$bin/swift-frontend" || die "swift-frontend is not native iOS"
    # Upstream Swift explicitly supports swift/swiftc aliases to swift-frontend
    # when a standalone early Swift driver is unavailable for the target.
    # The macOS early driver and help tool must not ship inside the device app.
    for name in swift-driver swift-help; do
        if [[ -e "$bin/$name" || -L "$bin/$name" ]]; then
            if ! is_ios_macho "$bin/$name"; then
                rm -f "$bin/$name"
                log "excluded host-only $name from device staging"
            fi
        fi
    done
    for name in swift swiftc swift-legacy-driver swiftc-legacy-driver; do
        rm -f "$bin/$name"
        ln -s swift-frontend "$bin/$name"
    done
}

audit_ios_tools() {
    local root="$1" binary
    for binary in "$root"/bin/*; do
        [[ -f "$binary" ]] || { [[ ! -L "$binary" ]] || die "broken tool symlink: $binary"; continue; }
        if file -bL "$binary" | grep -q 'Mach-O'; then
            is_ios_macho "$binary" || die "non-iOS executable in device staging: $binary"
        fi
    done
    if [[ -d "$root/lib/swift/host/compiler" ]]; then
        while IFS= read -r binary; do
            is_ios_macho "$binary" || die "non-iOS compiler dylib: $binary"
        done < <(find "$root/lib/swift/host/compiler" -name '*.dylib' -print)
    fi
    log "device executable and compiler dylib platform audit passed"
}

'''

def replace_once(s, old, new):
    if s.count(old) != 1:
        raise RuntimeError("Unexpected V7.2 patch anchor: " + old[:100])
    return s.replace(old, new, 1)


def patch_wrapper(s):
    if MARKER in s:
        for required in ("normalize_ios_driver", "audit_ios_tools", "NYXIAN_POSTBUILD_MARKER"):
            if required not in s:
                raise RuntimeError("Partial R2 patch")
        return s
    # Record that Swift's build-script returned successfully, before staging.
    s = replace_once(s, "    copy_ios_install\n    verify_host",
        '    if [[ -n "${NYXIAN_POSTBUILD_MARKER:-}" ]]; then\n'
        '        printf "swift-driver-actions-complete\\n" > "$NYXIAN_POSTBUILD_MARKER"\n'
        '    fi\n    copy_ios_install\n    verify_host')
    # The merged toolchain is a macOS-host product, not a device deliverable.
    start = s.index('    local install_prefix=', s.index('copy_ios_install() {'))
    end = s.index('    if [[ -x "${swift_build}/bin/swiftc"', start)
    s = s[:start] + '''    local swift_build="${build_dir}/swift-iphoneos-arm64"
    local llvm_build="${build_dir}/llvm-iphoneos-arm64"

''' + s[end:]
    s = replace_once(s, '        materialize_required_symlinks "${SWIFT_INSTALL_DIR}"\n        log "assembled iOS Swift toolchain',
        '        normalize_ios_driver "${SWIFT_INSTALL_DIR}"\n'
        '        materialize_required_symlinks "${SWIFT_INSTALL_DIR}"\n'
        '        audit_ios_tools "${SWIFT_INSTALL_DIR}"\n'
        '        log "assembled iOS Swift toolchain')
    s = replace_once(s, "copy_ios_install() {", NATIVE + "copy_ios_install() {")
    return s


def patch_driver(s):
    if "postbuild-failed" in s:
        return s
    s = replace_once(s, '    status.unlink(missing_ok=True)\n    env = dict(os.environ,',
        '    status.unlink(missing_ok=True)\n'
        '    marker = status.with_name("postbuild-marker.txt")\n'
        '    marker.unlink(missing_ok=True)\n'
        '    env = dict(os.environ, NYXIAN_POSTBUILD_MARKER=str(marker),')
    s = replace_once(s, '    raise RuntimeError("Compiler failed with exit code %d; not a checkpoint" % code)',
        '''    if marker.is_file() and marker.read_text().strip() == "swift-driver-actions-complete":
        data = json.loads(ledger.read_text())
        if not data or data[-1] != "impl:merged-hosts-lipo":
            raise RuntimeError("Postbuild marker without complete expected action ledger")
        status.write_text(json.dumps({"reason": "postbuild-validation-failure",
                                      "completed_actions": len(data),
                                      "exit_code": code}, indent=2) + "\\n")
        print("NYXIAN: preserving completed compiler workspace after postbuild failure", flush=True)
        return "postbuild-failed"
    raise RuntimeError("Compiler failed with exit code %d; not a checkpoint" % code)''')
    return s


def apply(root, driver):
    wrapper = root / "Scripts/build-swift-toolchain.sh"
    old_wrapper, old_driver = wrapper.read_text(), driver.read_text()
    new_wrapper, new_driver = patch_wrapper(old_wrapper), patch_driver(old_driver)
    compile(new_driver, str(driver), "exec")
    subprocess.run(["bash", "-n"], input=new_wrapper, text=True, check=True)
    assert patch_wrapper(new_wrapper) == new_wrapper
    assert patch_driver(new_driver) == new_driver
    if new_wrapper != old_wrapper:
        wrapper.write_text(new_wrapper)
    if new_driver != old_driver:
        driver.write_text(new_driver)
    print("R2 staging/checkpoint patch applied; syntax and idempotence verified")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("root", type=Path)
    p.add_argument("driver", type=Path)
    a = p.parse_args()
    apply(a.root, a.driver)
