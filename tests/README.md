# Test migration pending

The existing test files were inherited from the predecessor workflow. Their
configuration fixtures and source-specific expectations are not valid acceptance
criteria for the Paul `sinq9` branch. They have not been run for this branch.

The next work stage replaces those fixtures and adds source-to-compiled-program,
readout-calibration, dummy-assembly, and result-correlation checks against the
pinned `configs/qibolab/source/` files. Until that stage finishes, a green or red
result from the inherited suite does not establish whether this branch is ready
for hardware.
