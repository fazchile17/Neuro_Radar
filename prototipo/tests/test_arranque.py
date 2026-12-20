import os
import subprocess
from pathlib import Path


def test_el_paquete_importa_sin_pythonpath(tmp_path):
    raiz = Path(__file__).resolve().parents[1]
    python = raiz / ".venv" / "Scripts" / "python.exe"
    assert python.is_file()
    entorno = os.environ.copy()
    entorno.pop("PYTHONPATH", None)
    entorno["PYTHONIOENCODING"] = "utf-8"
    resultado = subprocess.run(
        [str(python), "-c", "import neuroradar; print(neuroradar.__version__)"],
        cwd=tmp_path,
        env=entorno,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert resultado.returncode == 0, resultado.stderr
    assert resultado.stdout.strip().splitlines()[-1].startswith("0.")
    comprobacion = subprocess.run(
        [str(python), "-m", "neuroradar.envcheck"],
        cwd=tmp_path,
        env=entorno,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert comprobacion.returncode == 0, comprobacion.stderr
