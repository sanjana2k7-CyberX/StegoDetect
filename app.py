import os
import threading
import uuid
from collections import OrderedDict

from flask import Flask, Response, jsonify, render_template, request, send_from_directory
from werkzeug.exceptions import RequestEntityTooLarge
from werkzeug.utils import secure_filename

from stego_detector import (
    CHANNELS,
    SUPPORTED_EXTENSIONS,
    _fig_to_png_bytes,
    analyze_image_bytes,
    extract_pixel_data,
    generate_csv_report,
    generate_pdf_report,
    render_comparison_figure,
    render_histogram_figure,
    render_lsb_and_chi_figure,
    render_lsb_plane_preview,
    render_original_preview,
    validate_and_load_bytes,
)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
SAMPLE_PATH = os.path.join(BASE_DIR, "sample_images", "image.jpg")

MAX_FILE_BYTES = 20 * 1024 * 1024
MAX_STORE = 36

app = Flask(__name__, template_folder=BASE_DIR, static_folder=None)
app.config["MAX_CONTENT_LENGTH"] = 64 * 1024 * 1024
app.config["TEMPLATES_AUTO_RELOAD"] = True

_lock = threading.Lock()
_store = OrderedDict()


def _save_item(record):
    item_id = uuid.uuid4().hex[:10]
    record["id"] = item_id
    record["analysis"]["id"] = item_id
    with _lock:
        _store[item_id] = record
        while len(_store) > MAX_STORE:
            _store.popitem(last=False)
    return item_id


def _get_item(item_id):
    with _lock:
        return _store.get(item_id)


def _run_analysis(raw_bytes, raw_name):
    name = secure_filename(raw_name) or "image.png"
    if len(raw_bytes) > MAX_FILE_BYTES:
        raise ValueError(f"'{name}' exceeds the 20 MB file limit.")

    rgb_image, _ = validate_and_load_bytes(raw_bytes, name)
    pixels = extract_pixel_data(rgb_image)
    analysis = analyze_image_bytes(raw_bytes, name)

    record = {
        "analysis": analysis,
        "pixels": pixels,
        "cache": {
            "preview": render_original_preview(rgb_image),
            "lsb_all": render_lsb_plane_preview(pixels),
        },
    }
    _save_item(record)
    return analysis


@app.after_request
def add_security_headers(response):
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "SAMEORIGIN"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; img-src 'self' data: blob:; style-src 'self'; script-src 'self';"
    )
    return response


@app.errorhandler(RequestEntityTooLarge)
def too_large(_err):
    return jsonify({"error": "Upload exceeds 64 MB limit."}), 413


@app.route("/")
def index():
    formats = ", ".join(ext.lstrip(".").upper() for ext in SUPPORTED_EXTENSIONS)
    return render_template("index.html", has_sample=os.path.exists(SAMPLE_PATH), supported_formats=formats)


@app.route("/styles.css")
def serve_styles():
    return send_from_directory(BASE_DIR, "styles.css", mimetype="text/css")


@app.route("/app.js")
def serve_script():
    return send_from_directory(BASE_DIR, "app.js", mimetype="application/javascript")


@app.route("/api/analyze", methods=["POST"])
def api_analyze():
    files = request.files.getlist("files") or ([request.files["file"]] if "file" in request.files else [])
    if not files or all(not f.filename for f in files):
        return jsonify({"error": "No image files uploaded."}), 400

    items, errors = [], []
    for f in files:
        fname = f.filename or "unnamed"
        try:
            items.append(_run_analysis(f.read(), fname))
        except Exception as exc:
            errors.append({"filename": fname, "error": str(exc)})

    if not items and errors:
        return jsonify({"items": [], "errors": errors, "error": errors[0]["error"]}), 400
    return jsonify({"items": items, "errors": errors})


@app.route("/api/analyze-sample", methods=["POST"])
def api_sample():
    if not os.path.exists(SAMPLE_PATH):
        return jsonify({"error": "Sample image missing."}), 404
    with open(SAMPLE_PATH, "rb") as f:
        return jsonify({"items": [_run_analysis(f.read(), "image.jpg")], "errors": []})


@app.route("/api/items/<item_id>", methods=["DELETE"])
def api_delete(item_id):
    with _lock:
        removed = _store.pop(item_id, None) is not None
    return (jsonify({"deleted": item_id}), 200) if removed else (jsonify({"error": "Not found"}), 404)


@app.route("/api/image/<item_id>/preview")
def api_preview(item_id):
    rec = _get_item(item_id)
    if not rec:
        return jsonify({"error": "Not found"}), 404
    return Response(rec["cache"]["preview"], mimetype="image/png")


@app.route("/api/image/<item_id>/lsb-plane")
def api_lsb_plane(item_id):
    rec = _get_item(item_id)
    if not rec:
        return jsonify({"error": "Not found"}), 404
    ch = request.args.get("channel", "all")
    if ch == "all":
        return Response(rec["cache"]["lsb_all"], mimetype="image/png")
    if ch not in CHANNELS:
        return jsonify({"error": "Invalid channel"}), 400
    key = f"lsb_{ch}"
    if key not in rec["cache"]:
        rec["cache"][key] = render_lsb_plane_preview(rec["pixels"], channel=ch)
    return Response(rec["cache"][key], mimetype="image/png")


@app.route("/api/image/<item_id>/histogram")
def api_histogram(item_id):
    rec = _get_item(item_id)
    if not rec:
        return jsonify({"error": "Not found"}), 404
    mode = request.args.get("mode", "combined")
    mode = mode if mode in ("combined", "split") else "combined"
    key = f"hist_{mode}"
    if key not in rec["cache"]:
        rec["cache"][key] = _fig_to_png_bytes(render_histogram_figure(rec["pixels"], mode), dpi=135)
    return Response(rec["cache"][key], mimetype="image/png")


@app.route("/api/image/<item_id>/chi-plot")
def api_chi_plot(item_id):
    rec = _get_item(item_id)
    if not rec:
        return jsonify({"error": "Not found"}), 404
    if "chi_plot" not in rec["cache"]:
        a = rec["analysis"]
        rec["cache"]["chi_plot"] = _fig_to_png_bytes(
            render_lsb_and_chi_figure(a["lsb"]["overall"], a["lsb"]["channels"], a["chi_square"]),
            dpi=135,
        )
    return Response(rec["cache"]["chi_plot"], mimetype="image/png")


def _resolve_records(raw_ids):
    out, seen = [], set()
    for iid in raw_ids:
        iid = iid.strip()
        if iid and iid not in seen:
            rec = _get_item(iid)
            if rec:
                out.append(rec)
                seen.add(iid)
    return out


@app.route("/api/compare", methods=["POST"])
def api_compare():
    ids = (request.get_json(silent=True) or {}).get("ids") or []
    records = _resolve_records([str(x) for x in ids])
    if len(records) < 2:
        return jsonify({"error": "Select at least 2 images to compare."}), 400

    items = [r["analysis"] for r in records]
    base = items[0]
    rows = []
    for it in items:
        rows.append({
            "id": it["id"],
            "filename": it["metadata"]["filename"],
            "format": it["metadata"]["format_assessment"]["format_name"],
            "detected": it["assessment"]["detected"],
            "risk_level": it["assessment"]["risk_level"],
            "risk_score": it["assessment"]["risk_score"],
            "overall_mean": it["statistics"]["overall"]["mean"],
            "overall_std": it["statistics"]["overall"]["std"],
            "overall_min": it["statistics"]["overall"]["min"],
            "overall_max": it["statistics"]["overall"]["max"],
            "lsb_zero_pct": it["lsb"]["overall"]["zero_percentage"],
            "lsb_one_pct": it["lsb"]["overall"]["one_percentage"],
            "lsb_deviation": it["lsb"]["overall"]["deviation_from_50"],
            "max_chi_p": round(max(it["chi_square"][c]["p_value"] for c in CHANNELS), 6),
            "delta_risk_vs_first": it["assessment"]["risk_score"] - base["assessment"]["risk_score"],
            "delta_lsb_dev_vs_first": round(it["lsb"]["overall"]["deviation_from_50"] - base["lsb"]["overall"]["deviation_from_50"], 4),
        })
    return jsonify({"count": len(items), "rows": rows})


@app.route("/api/compare/chart")
def api_compare_chart():
    records = _resolve_records((request.args.get("ids") or "").split(","))
    if len(records) < 2:
        return jsonify({"error": "Select at least 2 images."}), 400
    return Response(_fig_to_png_bytes(render_comparison_figure([r["analysis"] for r in records]), dpi=135), mimetype="image/png")


@app.route("/api/export/csv")
def api_export_csv():
    records = _resolve_records((request.args.get("ids") or "").split(","))
    if not records:
        return jsonify({"error": "No valid IDs."}), 400
    name = "stegodetect_comparison.csv" if len(records) > 1 else f"stegodetect_{os.path.splitext(records[0]['analysis']['metadata']['filename'])[0]}.csv"
    return Response(
        generate_csv_report([r["analysis"] for r in records]),
        mimetype="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{secure_filename(name)}"'},
    )


@app.route("/api/export/pdf")
def api_export_pdf():
    records = _resolve_records((request.args.get("ids") or "").split(","))
    if not records:
        return jsonify({"error": "No valid IDs."}), 400
    name = "stegodetect_comparison.pdf" if len(records) > 1 else f"stegodetect_{os.path.splitext(records[0]['analysis']['metadata']['filename'])[0]}.pdf"
    return Response(
        generate_pdf_report([(r["analysis"], r["pixels"]) for r in records]),
        mimetype="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{secure_filename(name)}"'},
    )


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000, debug=False)
