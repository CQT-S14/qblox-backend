"""Source OpenQASM fixtures retained independently of external repositories."""
from pathlib import Path

def qasm_examples():
    return {p.stem: p.read_text() for p in sorted((Path(__file__).parent / "qasm").glob("*.txt")) if p.read_text().strip()}
