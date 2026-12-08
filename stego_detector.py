import csv
import hashlib
import io
import math
import os
from datetime import datetime, timezone

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.backends.backend_pdf import PdfPages
import numpy as np
from PIL import Image, UnidentifiedImageError
from scipy.stats import chi2

Image.MAX_IMAGE_PIXELS = 40_000_000

SUPPORTED_EXTENSIONS = (".png", ".jpg", ".jpeg", ".webp", ".bmp")
SUPPORTED_PIL_FORMATS = {"PNG", "JPEG", "WEBP", "BMP"}
CHANNELS = ("Red", "Green", "Blue")
CHANNEL_COLORS = {"Red": "#f43f5e", "Green": "#10b981", "Blue": "#38bdf8"}

BG_COLOR = "#0a1426"
PANEL_COLOR = "#111f38"
GRID_COLOR = "#23385e"
TEXT_COLOR = "#e2e8f0"
MUTED_COLOR = "#94a3b8"


def is_lossy_webp(raw_bytes):
    # Check RIFF header chunks: VP8L is lossless, VP8 is lossy
    head = raw_bytes[:4096]
    if b"VP8L" in head:
        return False
    return True


def get_format_info(pil_format, original_mode, raw_bytes):
    fmt = (pil_format or "UNKNOWN").upper()
    notes = []

    if original_mode == "RGBA":
        notes.append("Alpha channel is ignored when converting to RGB.")
    elif original_mode == "P":
        notes.append("Palette image was converted to RGB, which may hide palette-index changes.")
    elif original_mode == "L":
        notes.append("Grayscale image was expanded to RGB, so all three channels match.")

    if fmt in ("PNG", "BMP"):
        notes.append("Only checks pixel LSBs, not hidden metadata or bytes appended after EOF.")
        return {
            "format_name": fmt,
            "compression_type": "Lossless",
            "reliability": "High",
            "is_lossy": False,
            "summary": f"{fmt} is lossless, so pixel LSBs stay intact and checks are reliable.",
            "limitations": notes,
        }

    if fmt == "WEBP" and not is_lossy_webp(raw_bytes):
        notes.append("Only checks pixel LSBs, not extra metadata chunks.")
        return {
            "format_name": "WEBP (Lossless)",
            "compression_type": "Lossless (VP8L)",
            "reliability": "High",
            "is_lossy": False,
            "summary": "Lossless WebP keeps pixel LSBs intact, so checks are reliable.",
            "limitations": notes,
        }

    if fmt == "WEBP":
        notes.append("Lossy WebP compression alters LSBs naturally and hides transform-domain data.")
        return {
            "format_name": "WEBP (Lossy)",
            "compression_type": "Lossy (VP8)",
            "reliability": "Low (Lossy)",
            "is_lossy": True,
            "summary": "Lossy WebP scrambles pixel LSBs on save, so a 50/50 split does not prove steganography.",
            "limitations": notes,
        }

    notes.extend([
        "JPEG compression destroys spatial LSB payloads and naturally creates near-50/50 LSB noise.",
        "JPEG steganography usually modifies DCT coefficients rather than decoded RGB pixels.",
    ])
    return {
        "format_name": "JPEG",
        "compression_type": "Lossy (DCT)",
        "reliability": "Low (Lossy)",
        "is_lossy": True,
        "summary": "JPEG is lossy, so balanced LSBs usually come from compression rather than hidden data.",
        "limitations": notes,
    }


def validate_and_load_bytes(raw_bytes, filename):
    if not raw_bytes:
        raise ValueError("Uploaded file is empty.")

    ext = os.path.splitext(filename.lower())[1]
    if ext not in SUPPORTED_EXTENSIONS:
        raise ValueError(f"Unsupported format '{ext or 'none'}'. Use PNG, JPG, JPEG, WebP, or BMP.")

    sha256 = hashlib.sha256(raw_bytes).hexdigest()

    try:
        with Image.open(io.BytesIO(raw_bytes)) as probe:
            pil_format = (probe.format or "").upper()
            if pil_format not in SUPPORTED_PIL_FORMATS:
                raise ValueError(f"Invalid image header '{pil_format or 'unknown'}'.")
            probe.verify()
    except (UnidentifiedImageError, Image.DecompressionBombError) as exc:
        raise ValueError(f"Invalid or unsafe image: {exc}") from exc
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError(f"Could not verify image: {exc}") from exc

    try:
        img = Image.open(io.BytesIO(raw_bytes))
        orig_mode = img.mode
        pil_format = (img.format or "").upper()
        width, height = img.size
        if width <= 0 or height <= 0:
            raise ValueError("Image has invalid dimensions.")
        if width * height > Image.MAX_IMAGE_PIXELS:
            raise ValueError("Image exceeds pixel limit.")
        rgb_image = img.convert("RGB")
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError(f"Could not decode image: {exc}") from exc

    metadata = {
        "filename": filename,
        "extension": ext,
        "pil_format": pil_format,
        "original_mode": orig_mode,
        "width": int(width),
        "height": int(height),
        "total_pixels": int(width * height),
        "file_size_bytes": len(raw_bytes),
        "sha256": sha256,
        "format_assessment": get_format_info(pil_format, orig_mode, raw_bytes),
    }
    return rgb_image, metadata


def load_image(image_path):
    with open(image_path, "rb") as f:
        img, _ = validate_and_load_bytes(f.read(), os.path.basename(image_path))
    return img


def extract_pixel_data(image):
    return np.asarray(image, dtype=np.uint8)


def _lsb_metrics(arr):
    lsb = arr & 1
    total = int(lsb.size)
    ones = int(np.count_nonzero(lsb))
    zeros = total - ones
    zero_pct = (zeros / total) * 100.0 if total else 0.0
    one_pct = (ones / total) * 100.0 if total else 0.0
    dev = abs(one_pct - 50.0)

    p0 = zeros / total if total else 0.0
    p1 = ones / total if total else 0.0
    entropy = 0.0
    for p in (p0, p1):
        if p > 0:
            entropy -= p * math.log2(p)

    if lsb.ndim >= 2 and lsb.shape[1] > 1:
        trans = (np.count_nonzero(lsb[:, 1:] != lsb[:, :-1]) / lsb[:, 1:].size) * 100.0
    else:
        trans = 0.0

    return {
        "total_bits": total,
        "zero_count": zeros,
        "one_count": ones,
        "zero_percentage": round(zero_pct, 4),
        "one_percentage": round(one_pct, 4),
        "deviation_from_50": round(dev, 4),
        "entropy": round(entropy, 5),
        "transition_rate": round(trans, 4),
    }


def analyze_lsb(pixel_array):
    m = _lsb_metrics(pixel_array)
    return m["zero_count"], m["one_count"], m["zero_percentage"], m["one_percentage"]


def analyze_lsb_by_channel(pixel_array):
    return {name: _lsb_metrics(pixel_array[:, :, i]) for i, name in enumerate(CHANNELS)}


def _basic_stats(arr):
    return {
        "mean": round(float(np.mean(arr)), 4),
        "std": round(float(np.std(arr)), 4),
        "min": int(np.min(arr)),
        "max": int(np.max(arr)),
        "median": round(float(np.median(arr)), 4),
    }


def analyze_statistics(pixel_array):
    s = _basic_stats(pixel_array)
    return s["mean"], s["std"], s["min"], s["max"]


def analyze_statistics_detailed(pixel_array):
    return {
        "overall": _basic_stats(pixel_array),
        "channels": {name: _basic_stats(pixel_array[:, :, i]) for i, name in enumerate(CHANNELS)},
    }


def _pov_chi_square(flat):
    counts = np.bincount(flat, minlength=256)
    even = counts[0::2].astype(np.float64)
    odd = counts[1::2].astype(np.float64)
    pair_sum = even + odd
    valid = pair_sum > 0
    pairs = int(np.count_nonzero(valid))
    if pairs == 0:
        return {"chi_square": 0.0, "degrees_of_freedom": 0, "p_value": 1.0}

    stat = float(np.sum(((even[valid] - odd[valid]) ** 2) / pair_sum[valid]))
    df = max(1, pairs - 1) if pairs > 1 else 1
    return {
        "chi_square": round(stat, 4),
        "degrees_of_freedom": int(df),
        "p_value": round(float(chi2.sf(stat, df)), 6),
    }


def chi_square_analysis(pixel_array):
    results = {}
    for idx, name in enumerate(CHANNELS):
        flat = pixel_array[:, :, idx].ravel()
        global_res = _pov_chi_square(flat)

        scan = []
        n = flat.size
        for pct in range(10, 101, 10):
            end = max(1, int(round(n * (pct / 100.0))))
            chunk = _pov_chi_square(flat[:end])
            # Ignore tiny uniform slices where df < 10 causes artificial p=1.0
            pval = chunk["p_value"] if chunk["degrees_of_freedom"] >= 10 else 0.0
            scan.append({"fraction_pct": pct, "chi_square": chunk["chi_square"], "p_value": pval})

        early_p = [pt["p_value"] for pt in scan[:5]]
        results[name] = {
            **global_res,
            "max_prefix_p_value": round(max(pt["p_value"] for pt in scan), 6),
            "early_avg_p_value": round(sum(early_p) / len(early_p), 6),
            "prefix_scan": scan,
        }
    return results


def _bitplane_noise(pixel_array):
    lsb = pixel_array & 1
    p2 = (pixel_array >> 2) & 1

    def trans_rate(plane):
        if plane.shape[0] == 0 or plane.shape[1] <= 1:
            return 0.0
        return (np.count_nonzero(plane[:, 1:, :] != plane[:, :-1, :]) / plane[:, 1:, :].size) * 100.0

    lsb_t = trans_rate(lsb)
    p2_t = trans_rate(p2)

    top = max(2, pixel_array.shape[0] // 5)
    early_lsb_t = trans_rate(lsb[:top])
    early_p2_t = trans_rate(p2[:top])

    early_p1 = np.count_nonzero(lsb[:top]) / lsb[:top].size if lsb[:top].size else 0.0
    early_ent = 0.0
    for p in (early_p1, 1.0 - early_p1):
        if p > 0:
            early_ent -= p * math.log2(p)

    return {
        "lsb_transition_pct": round(lsb_t, 3),
        "bitplane2_transition_pct": round(p2_t, 3),
        "noise_excess_pct": round(max(0.0, lsb_t - p2_t), 3),
        "early_lsb_transition_pct": round(early_lsb_t, 3),
        "early_noise_excess_pct": round(max(0.0, early_lsb_t - early_p2_t), 3),
        "early_lsb_entropy": round(early_ent, 5),
    }


def evaluate_detection(overall_lsb, channel_lsb, chi_results, stats, format_info, noise_info):
    is_lossy = format_info["is_lossy"]
    is_flat = stats["overall"]["std"] < 1.5
    indicators = []
    raw_score = 0.0

    # 1. Global Chi-Square test (max 40 pts)
    p_vals = [chi_results[c]["p_value"] for c in CHANNELS]
    max_p, avg_p = max(p_vals), sum(p_vals) / 3.0
    if is_flat:
        pts, st, note = 0.0, "neutral", "Image is almost a solid color, so Chi-Square does not apply."
    elif max_p >= 0.95 or avg_p >= 0.85:
        pts, st, note = 40.0, "triggered", f"Even and odd pixel pairs are strongly equalized (max p={max_p:.4f})."
    elif max_p >= 0.50 or avg_p >= 0.35:
        pts, st, note = 26.0, "elevated", f"Moderate pair equalization found (max p={max_p:.4f})."
    elif max_p >= 0.15:
        pts, st, note = 12.0, "mild", f"Slight pair balance (max p={max_p:.4f})."
    else:
        pts, st, note = 0.0, "normal", f"Natural even/odd pixel variation (max p={max_p:.4f})."

    raw_score += pts
    indicators.append({
        "name": "Chi-Square (Full Image)",
        "metric": f"max p = {max_p:.4f}",
        "weight": 40,
        "score": pts,
        "status": st,
        "explanation": note,
    })

    # 2. Partial raster scan (max 25 pts)
    peaks = [chi_results[c]["max_prefix_p_value"] for c in CHANNELS]
    early_avgs = [chi_results[c]["early_avg_p_value"] for c in CHANNELS]
    best_peak = max(peaks)
    elevated_ch = sum(1 for p in peaks if p >= 0.75)

    if is_flat:
        pts, st, note = 0.0, "neutral", "Skipped on uniform image."
    elif (best_peak >= 0.95 and max(early_avgs) >= 0.55) or (elevated_ch >= 2 and best_peak >= 0.80):
        pts, st, note = 25.0, "triggered", f"Early raster slices show pair equalization (peak p={best_peak:.4f})."
    elif best_peak >= 0.80:
        pts, st, note = 16.0, "elevated", f"One channel shows high pair balance in part of the image (p={best_peak:.4f})."
    elif best_peak >= 0.40:
        pts, st, note = 7.0, "mild", f"Minor localized pair balance (peak p={best_peak:.4f})."
    else:
        pts, st, note = 0.0, "normal", f"No partial equalization found (peak p={best_peak:.4f})."

    raw_score += pts
    indicators.append({
        "name": "Chi-Square (Partial Scan)",
        "metric": f"peak p = {best_peak:.4f}",
        "weight": 25,
        "score": pts,
        "status": st,
        "explanation": note,
    })

    # 3. LSB 0/1 balance (max 20 pts)
    ov_dev = overall_lsb["deviation_from_50"]
    ch_dev = sum(channel_lsb[c]["deviation_from_50"] for c in CHANNELS) / 3.0
    if ov_dev <= 0.35 and ch_dev <= 0.60:
        pts, st, note = 20.0, "triggered", f"0 and 1 bits are tightly locked near 50/50 (dev {ov_dev:.2f} pp)."
    elif ov_dev <= 1.0 and ch_dev <= 1.5:
        pts, st, note = 13.0, "elevated", f"LSB split is close to 50/50 (dev {ov_dev:.2f} pp)."
    elif ov_dev <= 2.2:
        pts, st, note = 5.0, "mild", f"LSB split is fairly balanced (dev {ov_dev:.2f} pp)."
    else:
        pts, st, note = 0.0, "normal", f"Natural LSB imbalance (dev {ov_dev:.2f} pp)."

    raw_score += pts
    indicators.append({
        "name": "LSB Bit Balance",
        "metric": f"dev = {ov_dev:.2f} pp",
        "weight": 20,
        "score": pts,
        "status": st,
        "explanation": note,
    })

    # 4. LSB noise vs bit-plane 2 (max 15 pts)
    ent = overall_lsb["entropy"]
    excess = noise_info["noise_excess_pct"]
    trans = noise_info["lsb_transition_pct"]
    e_ent = noise_info["early_lsb_entropy"]
    e_excess = noise_info["early_noise_excess_pct"]
    e_trans = noise_info["early_lsb_transition_pct"]

    if (ent >= 0.999 and excess >= 12.0 and trans >= 45.0) or (e_ent >= 0.998 and e_excess >= 15.0 and e_trans >= 45.0):
        pts, st, note = 15.0, "triggered", f"LSB layer is much noisier than higher bit-planes (+{max(excess, e_excess):.1f}%)."
    elif (ent >= 0.997 and excess >= 6.0 and trans >= 40.0) or (e_ent >= 0.995 and e_excess >= 8.0 and e_trans >= 40.0):
        pts, st, note = 9.0, "elevated", f"LSB transitions are higher than bit-plane 2 (+{max(excess, e_excess):.1f}%)."
    else:
        pts, st, note = 0.0, "normal", f"LSB noise matches normal image detail ({trans:.1f}% transitions)."

    raw_score += pts
    indicators.append({
        "name": "LSB Noise Check",
        "metric": f"entropy = {ent:.4f} (+{excess:.1f}%)",
        "weight": 15,
        "score": pts,
        "status": st,
        "explanation": note,
    })

    raw_score = min(100.0, round(raw_score, 1))

    if is_lossy:
        score = round(raw_score * 0.45, 1)
        if raw_score >= 55.0:
            detected, verdict, level, conf = (
                False,
                "Inconclusive (Lossy Format)",
                "Inconclusive",
                "Low (Lossy)",
            )
            summary = (
                f"Spatial checks scored {raw_score:.0f}/100, but {format_info['format_name']} uses lossy "
                "compression that scrambles LSBs on its own."
            )
        else:
            detected, verdict, level, conf = (
                False,
                "No hidden data detected",
                "Low",
                "Low (Lossy)",
            )
            summary = (
                f"No clear spatial signs found. Keep in mind {format_info['format_name']} does not preserve "
                "spatial LSB payloads."
            )
    else:
        score = raw_score
        if score >= 70.0:
            detected, verdict, level, conf = True, "Hidden data likely (Critical)", "Critical", "High"
            summary = "Chi-Square pair equalization and LSB checks strongly point to hidden LSB data."
        elif score >= 45.0:
            detected, verdict, level, conf = True, "Hidden data likely (High)", "High", "High"
            summary = "Strong statistical anomalies in the LSB plane suggest hidden LSB data."
        elif score >= 28.0:
            detected, verdict, level, conf = True, "Possible hidden data (Moderate)", "Moderate", "Moderate"
            summary = "Localized Chi-Square or LSB balance anomalies found (could be partial embedding)."
        else:
            detected, verdict, level, conf = False, "No hidden data detected", "Low", "High"
            summary = "LSB distribution and Chi-Square values look normal for this image."

    return {
        "detected": detected,
        "verdict": verdict,
        "risk_score": int(round(score)),
        "raw_spatial_score": int(round(raw_score)),
        "risk_level": level,
        "confidence": conf,
        "summary": summary,
        "indicators": indicators,
    }


def analyze_image_bytes(raw_bytes, filename):
    rgb_image, metadata = validate_and_load_bytes(raw_bytes, filename)
    pixels = extract_pixel_data(rgb_image)

    overall_lsb = _lsb_metrics(pixels)
    channel_lsb = analyze_lsb_by_channel(pixels)
    stats = analyze_statistics_detailed(pixels)
    chi = chi_square_analysis(pixels)
    noise = _bitplane_noise(pixels)
    histograms = {
        name: np.bincount(pixels[:, :, i].ravel(), minlength=256).tolist()
        for i, name in enumerate(CHANNELS)
    }

    assessment = evaluate_detection(
        overall_lsb, channel_lsb, chi, stats, metadata["format_assessment"], noise
    )

    return {
        "analyzed_at": datetime.now(timezone.utc).isoformat(),
        "metadata": metadata,
        "statistics": stats,
        "lsb": {"overall": overall_lsb, "channels": channel_lsb, "bitplane_diversity": noise},
        "chi_square": chi,
        "histograms": histograms,
        "assessment": assessment,
    }


def _style_ax(ax, title="", xlabel="", ylabel=""):
    ax.set_facecolor(PANEL_COLOR)
    if title:
        ax.set_title(title, color=TEXT_COLOR, fontsize=10.5, fontweight="bold", pad=8)
    if xlabel:
        ax.set_xlabel(xlabel, color=MUTED_COLOR, fontsize=9)
    if ylabel:
        ax.set_ylabel(ylabel, color=MUTED_COLOR, fontsize=9)
    ax.tick_params(colors=MUTED_COLOR, labelsize=8.5)
    ax.grid(color=GRID_COLOR, linestyle="--", linewidth=0.5, alpha=0.55)
    for spine in ax.spines.values():
        spine.set_color(GRID_COLOR)


def _fig_to_png_bytes(fig, dpi=135):
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=dpi, facecolor=fig.get_facecolor())
    plt.close(fig)
    return buf.getvalue()


def render_histogram_figure(pixel_array, mode="combined"):
    bins = np.arange(256)
    if mode == "split":
        fig, axes = plt.subplots(3, 1, figsize=(9.2, 6.0), sharex=True)
        fig.patch.set_facecolor(BG_COLOR)
        for i, name in enumerate(CHANNELS):
            counts = np.bincount(pixel_array[:, :, i].ravel(), minlength=256)
            color = CHANNEL_COLORS[name]
            axes[i].fill_between(bins, counts, color=color, alpha=0.28)
            axes[i].plot(bins, counts, color=color, linewidth=1.4, label=name)
            _style_ax(axes[i], ylabel="Freq")
            axes[i].legend(loc="upper right", facecolor=BG_COLOR, edgecolor=GRID_COLOR, labelcolor=TEXT_COLOR, fontsize=8.5)
        axes[-1].set_xlabel("Pixel Intensity (0-255)", color=MUTED_COLOR, fontsize=9)
        fig.suptitle("RGB Channel Histograms", color=TEXT_COLOR, fontsize=11.5, fontweight="bold", y=0.98)
        fig.tight_layout(rect=[0, 0, 1, 0.95])
        return fig

    fig, ax = plt.subplots(figsize=(9.2, 4.3))
    fig.patch.set_facecolor(BG_COLOR)
    for i, name in enumerate(CHANNELS):
        counts = np.bincount(pixel_array[:, :, i].ravel(), minlength=256)
        color = CHANNEL_COLORS[name]
        ax.fill_between(bins, counts, color=color, alpha=0.2)
        ax.plot(bins, counts, color=color, linewidth=1.5, label=name)
    _style_ax(ax, "RGB Pixel Intensity Histogram", "Pixel Intensity (0-255)", "Frequency")
    ax.set_xlim(0, 255)
    ax.legend(facecolor=BG_COLOR, edgecolor=GRID_COLOR, labelcolor=TEXT_COLOR, fontsize=9)
    fig.tight_layout()
    return fig


def render_lsb_and_chi_figure(overall_lsb, channel_lsb, chi_results):
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(10.0, 4.1))
    fig.patch.set_facecolor(BG_COLOR)

    labels = ["Overall", "Red", "Green", "Blue"]
    zeros = [overall_lsb["zero_percentage"]] + [channel_lsb[c]["zero_percentage"] for c in CHANNELS]
    ones = [overall_lsb["one_percentage"]] + [channel_lsb[c]["one_percentage"] for c in CHANNELS]
    x = np.arange(len(labels))
    w = 0.34
    ax1.bar(x - w / 2, zeros, w, label="LSB 0 (%)", color="#38bdf8")
    ax1.bar(x + w / 2, ones, w, label="LSB 1 (%)", color="#818cf8")
    ax1.axhline(50.0, color="#fbbf24", linestyle="--", linewidth=1.1, label="50% split")
    ax1.set_xticks(x)
    ax1.set_xticklabels(labels)
    ax1.set_ylim(0, 100)
    _style_ax(ax1, "LSB Bit Balance", ylabel="Percentage (%)")
    ax1.legend(facecolor=BG_COLOR, edgecolor=GRID_COLOR, labelcolor=TEXT_COLOR, fontsize=8)

    for name in CHANNELS:
        scan = chi_results[name]["prefix_scan"]
        ax2.plot(
            [pt["fraction_pct"] for pt in scan],
            [pt["p_value"] for pt in scan],
            marker="o",
            markersize=4,
            linewidth=1.7,
            color=CHANNEL_COLORS[name],
            label=f"{name} (p={chi_results[name]['p_value']:.3f})",
        )
    ax2.axhline(0.95, color="#f43f5e", linestyle="--", linewidth=1.0, label="p=0.95")
    ax2.set_xlim(10, 100)
    ax2.set_ylim(-0.04, 1.06)
    _style_ax(ax2, "Sequential Chi-Square P-Value", "Image Coverage (%)", "P-Value")
    ax2.legend(facecolor=BG_COLOR, edgecolor=GRID_COLOR, labelcolor=TEXT_COLOR, fontsize=7.5)

    fig.tight_layout(pad=1.5)
    return fig


def render_comparison_figure(items):
    names = [
        (it["metadata"]["filename"][:18] + "...") if len(it["metadata"]["filename"]) > 21 else it["metadata"]["filename"]
        for it in items
    ]
    x = np.arange(len(items))
    panels = [
        ([it["assessment"]["risk_score"] for it in items], "Risk Score (0-100)", "#f43f5e", (0, 105)),
        ([it["lsb"]["overall"]["deviation_from_50"] for it in items], "LSB Deviation (pp)", "#38bdf8", None),
        ([max(it["chi_square"][c]["p_value"] for c in CHANNELS) for it in items], "Max Chi-Square p", "#10b981", (0, 1.08)),
    ]

    fig, axes = plt.subplots(1, 3, figsize=(11.2, 3.9))
    fig.patch.set_facecolor(BG_COLOR)
    for ax, vals, title, color, ylim in panels:
        bars = ax.bar(x, vals, color=color, width=0.5, alpha=0.85)
        ax.set_xticks(x)
        ax.set_xticklabels(names, rotation=18, ha="right")
        if ylim:
            ax.set_ylim(*ylim)
        _style_ax(ax, title)
        for bar, val in zip(bars, vals):
            ax.text(
                bar.get_x() + bar.get_width() / 2,
                bar.get_height(),
                f"{val:.2f}" if isinstance(val, float) else str(val),
                ha="center",
                va="bottom",
                color=TEXT_COLOR,
                fontsize=7.5,
            )

    fig.suptitle("Multi-Image Comparison", color=TEXT_COLOR, fontsize=11.5, fontweight="bold", y=0.98)
    fig.tight_layout(rect=[0, 0, 1, 0.93])
    return fig


def render_lsb_plane_preview(pixel_array, channel=None):
    if channel in CHANNELS:
        plane = ((pixel_array[:, :, CHANNELS.index(channel)] & 1) * 255).astype(np.uint8)
        img = Image.fromarray(plane, mode="L").convert("RGB")
    else:
        img = Image.fromarray(((pixel_array & 1) * 255).astype(np.uint8), mode="RGB")

    if max(pixel_array.shape[:2]) > 640:
        img.thumbnail((640, 640), Image.Resampling.NEAREST)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def render_original_preview(rgb_image):
    copy = rgb_image.copy()
    copy.thumbnail((720, 720), Image.Resampling.LANCZOS)
    buf = io.BytesIO()
    copy.save(buf, format="PNG")
    return buf.getvalue()


def generate_csv_report(items):
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow([
        "Filename", "Analyzed At", "Format", "Reliability", "Dimensions", "SHA-256",
        "Verdict", "Detected", "Risk Score (0-100)", "Overall Mean", "Overall Std",
        "Overall Min", "Overall Max", "LSB 0 (%)", "LSB 1 (%)", "LSB Dev (pp)",
        "Red Mean", "Red Std", "Red Chi2", "Red p-value",
        "Green Mean", "Green Std", "Green Chi2", "Green p-value",
        "Blue Mean", "Blue Std", "Blue Chi2", "Blue p-value", "Summary",
    ])
    for it in items:
        m, fa, a = it["metadata"], it["metadata"]["format_assessment"], it["assessment"]
        ov_s, ch_s = it["statistics"]["overall"], it["statistics"]["channels"]
        ov_l, chi = it["lsb"]["overall"], it["chi_square"]
        writer.writerow([
            m["filename"], it["analyzed_at"], fa["format_name"], fa["reliability"],
            f"{m['width']}x{m['height']}", m["sha256"], a["verdict"],
            "YES" if a["detected"] else "NO", a["risk_score"],
            ov_s["mean"], ov_s["std"], ov_s["min"], ov_s["max"],
            ov_l["zero_percentage"], ov_l["one_percentage"], ov_l["deviation_from_50"],
            ch_s["Red"]["mean"], ch_s["Red"]["std"], chi["Red"]["chi_square"], chi["Red"]["p_value"],
            ch_s["Green"]["mean"], ch_s["Green"]["std"], chi["Green"]["chi_square"], chi["Green"]["p_value"],
            ch_s["Blue"]["mean"], ch_s["Blue"]["std"], chi["Blue"]["chi_square"], chi["Blue"]["p_value"],
            a["summary"],
        ])
    return out.getvalue().encode("utf-8-sig")


def _style_pdf_table(table):
    table.auto_set_font_size(False)
    table.set_fontsize(8.2)
    for (r, _), cell in table.get_celld().items():
        cell.set_edgecolor(GRID_COLOR)
        cell.set_facecolor("#162c56" if r == 0 else PANEL_COLOR)
        cell.set_text_props(color="#38bdf8" if r == 0 else TEXT_COLOR, fontweight="bold" if r == 0 else "normal")


def generate_pdf_report(records):
    buf = io.BytesIO()
    with PdfPages(buf) as pdf:
        if len(records) > 1:
            items = [r[0] for r in records]
            fig = plt.figure(figsize=(11.0, 8.5))
            fig.patch.set_facecolor(BG_COLOR)
            ax = fig.add_axes([0.05, 0.56, 0.90, 0.38])
            ax.axis("off")
            ax.text(0, 0.95, "STEGODETECT — Multi-Image Comparison", color="#38bdf8", fontsize=15, fontweight="bold", va="top")

            rows = [
                [
                    it["metadata"]["filename"][:24],
                    it["metadata"]["format_assessment"]["format_name"],
                    it["assessment"]["risk_level"],
                    f"{it['assessment']['risk_score']}/100" if it["assessment"]["detected"] else "Clean",
                    f"{it['lsb']['overall']['deviation_from_50']:.2f} pp",
                    f"{max(it['chi_square'][c]['p_value'] for c in CHANNELS):.4f}",
                ]
                for it in items
            ]
            tbl = ax.table(cellText=rows, colLabels=["File", "Format", "Level", "Risk", "LSB Dev", "Max Chi2 p"], bbox=[0, 0, 1, 0.78])
            _style_pdf_table(tbl)

            comp_img = Image.open(io.BytesIO(_fig_to_png_bytes(render_comparison_figure(items))))
            ax2 = fig.add_axes([0.04, 0.05, 0.92, 0.46])
            ax2.imshow(comp_img)
            ax2.axis("off")
            pdf.savefig(fig, facecolor=BG_COLOR)
            plt.close(fig)

        for it, pixels in records:
            m, fa, a = it["metadata"], it["metadata"]["format_assessment"], it["assessment"]
            ov_s, ch_s = it["statistics"]["overall"], it["statistics"]["channels"]
            ov_l, ch_l, chi = it["lsb"]["overall"], it["lsb"]["channels"], it["chi_square"]

            fig = plt.figure(figsize=(11.0, 8.5))
            fig.patch.set_facecolor(BG_COLOR)
            ax = fig.add_axes([0.05, 0.06, 0.90, 0.88])
            ax.axis("off")
            ax.text(0, 0.98, f"STEGODETECT Report — {m['filename']}", color="#38bdf8", fontsize=15, fontweight="bold", va="top")
            ax.text(0, 0.93, f"Format: {fa['format_name']} | Size: {m['width']}x{m['height']} | SHA-256: {m['sha256']}", color=MUTED_COLOR, fontsize=8.5, va="top")
            v_color = "#f43f5e" if a["detected"] else "#10b981"
            score_txt = f" (Risk Score: {a['risk_score']}/100)" if a["detected"] else ""
            ax.text(0, 0.88, f"Result: {a['verdict']}{score_txt}", color=v_color, fontsize=11.5, fontweight="bold", va="top")
            ax.text(0, 0.83, a["summary"], color=TEXT_COLOR, fontsize=9.2, va="top")

            rows = [["Overall", f"{ov_s['mean']:.2f}", f"{ov_s['std']:.2f}", f"{ov_s['min']}/{ov_s['max']}", f"{ov_l['zero_percentage']:.2f}/{ov_l['one_percentage']:.2f}", "-", "-"]]
            for ch in CHANNELS:
                s, l, c = ch_s[ch], ch_l[ch], chi[ch]
                rows.append([ch, f"{s['mean']:.2f}", f"{s['std']:.2f}", f"{s['min']}/{s['max']}", f"{l['zero_percentage']:.2f}/{l['one_percentage']:.2f}", f"{c['chi_square']:.2f}", f"{c['p_value']:.6f}"])

            tbl = ax.table(cellText=rows, colLabels=["Scope", "Mean", "Std", "Min/Max", "LSB 0/1 %", "Chi2", "p-value"], bbox=[0, 0.45, 1, 0.30])
            _style_pdf_table(tbl)

            ax.text(0, 0.38, f"Format note: {fa['summary']}", color=MUTED_COLOR, fontsize=8.8, va="top")
            pdf.savefig(fig, facecolor=BG_COLOR)
            plt.close(fig)

            fig2 = plt.figure(figsize=(11.0, 8.5))
            fig2.patch.set_facecolor(BG_COLOR)
            ax_orig = fig2.add_axes([0.05, 0.54, 0.42, 0.38])
            ax_orig.imshow(pixels)
            ax_orig.set_title("Original Image", color=TEXT_COLOR, fontsize=10)
            ax_orig.axis("off")

            ax_lsb = fig2.add_axes([0.53, 0.54, 0.42, 0.38])
            ax_lsb.imshow((pixels & 1) * 255)
            ax_lsb.set_title("LSB Bit-Plane (x255)", color=TEXT_COLOR, fontsize=10)
            ax_lsb.axis("off")

            hist_img = Image.open(io.BytesIO(_fig_to_png_bytes(render_histogram_figure(pixels, "combined"))))
            ax_h = fig2.add_axes([0.03, 0.05, 0.47, 0.43])
            ax_h.imshow(hist_img)
            ax_h.axis("off")

            chi_img = Image.open(io.BytesIO(_fig_to_png_bytes(render_lsb_and_chi_figure(ov_l, ch_l, chi))))
            ax_c = fig2.add_axes([0.50, 0.05, 0.48, 0.43])
            ax_c.imshow(chi_img)
            ax_c.axis("off")

            pdf.savefig(fig2, facecolor=BG_COLOR)
            plt.close(fig2)

    buf.seek(0)
    return buf.getvalue()


if __name__ == "__main__":
    sample_path = os.path.join("sample_images", "image.jpg")
    if os.path.exists(sample_path):
        with open(sample_path, "rb") as f:
            res = analyze_image_bytes(f.read(), "image.jpg")
        st = res["statistics"]["overall"]
        ov = res["lsb"]["overall"]
        print(f"Size: {res['metadata']['width']}x{res['metadata']['height']}")
        print(f"Stats -> Mean: {st['mean']:.2f}, Std: {st['std']:.2f}, Min: {st['min']}, Max: {st['max']}")
        print(f"LSB   -> 0s: {ov['zero_percentage']:.2f}%, 1s: {ov['one_percentage']:.2f}%")
        print(f"Result: {res['assessment']['verdict']}")
    else:
        print(f"Sample image not found: {sample_path}")
