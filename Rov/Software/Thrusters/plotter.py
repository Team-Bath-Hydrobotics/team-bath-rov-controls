# --- plot ---
import csv
import numpy as np

class Plotter:
    def __init__(self, BNO_RATE_HZ, ICM_RATE_HZ, MAG_CAL_MIN, WATCHDOG_DEG):
        self.BNO_RATE_HZ = BNO_RATE_HZ
        self.ICM_RATE_HZ = ICM_RATE_HZ
        self.MAG_CAL_MIN = MAG_CAL_MIN
        self.WATCHDOG_DEG = WATCHDOG_DEG

    import csv
import numpy as np


# ── Colour palette ────────────────────────────────────────────────────────────
COLOURS = {
    "bno":      "#00e5ff",
    "eskf":     "#a259ff",
    "error":    "#ff4444",
    "bias":     "#ff9800",
    "linear":   "#00e676",
    "angular":  "#ff6d00",
    "mag":      "#ffdd44",
    "depth_raw":"#666688",
    "depth_kf": "#00e5ff",
    "vz":       "#a259ff",
    "bg":       "#1a1d27",
    "grid":     "#2a2a3a",
    "spine":    "#333344",
}

AXES_LABELS  = ["Roll", "Pitch", "Yaw"]
AXES_LETTERS = ["x",    "y",    "z"]


class Plotter:
    def __init__(self, BNO_RATE_HZ, ICM_RATE_HZ, MAG_CAL_MIN, WATCHDOG_DEG):
        self.BNO_RATE_HZ  = BNO_RATE_HZ
        self.ICM_RATE_HZ  = ICM_RATE_HZ
        self.MAG_CAL_MIN  = MAG_CAL_MIN
        self.WATCHDOG_DEG = WATCHDOG_DEG

    # ── Public entry point ────────────────────────────────────────────────────
    def make_plot(self, csv_path, out_path):
        try:
            import matplotlib.pyplot as plt
            import matplotlib.gridspec as gridspec
        except ImportError:
            print("[WARN] matplotlib not found, skipping plot")
            return

        data = self._load_csv(csv_path)
        if data is None:
            return

        has_sv    = "sv_vx"  in data
        has_depth = "depth_m" in data
        ncols     = 3 if has_sv else 2
        nrows     = 3 + 1 + (1 if has_depth else 0)  # 3 attitude + 1 diag + optional depth

        fig, gs = self._make_figure(plt, gridspec, nrows, ncols)
        ts = data["timestamp_s"]

        self._plot_attitude_rows(fig, gs, ts, data, has_sv, ncols)
        self._plot_diagnostics_row(fig, gs, ts, data, ncols)

        if has_depth:
            self._plot_depth_row(fig, gs, ts, data, ncols)

        self._add_titles(fig, has_sv, has_depth)

        plt.savefig(out_path, dpi=150, bbox_inches="tight",
                    facecolor=fig.get_facecolor())
        plt.close()
        print(f"[OK] plot saved to {out_path}")

    # ── Data loading ──────────────────────────────────────────────────────────
    def _load_csv(self, csv_path):
        rows = list(csv.DictReader(open(csv_path)))
        if len(rows) < 2:
            return None

        def col(name):
            return np.array([float(r[name]) for r in rows])

        keys = rows[0].keys()
        data = {k: col(k) for k in keys}
        return data

    # ── Figure / layout ───────────────────────────────────────────────────────
    def _make_figure(self, plt, gridspec, nrows, ncols):
        fig = plt.figure(figsize=(6 * ncols, 4 * nrows - 1))
        fig.patch.set_facecolor("#0f1117")
        gs = gridspec.GridSpec(nrows, ncols, figure=fig, hspace=0.55, wspace=0.32)
        return fig, gs

    # ── Shared axis styling ───────────────────────────────────────────────────
    def _style_ax(self, ax, title, ylabel="deg"):
        ax.set_facecolor(COLOURS["bg"])
        ax.tick_params(colors="#aaa", labelsize=8)
        ax.set_title(title, color="white", fontsize=9, pad=5)
        ax.set_xlabel("time (s)", color="#aaa", fontsize=8)
        ax.set_ylabel(ylabel, color="#aaa", fontsize=8)
        ax.grid(True, color=COLOURS["grid"], lw=0.5, ls="--")
        for sp in ax.spines.values():
            sp.set_edgecolor(COLOURS["spine"])

    def _legend(self, ax):
        ax.legend(fontsize=7, facecolor=COLOURS["bg"],
                  edgecolor="#444", labelcolor="white")

    def _merged_legend(self, ax, ax_twin):
        h1, l1 = ax.get_legend_handles_labels()
        h2, l2 = ax_twin.get_legend_handles_labels()
        ax.legend(h1 + h2, l1 + l2, fontsize=7,
                  facecolor=COLOURS["bg"], edgecolor="#444", labelcolor="white")

    # ── Row plotters ──────────────────────────────────────────────────────────
    def _plot_attitude_rows(self, fig, gs, ts, data, has_sv, ncols):
        """Rows 0-2: one row per attitude angle (roll, pitch, yaw)."""
        for i, label in enumerate(AXES_LABELS):
            self._plot_bno_vs_eskf(fig, gs, ts, data, i, label)
            self._plot_error_and_bias(fig, gs, ts, data, i, label)
            if has_sv and ncols >= 3:
                self._plot_state_vector(fig, gs, ts, data, i, label)

    def _plot_bno_vs_eskf(self, fig, gs, ts, data, row, label):
        ax = fig.add_subplot(gs[row, 0])
        bno_col = data[f"bno_{label.lower()}"]
        ax.plot(ts, bno_col,                 COLOURS["bno"],  lw=1.6, label="BNO085")
        ax.plot(ts, data[f"fused_{label.lower()}"], COLOURS["eskf"], lw=1.2,
                ls="--", alpha=0.95, label="ESKF")

        if label == "Yaw":
            yaw_ok = data["yaw_ok"]
            ax.fill_between(ts, bno_col.min() - 5, bno_col.max() + 5,
                            where=(yaw_ok < 0.5), alpha=0.1,
                            color=COLOURS["bias"], label="mag warming up")

        self._style_ax(ax, f"{label} — BNO085 vs ESKF")
        self._legend(ax)

    def _plot_error_and_bias(self, fig, gs, ts, data, row, label):
        ax = fig.add_subplot(gs[row, 1])
        err = data[f"err_{label.lower()}"]
        rms = np.sqrt(np.mean(err ** 2))

        ax.plot(ts, err, COLOURS["error"], lw=1.0, label=f"RMS={rms:.3f}deg")
        ax.axhline(0, color="#555566", lw=0.7, ls=":")
        ax.fill_between(ts, err, alpha=0.15, color=COLOURS["error"])
        self._style_ax(ax, f"{label} error + bias", ylabel="delta (deg)")

        ax_twin = ax.twinx()
        bias = data[f"bias_{AXES_LETTERS[row]}"]
        ax_twin.plot(ts, bias, COLOURS["bias"], lw=1.0, ls=":", label="bias (deg/s)")
        ax_twin.set_ylabel("bias (deg/s)", color=COLOURS["bias"], fontsize=8)
        ax_twin.tick_params(colors=COLOURS["bias"], labelsize=8)

        self._merged_legend(ax, ax_twin)

    def _plot_state_vector(self, fig, gs, ts, data, row, label):
        ax = fig.add_subplot(gs[row, 2])
        letter = AXES_LETTERS[row]

        ax.plot(ts, data[f"sv_v{letter}"], COLOURS["linear"],
                lw=1.3, label=f"v{letter} (m/s)")
        ax.axhline(0, color="#555566", lw=0.6, ls=":")
        self._style_ax(ax, f"State — {label} axis", ylabel="lin vel (m/s)")

        ax_twin = ax.twinx()
        ang_key = ["sv_p", "sv_q", "sv_r"][row]
        ax_twin.plot(ts, data[ang_key], COLOURS["angular"],
                     lw=1.0, ls="--", label=f"{'pqr'[row]} (deg/s)")
        ax_twin.set_ylabel("ang rate (deg/s)", color=COLOURS["angular"], fontsize=8)
        ax_twin.tick_params(colors=COLOURS["angular"], labelsize=8)

        self._merged_legend(ax, ax_twin)

    def _plot_diagnostics_row(self, fig, gs, ts, data, ncols):
        """Row 3: gyro bias traces, mag calibration, divergence/watchdog."""
        self._plot_gyro_bias(fig, gs, ts, data)
        self._plot_mag_calibration(fig, gs, ts, data)
        if ncols >= 3:
            self._plot_divergence(fig, gs, ts, data)

    def _plot_gyro_bias(self, fig, gs, ts, data):
        ax = fig.add_subplot(gs[3, 0])
        for letter, colour in zip("xyz", [COLOURS["bias"], COLOURS["bno"], COLOURS["eskf"]]):
            ax.plot(ts, data[f"bias_{letter}"], color=colour, lw=1.2, label=letter.upper())
        ax.axhline(0, color="#555566", lw=0.6, ls=":")
        self._style_ax(ax, "Gyro bias estimate", ylabel="deg/s")
        self._legend(ax)

    def _plot_mag_calibration(self, fig, gs, ts, data):
        ax = fig.add_subplot(gs[3, 1])
        ax.plot(ts, data["cal_mag"], COLOURS["mag"], lw=1.4, label="mag cal (0–3)")
        ax.axhline(self.MAG_CAL_MIN, color=COLOURS["error"], lw=1.0, ls="--",
                   label=f"yaw trust threshold ({self.MAG_CAL_MIN})")
        ax.set_ylim(-0.2, 3.5)
        ax.set_yticks([0, 1, 2, 3])
        self._style_ax(ax, "BNO085 mag calibration", ylabel="level")
        self._legend(ax)

    def _plot_divergence(self, fig, gs, ts, data):
        ax   = fig.add_subplot(gs[3, 2])
        div  = data["divergence"]
        wd   = data["watchdog"]
        ax.plot(ts, div, COLOURS["bias"], lw=1.2, label="divergence")
        ax.axhline(self.WATCHDOG_DEG, color=COLOURS["error"], lw=1.0, ls="--",
                   label=f"watchdog ({self.WATCHDOG_DEG}deg)")
        ax.fill_between(ts, 0, div, alpha=0.12, color=COLOURS["bias"])
        if wd.any():
            ax.fill_between(ts, 0, div, where=(wd > 0.5), alpha=0.25,
                            color=COLOURS["error"], label="watchdog active")
        self._style_ax(ax, "Divergence / watchdog")
        self._legend(ax)

    def _plot_depth_row(self, fig, gs, ts, data, ncols):
        """Row 4: Bar10 raw vs KF depth, vertical velocity."""
        self._plot_depth(fig, gs, ts, data)
        self._plot_vz(fig, gs, ts, data, col=1)
        if ncols >= 3:
            self._plot_p_trace(fig, gs, ts, data)

    def _plot_depth(self, fig, gs, ts, data):
        ax = fig.add_subplot(gs[4, 0])
        ax.plot(ts, data["depth_raw_m"], COLOURS["depth_raw"],
                lw=0.7, alpha=0.6, label="Bar10 raw")
        ax.plot(ts, data["depth_m"],     COLOURS["depth_kf"],
                lw=1.3,             label="KF depth")
        ax.invert_yaxis()
        self._style_ax(ax, "Depth (Bar10 + KF)", ylabel="depth (m)")
        self._legend(ax)

    def _plot_vz(self, fig, gs, ts, data, col):
        ax = fig.add_subplot(gs[4, col])
        ax.plot(ts, data["vz_m_per_s"], COLOURS["vz"], lw=1.3, label="KF Vz")
        ax.axhline(0, color="#555566", lw=0.6, ls=":")
        self._style_ax(ax, "Vertical velocity Vz (depth KF)", ylabel="Vz (m/s)")
        self._legend(ax)

    def _plot_p_trace(self, fig, gs, ts, data):
        ax = fig.add_subplot(gs[4, 2])
        P_trace = np.maximum(data["P_trace"], 1e-12)
        ax.semilogy(ts, P_trace, COLOURS["eskf"], lw=1.2)
        self._style_ax(ax, "EKF covariance trace Tr(P) log", ylabel="Tr(P)")

    # ── Titles ────────────────────────────────────────────────────────────────
    def _add_titles(self, fig, has_sv, has_depth):
        fig.suptitle("Hydrobotics ROV — IMU fusion (ESKF, full pipeline)",
                     color="white", fontsize=13, fontweight="bold", y=0.998)

        subtitle_parts = [
            f"BNO085 @ {self.BNO_RATE_HZ}Hz",
            f"ICM predict @ {self.ICM_RATE_HZ}Hz",
        ]
        if has_sv:    subtitle_parts.append("6-DOF state [vx,vy,vz,p,q,r]")
        if has_depth: subtitle_parts.append("Bar10 depth KF → Vz")

        fig.text(0.5, 0.002, "  |  ".join(subtitle_parts),
                 ha="center", color="#888899", fontsize=7)