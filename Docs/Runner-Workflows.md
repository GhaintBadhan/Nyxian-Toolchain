# Nyxian public runner

Use the default `main` branch for manual workflows. `Build Nyxian compiler frameworks` is pinned to the private R3 producer housekeeping commit de9167d2bb9f07cdc21e73b1e0acae724d0c729cd322b4aedecf1df1ed347977; it changes only the branch gate of the successful R3 recipe. All private source, compiler output and diagnostics remain in the private Nyxian-Extended repository. The current device-tested binaries are not replaced by housekeeping. `Prepare iOS SDK (27.2)` and `Public macOS runner preflight` remain available.

The LLVM compiler producer now lives in LLVM-On-iOS_Extended. Obsolete V7.2 compiler and transfer workflows, and V7.4 promotion workflows, are retired from the active list. Their original content is in Git history at f94b95d366b937755114449a6d1aa9d3df01fb87.

## Retired workflows

- .github/workflows/build-cleanup-toolchain.yml
- .github/workflows/build-modernized-toolchain.yml
- .github/workflows/prepare-r5-transfer.yml
- .github/workflows/promote-v74-r3-source.yml
