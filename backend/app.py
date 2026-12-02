from __future__ import annotations
import sys
from pathlib import Path
from flask import Flask, jsonify, request, send_from_directory
from flask_cors import CORS

# Get the project's root directory.
# __file__ refers to the current app.py file.
ROOT = Path(__file__).resolve().parent.parent

# Add the tests directory to Python's module search path
sys.path.insert(0, str(ROOT / "tests"))

import run_tests  

# Import the SIC instruction table and assembler function.
from assembler import OPTAB, assemble  

# Import the SIC simulator function.
from simulator import simulate 

# Import the SIC/XE simulator function.
from simulator_xe import simulate_xe

# Define the directory containing the built React frontend.
DIST = ROOT / "frontend" / "dist"

# Create the Flask application.
# static_folder: Location of React's production build files.
app = Flask(
    __name__,
    static_folder=str(DIST),
    static_url_path=""
)

# Enable CORS to allow communication between React and Flask
# even when they run on different ports.
CORS(app)

# Maximum allowed source code size (100 KB).
MAX_SOURCE = 100_000


def _source():
    """
    Extract and validate the Assembly source code
    received from a JSON request.

    Returns:
        (source, None) if valid.
        (None, error_response) if invalid.
    """

    # Read the JSON data sent by the frontend.
    data = request.get_json(silent=True) or {}

    # Extract the source code from the JSON body.
    src = data.get("source")

    # Make sure the source exists and is a string.
    if not isinstance(src, str):
        return None, (
            jsonify({
                "error": "JSON body must contain a 'source' string"
            }),
            400
        )

    # Reject source code larger than the allowed limit.
    if len(src) > MAX_SOURCE:
        return None, (
            jsonify({
                "error": "Source is larger than 100 KB"
            }),
            413
        )

    # Return the validated source code.
    return src, None

# HEALTH CHECK API
@app.get("/api/health")
def health():
    """
    Check whether the backend is running.

    Returns the application status and number
    of supported SIC instructions.
    """

    return jsonify({
        "status": "ok",
        "instructions": len(OPTAB)
    })

# SAMPLE PROGRAMS API
@app.get("/api/samples")
def samples():
    """
    Load sample SIC Assembly programs.

    Reads valid examples and diagnostic test programs
    from the tests directory and returns them as JSON.
    """

    # Store all sample programs in this list.
    out = []

    # Process both valid and diagnostic test folders.
    for folder, cat in (
        ("valid", "Valid test"),
        ("diagnostics", "Diagnostic test"),
        ("xe", "SIC/XE sample"),
        ("xe_sim", "SIC/XE simulator demo")
    ):

        # Find all Assembly files and sort them by name.
        for p in sorted((ROOT / "tests" / folder).glob("*.asm")):

            # Add each sample's information to the result list.
            out.append({
                "id": p.stem,  # File name without extension.
                "category": cat,  # Sample category.
                "name": p.stem.replace("_", " "),  # Display name.
                "source": p.read_text()  # Assembly source code.
            })

    # Return all sample programs as a JSON response.
    return jsonify(out)

# ASSEMBLER API
@app.post("/api/assemble")
def api_assemble():
    """
    Assemble SIC source code.

    Receives Assembly code, validates it,
    and returns the assembler results as JSON.
    """

    # Extract and validate the source code.
    src, err = _source()

    # Return the validation error if one exists.
    # Otherwise, pass the source code to the assembler.
    if err:
        return err
    # Optional "mode": "sic" (default, standard SIC) or "xe" (SIC/XE extension).
    mode = (request.get_json(silent=True) or {}).get("mode", "sic")
    if mode not in ("sic", "xe"):
        return jsonify({"error": "mode must be 'sic' or 'xe'"}), 400
    return jsonify(assemble(src, mode))

# SIMULATOR API
@app.post("/api/simulate")
def api_simulate():
    """
    Execute an assembled program using the simulator.

    The source code is assembled first, then the resulting program is
    passed to the simulator. Body fields:
        source     - assembly source (required)
        mode       - "sic" (default) or "xe"
        max_steps  - instruction limit (default 2000 for SIC, 20000 for SIC/XE)
        input      - SIC/XE only: text served to RD on device F1
    """

    # Extract and validate the source code.
    src, err = _source()

    # Stop execution if the input is invalid.
    if err:
        return err

    data = request.get_json(silent=True) or {}
    mode = data.get("mode", "sic")
    if mode not in ("sic", "xe"):
        return jsonify({"error": "mode must be 'sic' or 'xe'"}), 400

    try:
        steps = int(data.get("max_steps", 20000 if mode == "xe" else 2000))
    except (TypeError, ValueError):
        return jsonify({"error": "max_steps must be an integer"}), 400

    if mode == "xe":
        text = data.get("input", "")
        if not isinstance(text, str) or len(text) > 10_000:
            return jsonify({"error": "input must be a string of at most 10,000 characters"}), 400
        return jsonify(
            simulate_xe(
                assemble(src, "xe"),
                max(1, min(steps, 30000)),
                {"F1": text},
            )
        )

    # Assemble the source code and simulate the result.
    # Limit the number of steps to a range between 1 and 10000.
    return jsonify(
        simulate(
            assemble(src),
            max(1, min(steps, 10000))
        )
    )

# TESTING API
@app.get("/api/tests")
def api_tests():
    """
    Run the project's complete test suite.

    Returns the test results as JSON.
    write_files=False prevents the test runner
    from writing result files through this call.
    """

    return jsonify(
        run_tests.run_all(write_files=False)
    )

# FRONTEND ROUTE
@app.get("/")
def index():
    """
    Serve the React frontend.

    If the production build exists, return index.html.
    Otherwise, return a message explaining how
    to start the React development server.
    """

    # Check whether the React production build exists.
    if (DIST / "index.html").exists():

        # Serve the React application's main HTML file.
        return send_from_directory(DIST, "index.html")

    # Return an informational message if React
    # has not been built yet.
    return jsonify({
        "message": (
            "API running. Start the React UI with "
            "`npm run dev` in frontend/."
        )
    })

# APPLICATION ENTRY POINT
if __name__ == "__main__":
    # Start the Flask development server.
    app.run(
        host="127.0.0.1",
        port=5000,
        debug=True
    )
