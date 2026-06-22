"""
run.py
Entry point. From the project root:

    pip install -r requirements.txt
    python run.py

Then open http://localhost:5000
"""
from backend.app import create_app

app = create_app()

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5001, debug=True)
