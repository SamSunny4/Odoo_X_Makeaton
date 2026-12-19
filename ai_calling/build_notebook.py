"""Build a single-file Colab demo without any project checkout or server."""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
TARGET = ROOT / "firstgear_ai_calling_colab.ipynb"


def build():
    cells = []

    def add(name, source, kind="code"):
        cell = dict(id=name, cell_type=kind, metadata={}, source=source.strip().splitlines(True))
        if kind == "code":
            cell.update(outputs=[], execution_count=None)
        cells.append(cell)

    add("intro", """# FirstGear · Pune voice receptionist
Run all in Google Colab. A GPU is optional. Use fictional data only. Allow microphone access or type.
Local Whisper handles microphone input. If you enable the GEMINI_API_KEY secret, unmatched questions
and recent context may go to Google. Voice replies send text to Edge TTS. Turn off voice for text-only replies.
This notebook has no website connection or public URL. Download saved callbacks before disconnecting.""", "markdown")
    requirements = (ROOT / "requirements.txt").read_text().splitlines()
    add("setup", f'''# @title Install optional engines on the standard Colab runtime
import subprocess, sys
for dependency in {requirements!r}:
    try:
        subprocess.run([sys.executable, "-m", "pip", "install", "-q", "--retries", "1",
                        "--timeout", "12", dependency], timeout=120, check=True)
    except (subprocess.TimeoutExpired, subprocess.CalledProcessError):
        print("Could not install", dependency, "— continuing with available features.")
''')
    files = ["school_knowledge.py", "prompt.txt", "receptionist.py", "runtime.py", "call.html"]
    payload = {name: (ROOT / name).read_text(encoding="utf8") for name in files}
    add("package", '''# @title Unpack the standalone demo in temporary runtime storage
from pathlib import Path
import tempfile
package = Path(tempfile.mkdtemp(prefix="firstgear_"))
assets = ''' + json.dumps(payload, ensure_ascii=False, indent=2) + '''
for name, source in assets.items():
    (package / name).write_text(source, encoding="utf8")
sys.path.insert(0, str(package))
for module in ("runtime", "receptionist", "school_knowledge"):
    sys.modules.pop(module, None)
from runtime import launch
''')
    add("launch", '''# @title Start a private call
load_local_qwen = True # @param {type:"boolean"}
if "receptionist" in globals():
    receptionist.pool.shutdown(wait=False, cancel_futures=True)
    del receptionist
receptionist = launch(assets["call.html"], local=load_local_qwen)
''')
    add("download", '''# @title Run again after saving callbacks to download your batch
from google.colab import files
format_to_download = "json" # @param ["json", "csv"]
filename = "captured_leads." + format_to_download
if Path(filename).exists():
    files.download(filename)
else:
    print("Review and save a callback above, then rerun this cell.")
''')
    return dict(nbformat=4, nbformat_minor=5, metadata={
        "kernelspec": {"display_name": "Python 3", "language": "python", "name": "python3"},
        "accelerator": "GPU"}, cells=cells)


if __name__ == "__main__":
    TARGET.write_text(json.dumps(build(), ensure_ascii=False, indent=1) + "\n", encoding="utf8", newline="\n")
