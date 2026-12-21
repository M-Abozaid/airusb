import sys
import numpy as np
ref = np.fromfile(sys.argv[1], dtype="<i2")
out = np.fromfile(sys.argv[2], dtype="<i2")
# The receiver pads with silence: align on the first non-zero sample of each.
r0 = np.nonzero(ref)[0][0]
nz = np.nonzero(out)[0]
assert len(nz), "receiver produced only silence"
start = nz[0] - r0
assert start >= 0
n = len(ref)
assert len(out) - start >= n, "receiver stopped before the last reference sample"
mism = np.count_nonzero(out[start:start + n] != ref[:n])
print(f"output {len(out)//2} frames, audio starts at frame {start//2}; compared {n//2} frames, mismatching samples: {mism} ({100.0*mism/max(n,1):.2f}%)")
sys.exit(0 if mism == 0 else 1)
