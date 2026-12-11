"""Session reporting module: generates session metrics, emotion distribution,
threat timeline, benchmark confusion matrix, and training history curves
whenever an inference session completes in run_video.py.
"""
from __future__ import annotations
import os, json, time
from datetime import datetime
import numpy as np
import pandas as pd
import matplotlib
matplotlib.use("Agg")  # Non-interactive backend for reliable headless generation
import matplotlib.pyplot as plt
import seaborn as sns

# Verified benchmark metrics from 5-fold cross-validation on 23,880 Indian FER samples
EMOTION_CLASSES = ["Angry", "Disgust", "Fear", "Happy", "Neutral", "Sad"]

BENCHMARK_CM = np.array([
    [3504,  145,   59,   40,  151,   81],  # Angry
    [  91, 3565,   64,  103,   72,   85],  # Disgust
    [  75,   86, 3579,   46,   63,  131],  # Fear
    [  42,  128,   45, 3556,  138,   71],  # Happy
    [  98,   57,   45,   95, 3610,   75],  # Neutral
    [  99,  139,   90,  102,  142, 3408],  # Sad
])

BENCHMARK_ACCURACY = 88.87
BENCHMARK_MACRO_F1 = 0.8887
PER_CLASS_RECALL = {
    "Angry": 0.880,
    "Disgust": 0.896,
    "Fear": 0.899,
    "Happy": 0.893,
    "Neutral": 0.907,
    "Sad": 0.856
}


class SessionTracker:
    """Accumulates frame-level and word-level metrics during a live session,
    and produces visual reports, confusion matrices, and training curves upon exit."""

    def __init__(self, models_dir: str = "models", off_ratio: float = 0.8):
        self.models_dir = models_dir
        self.off_ratio = off_ratio
        self.times: list[float] = []
        self.labels: list[str | None] = []
        self.scores: list[float] = []
        self.emas: list[float] = []
        self.gate_states: list[bool] = []
        self.has_face: list[bool] = []
        self.words: list[dict] = []
        self.start_wall_time = time.time()

    def record_frame(self, t: float, label: str | None, score: float, ema: float, gate_open: bool, has_face: bool):
        self.times.append(t)
        self.labels.append(label)
        self.scores.append(score)
        self.emas.append(ema)
        self.gate_states.append(gate_open)
        self.has_face.append(has_face)

    def record_word(self, word_dict: dict):
        self.words.append(word_dict)

    def generate_report(self, out_dir: str = "reports") -> dict:
        os.makedirs(out_dir, exist_ok=True)
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        report_prefix = os.path.join(out_dir, f"session_{timestamp}")
        image_path = f"{report_prefix}_report.png"
        json_path = f"{report_prefix}_summary.json"

        n_frames = len(self.times)
        if n_frames == 0:
            print("\n[Report] No frames recorded during session.")
            return {}

        total_duration = max(self.times[-1] - self.times[0], 0.001) if n_frames > 1 else 0.001
        avg_fps = n_frames / total_duration if total_duration > 0 else 0.0

        # Emotion counts
        valid_labels = [l for l in self.labels if l is not None]
        emotion_counts = {c: valid_labels.count(c) for c in EMOTION_CLASSES}
        total_valid = max(len(valid_labels), 1)
        emotion_pcts = {c: round((cnt / total_valid) * 100, 2) for c, cnt in emotion_counts.items()}

        # Gate stats
        gate_open_frames = sum(self.gate_states)
        gate_open_pct = round((gate_open_frames / n_frames) * 100, 2)
        peak_ema = max(self.emas) if self.emas else 0.0
        avg_ema = float(np.mean(self.emas)) if self.emas else 0.0

        # Build figure (2x2 dashboard)
        fig, axes = plt.subplots(2, 2, figsize=(16, 12), dpi=150)
        fig.suptitle(f"Threat Cascade - Session Completion Report ({timestamp})", fontsize=16, fontweight="bold", y=0.98)

        # ---------------- 1. Session Emotion Distribution ----------------
        ax_emo = axes[0, 0]
        colors = ["#e74c3c", "#e67e22", "#f39c12", "#2ecc71", "#3498db", "#9b59b6"]
        bars = ax_emo.bar(EMOTION_CLASSES, [emotion_counts[c] for c in EMOTION_CLASSES], color=colors, edgecolor="black", alpha=0.85)
        ax_emo.set_title(f"Session Emotion Breakdown ({len(valid_labels)} classified frames)", fontsize=13, fontweight="bold")
        ax_emo.set_ylabel("Frame Count", fontsize=11)
        ax_emo.grid(axis="y", linestyle="--", alpha=0.5)

        for bar, c in zip(bars, EMOTION_CLASSES):
            height = bar.get_height()
            pct = emotion_pcts[c]
            ax_emo.annotate(f"{height}\n({pct}%)",
                            xy=(bar.get_x() + bar.get_width() / 2, height),
                            xytext=(0, 3), textcoords="offset points",
                            ha="center", va="bottom", fontsize=9, fontweight="bold")

        # ---------------- 2. Emotion Trigger Level & Lip-Reading Timeline ----------------
        # level = max over emotions of (smoothed probability / that emotion's threshold); 1.0 = threshold reached
        ax_time = axes[0, 1]
        t_arr = np.array(self.times)
        ema_arr = np.array(self.emas)
        top = max(2.0, float(ema_arr.max()) * 1.1) if len(ema_arr) else 2.0
        ax_time.plot(t_arr, ema_arr, color="#c0392b", linewidth=2.0, label="Emotion trigger level")
        ax_time.axhline(1.0, color="red", linestyle="--", alpha=0.7, label="Lip reading ON (emotion at its threshold)")
        ax_time.axhline(self.off_ratio, color="orange", linestyle=":", alpha=0.7, label=f"Release ({self.off_ratio:.0%} of threshold)")

        # Shade Gate Open regions
        gate_arr = np.array(self.gate_states)
        ax_time.fill_between(t_arr, 0, top, where=gate_arr, color="red", alpha=0.15, label="Lip reading active")

        # Mark word occurrences
        for w in self.words:
            t_mid = (w.get("t0", 0) + w.get("t1", 0)) / 2.0
            word_str = w.get("english") or w.get("word") or "Word"
            ax_time.scatter([t_mid], [0.85 * top], marker="v", color="#8e44ad", s=60, zorder=5)
            ax_time.annotate(word_str, (t_mid, 0.88 * top), fontsize=8, rotation=35, ha="left", color="#4a235a")

        ax_time.set_title("Emotion Trigger Level & Lip-Reading Timeline", fontsize=13, fontweight="bold")
        ax_time.set_xlabel("Time (seconds)", fontsize=11)
        ax_time.set_ylabel("Trigger level (1.0 = threshold)", fontsize=11)
        ax_time.set_ylim(-0.05, top)
        ax_time.grid(True, linestyle="--", alpha=0.5)
        ax_time.legend(loc="upper right", fontsize=8)

        # ---------------- 3. Model Benchmark Confusion Matrix ----------------
        ax_cm = axes[1, 0]
        cm_norm = (BENCHMARK_CM.astype(float) / BENCHMARK_CM.sum(axis=1)[:, np.newaxis]) * 100.0
        annot = np.empty_like(BENCHMARK_CM, dtype=object)
        for i in range(len(EMOTION_CLASSES)):
            for j in range(len(EMOTION_CLASSES)):
                annot[i, j] = f"{BENCHMARK_CM[i, j]}\n({cm_norm[i, j]:.1f}%)"

        sns.heatmap(BENCHMARK_CM, annot=annot, fmt="", cmap="Blues", cbar=True,
                    xticklabels=EMOTION_CLASSES, yticklabels=EMOTION_CLASSES, ax=ax_cm)
        ax_cm.set_title(f"Model Benchmark Confusion Matrix (OOF CV Acc: {BENCHMARK_ACCURACY}% | F1: {BENCHMARK_MACRO_F1})",
                        fontsize=12, fontweight="bold")
        ax_cm.set_xlabel("Predicted Label", fontsize=11)
        ax_cm.set_ylabel("True Label", fontsize=11)

        # ---------------- 4. Model Training Convergence History ----------------
        ax_train = axes[1, 1]
        hist_file = os.path.join(self.models_dir, "training_loss_history.csv")
        if os.path.exists(hist_file):
            hist_df = pd.read_csv(hist_file)
            epochs = hist_df["epoch"] if "epoch" in hist_df.columns else np.arange(1, len(hist_df) + 1)
            ax_train.plot(epochs, hist_df["train_loss"], label="Train Loss", color="#2980b9", linewidth=2.0)
            if "val_loss" in hist_df.columns:
                ax_train.plot(epochs, hist_df["val_loss"], label="Val Loss", color="#e67e22", linewidth=2.0)
            if "best_val_loss" in hist_df.columns:
                ax_train.plot(epochs, hist_df["best_val_loss"], label="Best Val Loss", color="#27ae60", linestyle="--")
            ax_train.set_title("Model Training & Validation Convergence", fontsize=13, fontweight="bold")
            ax_train.set_xlabel("Epoch", fontsize=11)
            ax_train.set_ylabel("Loss", fontsize=11)
            ax_train.grid(True, linestyle="--", alpha=0.5)
            ax_train.legend(loc="upper right", fontsize=9)
        else:
            # Fallback per-class recall bar chart
            recalls = [PER_CLASS_RECALL[c] * 100 for c in EMOTION_CLASSES]
            ax_train.bar(EMOTION_CLASSES, recalls, color="#16a085", edgecolor="black", alpha=0.8)
            ax_train.set_title(f"Model Per-Class Recall (Avg: {BENCHMARK_ACCURACY}%)", fontsize=13, fontweight="bold")
            ax_train.set_ylabel("Recall %", fontsize=11)
            ax_train.set_ylim(0, 105)
            ax_train.grid(axis="y", linestyle="--", alpha=0.5)
            for bar, r in zip(ax_train.patches, recalls):
                ax_train.annotate(f"{r:.1f}%", xy=(bar.get_x() + bar.get_width() / 2, r),
                                  xytext=(0, 3), textcoords="offset points", ha="center", va="bottom", fontsize=9, fontweight="bold")

        plt.tight_layout(rect=[0, 0.03, 1, 0.96])
        plt.savefig(image_path, bbox_inches="tight")
        plt.close(fig)

        # Build JSON summary
        summary = {
            "session_id": timestamp,
            "duration_sec": round(total_duration, 2),
            "total_frames": n_frames,
            "average_fps": round(avg_fps, 2),
            "face_detected_frames": sum(self.has_face),
            "gate_open_frames": gate_open_frames,
            "gate_open_percentage": gate_open_pct,
            "peak_threat_ema": round(peak_ema, 3),
            "average_threat_ema": round(avg_ema, 3),
            "session_emotion_counts": emotion_counts,
            "session_emotion_percentages": emotion_pcts,
            "words_detected_count": len(self.words),
            "words": self.words,
            "model_benchmark": {
                "overall_accuracy_pct": BENCHMARK_ACCURACY,
                "macro_f1": BENCHMARK_MACRO_F1,
                "per_class_recall": PER_CLASS_RECALL,
                "confusion_matrix_labels": EMOTION_CLASSES,
                "confusion_matrix": BENCHMARK_CM.tolist()
            },
            "saved_plot": os.path.abspath(image_path)
        }

        with open(json_path, "w", encoding="utf-8") as f:
            json.dump(summary, f, indent=2, ensure_ascii=False)

        # Print console table
        self._print_console_summary(summary, image_path, json_path)
        return summary

    def _print_console_summary(self, summary: dict, img_path: str, json_path: str):
        print("\n" + "=" * 70)
        print("                  SESSION COMPLETION REPORT                   ")
        print("=" * 70)
        print(f" Duration        : {summary['duration_sec']:.1f} s ({summary['total_frames']} frames @ {summary['average_fps']:.1f} FPS)")
        print(f" Gate Activity   : {summary['gate_open_percentage']}% open (Peak trigger level: {summary['peak_threat_ema']:.2f}, Avg: {summary['average_threat_ema']:.2f})")
        print(f" Words Recognized: {summary['words_detected_count']} words")
        print("-" * 70)
        print(" SESSION EMOTION DISTRIBUTION:")
        for c in EMOTION_CLASSES:
            cnt = summary["session_emotion_counts"][c]
            pct = summary["session_emotion_percentages"][c]
            bar = "#" * int(pct // 5)
            print(f"   {c:<10}: {cnt:>5} frames ({pct:>5.1f}%) | {bar}")

        if summary["words"]:
            print("-" * 70)
            print(" DETECTED WORDS (LIP-READING):")
            for w in summary["words"][:10]:
                print(f"   [{w.get('t0', 0):>5.1f}-{w.get('t1', 0):>5.1f}s] {w.get('status', ''):<9} {w.get('word', '')} ({w.get('english', '')}) p={w.get('posterior', 0):.2f}")
            if len(summary["words"]) > 10:
                print(f"   ... and {len(summary['words']) - 10} more words in events.jsonl")

        print("-" * 70)
        print(" MODEL BENCHMARK ACCURACY & CONFUSION MATRIX:")
        print(f"   Overall CV Accuracy: {summary['model_benchmark']['overall_accuracy_pct']}%  |  Macro-F1: {summary['model_benchmark']['macro_f1']}")
        print("   Per-Class Recall   : " + ", ".join(f"{c}: {PER_CLASS_RECALL[c]*100:.1f}%" for c in EMOTION_CLASSES))
        print("-" * 70)
        print(f" Visual Report   : {img_path}")
        print(f" Summary Data    : {json_path}")
        print("=" * 70 + "\n")
