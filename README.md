# STEGODETECT
 
A web-based image steganography detection tool. It analyses images for hidden data using Least Significant Bit (LSB) analysis and Chi-Square steganalysis, then gives a clear 0–100 Risk Score with the evidence behind it.
 
## Features
 
- Secure upload for PNG, JPG, JPEG, WebP and BMP files (up to 20 MB each)
- File validation (extension and real image content check) and SHA-256 hashing
- RGB pixel statistics: mean, standard deviation, minimum, maximum and median
- LSB analysis: 0/1 balance, entropy and neighbouring-bit transitions
- LSB bit-plane preview to see embedding patterns visually
- RGB histograms (combined or per channel)
- Westfeld–Pfitzmann Pair-of-Values Chi-Square test
- Sequential scan (10% to 100% of pixels) to catch partial embedding
- Transparent Risk Score (0–100) built from four checks:
 
  | Check | Points |
  |---|---|
  | Global Chi-Square | 40 |
  | Sequential Prefix Scan | 25 |
  | LSB Balance | 20 |
  | LSB Noise vs. Bit-Plane 2 | 15 |
 
- Format warnings: JPEG and lossy WebP change pixel values, so LSB results are marked lower reliability
- Multi-image comparison
- Downloadable CSV and PDF reports
 
## Tech Stack
 
| Tool | Purpose |
|---|---|
| Python 3.12 | Core language |
| Flask | Web server and API |
| Pillow | Image validation and pixel extraction |
| NumPy | Pixel arrays and LSB operations |
| SciPy | Chi-Square p-values |
| Matplotlib | Charts, histograms and PDF reports |
| HTML / CSS / Vanilla JS | Frontend dashboard |
| pytest | Automated tests |
 
## Project Structure
 
```
.
├── app.py                  # Flask app and API endpoints
├── stego_detector.py       # Detection engine (analysis, charts, reports)
├── templates/              # HTML templates
├── static/                 # CSS and JavaScript
├── sample_images/          # Sample test images
├── tests/
│   └── test_stegodetect.py # pytest test suite
└── requirements.txt
```
 
Adjust this tree if your folder layout differs.
 
## Installation
 
```bash
# 1. Clone the repository
git clone <your-repo-url>
cd <repo-folder>
 
# 2. (Optional) create a virtual environment
python -m venv venv
venv\Scripts\activate        # Windows
# source venv/bin/activate   # macOS / Linux
 
# 3. Install dependencies
pip install -r requirements.txt
```
 
## Usage
 
```bash
python app.py
```
 
Open http://127.0.0.1:5000 in your browser, then drop one or more images onto the page (or use **Try with sample image**).
 
For each image the dashboard shows:
 
- **Preview & Checks:** image, LSB bit-plane and risk verdict
- **RGB & LSB Stats:** channel statistics and LSB distribution
- **Histograms & Chi-Square:** histograms and sequential p-value chart
- **Compare:** side-by-side comparison of all analysed images
 
Use **Download CSV** or **Download PDF** to export results.
 
### Quick engine check
 
```bash
python -c "from stego_detector import analyze_image_bytes; print('Engine ready')"
```
 
## API Endpoints
 
| Endpoint | Purpose |
|---|---|
| `/api/analyze` | Upload and analyse an image |
| `/api/compare` | Compare multiple images |
| `/api/export/csv` | Download CSV report |
| `/api/export/pdf` | Download PDF report |
 
Preview and chart image endpoints are also provided for the dashboard.
 
## How It Works
 
1. **Validate** the upload and compute its SHA-256 hash.
2. **Extract** the RGB pixel array.
3. **Measure** channel statistics and the LSB distribution (`pixel & 1`).
4. **Test** with the Pair-of-Values Chi-Square on the whole image and on growing prefixes (10%–100%). This catches data hidden in only part of an image.
5. **Score** the four checks into a 0–100 Risk Score.
6. **Warn** when the format (JPEG, lossy WebP) limits the reliability of LSB analysis.
 
## Security Measures
 
- 20 MB per-file limit and 64 MB request limit
- 40-megapixel decompression limit
- Real image content verified with Pillow, so renamed text files are rejected
- Unsupported formats (for example SVG) rejected with HTTP 400
- Content Security Policy (CSP) headers
 
## Testing
 
```bash
python -m pytest -v
```
 
Tests cover supported formats, invalid uploads, full and partial LSB embedding, image comparison and report generation.
 
## Test Results
 
| Test image | Result |
|---|---|
| Fully embedded BMP | Risk Score 100/100 |
| 35% partially embedded PNG | Risk Score 40/100 (found by sequential scan) |
| Clean JPEG sample | No spatial steganography detected, low-reliability warning |
 
## Limitations
 
- Detects spatial-domain LSB embedding only. It cannot reliably detect JPEG DCT methods such as JSteg or F5.
- Results on lossy formats (JPEG, lossy WebP) are less reliable.
- A low score does not prove an image is clean, and a high score is evidence, not proof.
 
## Future Scope
 
- JPEG DCT-coefficient analysis (JSteg, F5)
- EOF and metadata (EXIF / PNG chunk) scanning
- RS steganalysis for smaller payloads
- Optional extraction of plain-text LSB payloads
- Machine Learning: train a classifier on the extracted LSB and Chi-Square features so the tool can learn to tell clean and stego images apart.
 
## References
 
1. Westfeld, A. and Pfitzmann, A. *Attacks on Steganographic Systems*, Information Hiding (IH 1999), Springer.
2. Pillow documentation: https://pillow.readthedocs.io/
3. Flask documentation: https://flask.palletsprojects.com/
4. NumPy and SciPy documentation: https://docs.scipy.org/
5. Matplotlib documentation: https://matplotlib.org/
 
## Author
Sanjana S
 
