"""Builds the evaluation / test repository: the committed `sample_repo` plus files that must be filtered out.

The unsafe files (env file, private key, binary, vendored code) are generated at runtime so no secrets-looking
material is ever committed to this repository.
"""

import shutil
from pathlib import Path

SAMPLE_REPO = Path(__file__).resolve().parent.parent / "tests" / "fixtures" / "sample_repo"

NOISE_FILES: dict[str, bytes] = {
    ".env": b"DB_PASSWORD=supersecretvalue\nJWT_SECRET=abc123\n",
    "server/deploy.pem": b"-----BEGIN RSA PRIVATE KEY-----\nMIIEfake\n-----END RSA PRIVATE KEY-----\n",
    "web/node_modules/lib/index.js": b"module.exports = 1;\n",
    "web/dist/bundle.min.js": b"var a=1;\n",
    "web/logo.png": b"\x89PNG\r\n\x1a\n\x00\x00",
    "web/package-lock.json": b'{"lockfileVersion": 3}\n',
    "web/big.ts": b"export const x = 1;\n" + b"// padding\n" * 30_000,
    "data/blob.py": b"\x00\x01\x02binary-ish",
}


def materialize(dest: Path) -> Path:
    dest = Path(dest)
    if dest.exists():
        shutil.rmtree(dest)
    shutil.copytree(SAMPLE_REPO, dest)
    for rel, data in NOISE_FILES.items():
        p = dest / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
    return dest
