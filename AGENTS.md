---
description: Require runtime/functional verification of code changes before reporting completion.
---

# Verification Before Completion

- **Never rely on syntax checks alone** (`py_compile`, linting, or type checks) before telling the user a change is done.
- **Always run a real verification step** after your final edit:
  - **Python / PyQt UI (`pc_controller/`, `pi_control_center/`):** Run `py_compile` *and* execute a runtime smoke test that imports and instantiates the modified classes/windows (e.g., `SwamnControlCenter()`) or exercises the modified functions.
  - **Firmware / Arduino (`arduino_sketches/`):** Compile/build the affected sketch or run available verification checks when tools are present; if hardware-only, explicitly state what was and was not verified.
- **Only report a task as done** after observing the verification pass on the final edited code. If a runtime check cannot be run, explicitly state the gap instead of claiming it works.
