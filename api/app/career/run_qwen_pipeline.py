"""Generate missing local vectors, then evaluate the complete index."""
import subprocess
import sys


if __name__ == "__main__":
    subprocess.run([sys.executable, "-X", "utf8", "-u", "-m", "app.career.build_embeddings",
                    "--provider", "qwen", "--batch-size", "8", "--interval", "0"], check=True)
    subprocess.run([sys.executable, "-X", "utf8", "-u", "-m", "app.career.evaluate_search"], check=True)
