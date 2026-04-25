import json
import numpy as np
import os
# --- mounting alignment ---
class Alignment:
    """ICM->BNO rotation matrix. Defaults to identity."""
    def __init__(self, ALIGN_FILE):
        self.R = np.eye(3)
        if os.path.exists(ALIGN_FILE):
            try:
                data = json.load(open(ALIGN_FILE))
                self.R = np.array(data["align_matrix"], dtype=float)
                assert self.R.shape == (3,3)
                print(f"[INFO] mounting alignment loaded from {ALIGN_FILE}")
            except Exception as e:
                print(f"[WARN] couldn't load alignment ({e}), using identity")
        else:
            print(f"[INFO] no {ALIGN_FILE} found, assuming sensors are co-aligned")

    def apply(self, gx, gy, gz):
        v = self.R @ np.array([gx, gy, gz])
        return float(v[0]), float(v[1]), float(v[2])
